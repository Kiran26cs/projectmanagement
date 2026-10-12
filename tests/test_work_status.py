import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.projects.models import Project
from apps.work.models import DailySnapshot, WorkItem, WorkItemTransition
from apps.work.services import snapshots
from apps.work.services import status as svc
from apps.work.tasks import nightly_snapshots

pytestmark = pytest.mark.django_db
S = WorkItem.Status


@pytest.fixture
def project(team_a):
    return Project.objects.create(team=team_a, name="Payments", key="PAY")


def new_item(project, status=S.TODO, **kw):
    return svc.create_item(
        team=project.team, project=project, title=kw.pop("title", "Thing"), status=status, **kw
    )


def test_create_item_writes_initial_transition(project):
    item = new_item(project)
    t = item.transitions.get()
    assert (t.from_status, t.to_status) == ("", S.TODO)


def test_status_changes_are_recorded_with_dates(project, make_user, team_a):
    user = make_user("u@example.com", team_a)
    item = new_item(project, when=timezone.now() - timedelta(days=5))
    started = timezone.now() - timedelta(days=3)
    svc.change_status(item, S.IN_PROGRESS, when=started, changed_by=user)
    assert item.started_at == started and item.done_at is None
    finished = timezone.now()
    svc.change_status(item, S.DONE, when=finished)
    item.refresh_from_db()
    assert item.current_status == S.DONE and item.done_at == finished
    assert item.started_at == started
    path = list(item.transitions.values_list("from_status", "to_status"))
    assert path == [("", "todo"), ("todo", "in_progress"), ("in_progress", "done")]
    assert item.transitions.filter(changed_by=user).count() == 1


def test_same_status_is_a_noop(project):
    item = new_item(project)
    assert svc.change_status(item, S.TODO) is None
    assert item.transitions.count() == 1


def test_unknown_status_rejected(project):
    with pytest.raises(ValueError):
        svc.change_status(new_item(project), "nonsense")


def test_reopen_clears_done_but_keeps_started(project):
    item = new_item(project, S.IN_PROGRESS)
    svc.change_status(item, S.DONE)
    svc.change_status(item, S.IN_PROGRESS)
    item.refresh_from_db()
    assert item.done_at is None and item.started_at is not None


def test_blocking_only_applies_to_open_items_and_clears_on_done(project):
    item = new_item(project, S.IN_PROGRESS)
    svc.set_blocked(item, True, "waiting for vendor")
    item.refresh_from_db()
    assert item.is_blocked and item.blocked_since is not None
    since = item.blocked_since
    svc.set_blocked(item, True, "still waiting")
    item.refresh_from_db()
    assert item.blocked_since == since and item.blocked_reason == "still waiting"
    svc.change_status(item, S.DONE)
    item.refresh_from_db()
    assert not item.is_blocked and item.blocked_since is None

    done = new_item(project, S.DONE, title="done one")
    svc.set_blocked(done, True, "x")
    done.refresh_from_db()
    assert not done.is_blocked


def test_replaying_transitions_gives_current_status(project):
    item = new_item(project)
    for status in (S.IN_PROGRESS, S.TODO, S.IN_PROGRESS, S.DONE, S.CANCELLED):
        svc.change_status(item, status)
    last = WorkItemTransition.objects.filter(work_item=item).last()
    item.refresh_from_db()
    assert last.to_status == item.current_status == S.CANCELLED


def test_status_is_not_editable_through_forms():
    for name in ("current_status", "started_at", "done_at", "is_blocked"):
        assert not WorkItem._meta.get_field(name).editable


def test_only_the_status_service_writes_current_status():
    """Design rule 5: nothing else assigns a work item's status."""
    root = Path(__file__).resolve().parent.parent / "apps"
    allowed = root / "work" / "services" / "status.py"
    pattern = re.compile(r"\.current_status\s*=(?!=)|\.update\(\s*current_status\s*=")
    offenders = [
        f"{path.relative_to(root)}:{n}"
        for path in root.rglob("*.py")
        if "migrations" not in path.parts and path != allowed
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert offenders == []


# ---------- snapshots ----------


def test_take_snapshot_counts_exclude_cancelled(project):
    new_item(project, S.TODO, estimate=Decimal(3))
    new_item(project, S.IN_PROGRESS, title="b", estimate=Decimal(5))
    done = new_item(project, S.DONE, title="c", estimate=Decimal(2))
    new_item(project, S.CANCELLED, title="d", estimate=Decimal(8))
    blocked = new_item(project, S.IN_PROGRESS, title="e")
    svc.set_blocked(blocked, True, "x")
    snap = snapshots.take_snapshot(project)
    assert (snap.total_scope, snap.done, snap.open, snap.blocked) == (4, 1, 3, 1)
    assert (snap.total_points, snap.done_points) == (10, 2)
    assert done.current_status == S.DONE
    # Running again on the same day updates instead of duplicating.
    snapshots.take_snapshot(project)
    assert DailySnapshot.objects.count() == 1


def test_reconstruct_series_is_cumulative():
    d = date(2026, 1, 1)
    items = [
        (d, d + timedelta(days=2), Decimal(3)),
        (d, None, Decimal(1)),
        (d + timedelta(days=1), d + timedelta(days=3), None),
    ]
    series = snapshots.reconstruct_series(items, d, d + timedelta(days=4))
    assert [p.total_scope for p in series] == [2, 3, 3, 3, 3]
    assert [p.done for p in series] == [0, 0, 1, 2, 2]
    assert [p.open for p in series] == [2, 3, 2, 1, 1]
    assert series[2].done_points == 3 and series[4].total_points == 4


def test_done_before_created_is_clamped():
    d = date(2026, 1, 5)
    series = snapshots.reconstruct_series([(d, d - timedelta(days=2), None)], d, d)
    assert (series[0].total_scope, series[0].done) == (1, 1)


def test_backfill_rebuilds_reconstructed_rows_but_keeps_real_ones(project):
    today = timezone.localdate()
    long_ago = timezone.now() - timedelta(days=5)
    new_item(project, S.TODO, created_src=long_ago, when=long_ago)
    real_day = today - timedelta(days=2)
    DailySnapshot.objects.create(
        team=project.team, project=project, date=real_day, total_scope=99, done=9, open=90
    )
    written = snapshots.backfill_snapshots(project)
    rows = {s.date: s for s in DailySnapshot.objects.filter(project=project)}
    assert written == 4  # 5 days ago .. yesterday, minus the real one
    assert rows[real_day].total_scope == 99 and not rows[real_day].reconstructed
    assert all(r.reconstructed for d, r in rows.items() if d != real_day)
    # Backfilling again replaces reconstructed rows instead of duplicating.
    snapshots.backfill_snapshots(project)
    assert DailySnapshot.objects.filter(project=project).count() == 5


def test_burnup_series_appends_live_point(project):
    new_item(project)
    series = snapshots.burnup_series(project)
    assert series[-1].date == timezone.localdate() and series[-1].total_scope == 1


def test_nightly_job_snapshots_active_projects_only(team_a, project):
    Project.objects.create(team=team_a, name="Old", key="OLD", archived=True)
    Project.objects.create(team=team_a, name="Fin", key="FIN", status="done")
    assert nightly_snapshots() == 1
    call_command("take_snapshots")
    assert DailySnapshot.objects.count() == 1
