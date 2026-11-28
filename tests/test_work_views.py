from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.people.models import Person
from apps.projects.models import Milestone, Project
from apps.tenancy.models import Role
from apps.work.models import Sprint, WorkItem
from apps.work.services import snapshots
from apps.work.services import status as svc

pytestmark = pytest.mark.django_db
S = WorkItem.Status
HX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def project(team_a):
    return Project.objects.create(team=team_a, name="Payments", key="PAY")


def item(project, title="Thing", status=S.TODO, **kw):
    return svc.create_item(team=project.team, project=project, title=title, status=status, **kw)


def test_create_item_via_form_gets_initial_transition(login, owner_a, project):
    response = login(owner_a).post(
        reverse("work:item_create"),
        {"project": project.pk, "type": "bug", "title": "Crash on save", "estimate": "3"},
        **HX,
    )
    assert response.status_code == 204
    created = WorkItem.objects.get()
    assert (created.source, created.current_status, created.type) == ("manual", S.TODO, "bug")
    assert created.transitions.count() == 1


def test_item_form_only_offers_milestones_and_sprints_of_the_chosen_project(
    login, owner_a, team_a, project
):
    other = Project.objects.create(team=team_a, name="Other", key="OTH")
    today = timezone.localdate()
    Milestone.objects.create(team=team_a, project=project, name="Mine-M", due_date=today)
    Milestone.objects.create(team=team_a, project=other, name="Theirs-M", due_date=today)
    Sprint.objects.create(team=team_a, project=project, name="Mine-S")
    Sprint.objects.create(team=team_a, project=other, name="Theirs-S")
    client = login(owner_a)

    scoped = client.get(reverse("work:item_create"), {"project": project.pk}).content.decode()
    assert "Mine-M" in scoped and "Mine-S" in scoped
    assert "Theirs-M" not in scoped and "Theirs-S" not in scoped

    # No project chosen yet: everything is listed, tagged so the page can narrow it down.
    unscoped = client.get(reverse("work:item_create")).content.decode()
    assert "Theirs-M" in unscoped and f'data-project="{other.pk}"' in unscoped


def test_item_form_rejects_milestone_from_another_project(login, owner_a, team_a, project):
    other = Project.objects.create(team=team_a, name="Other", key="OTH")
    milestone = Milestone.objects.create(
        team=team_a, project=other, name="M", due_date=timezone.localdate()
    )
    response = login(owner_a).post(
        reverse("work:item_create"),
        {"project": project.pk, "type": "task", "title": "x", "milestone": milestone.pk},
    )
    assert response.status_code == 422 and not WorkItem.objects.exists()


def test_cannot_create_item_in_another_teams_project(login, owner_a, team_b):
    foreign = Project.objects.create(team=team_b, name="Secret", key="SEC")
    response = login(owner_a).post(
        reverse("work:item_create"), {"project": foreign.pk, "type": "task", "title": "x"}
    )
    assert response.status_code == 422 and not WorkItem.objects.exists()


def test_edit_cannot_change_status_or_project(login, owner_a, team_a, project):
    existing = item(project, "Old")
    other = Project.objects.create(team=team_a, name="Other", key="OTH")
    login(owner_a).post(
        reverse("work:item_edit", args=[existing.pk]),
        {"project": other.pk, "type": "story", "title": "New", "current_status": "done"},
    )
    existing.refresh_from_db()
    assert (existing.title, existing.project, existing.current_status) == ("New", project, S.TODO)


def test_status_change_endpoint_uses_the_service(login, owner_a, project):
    existing = item(project)
    client = login(owner_a)
    response = client.post(reverse("work:item_set_status", args=[existing.pk]), {"status": "done"})
    assert response.status_code == 204
    existing.refresh_from_db()
    assert existing.current_status == S.DONE
    assert existing.transitions.last().changed_by == owner_a
    assert (
        client.post(
            reverse("work:item_set_status", args=[existing.pk]), {"status": "x"}
        ).status_code
        == 400
    )


def test_block_and_unblock_flow(login, owner_a, project):
    existing = item(project, status=S.IN_PROGRESS)
    client = login(owner_a)
    url = reverse("work:item_block", args=[existing.pk])
    assert client.post(url, {"reason": ""}).status_code == 422
    assert client.post(url, {"reason": "Waiting on vendor API"}).status_code == 204
    existing.refresh_from_db()
    assert existing.is_blocked and existing.blocked_reason == "Waiting on vendor API"
    html = client.get(reverse("work:list")).content.decode()
    assert "Blocked" in html and "Unblock" in html
    client.post(reverse("work:item_unblock", args=[existing.pk]))
    existing.refresh_from_db()
    assert not existing.is_blocked
    done = item(project, "done", S.DONE)
    assert client.get(reverse("work:item_block", args=[done.pk])).status_code == 400


def test_viewer_reads_but_cannot_change_work(login, make_user, team_a, project):
    existing = item(project)
    viewer = login(make_user("v@example.com", team_a, Role.VIEWER))
    assert viewer.get(reverse("work:list")).status_code == 200
    assert "New item" not in viewer.get(reverse("work:list")).content.decode()
    assert (
        viewer.post(
            reverse("work:item_set_status", args=[existing.pk]), {"status": "done"}
        ).status_code
        == 403
    )
    assert viewer.get(reverse("work:item_create")).status_code == 403


def test_member_can_change_work_but_not_sprints(login, make_user, team_a, project):
    existing = item(project)
    member = login(make_user("m@example.com", team_a, Role.MEMBER))
    assert (
        member.post(
            reverse("work:item_set_status", args=[existing.pk]), {"status": "in_progress"}
        ).status_code
        == 204
    )
    assert member.get(reverse("work:sprint_create", args=[project.pk])).status_code == 403


def test_other_teams_items_are_invisible_and_untouchable(login, owner_a, team_b):
    foreign_project = Project.objects.create(team=team_b, name="Secret", key="SEC")
    foreign = item(foreign_project, "Secret work")
    client = login(owner_a)
    assert "Secret work" not in client.get(reverse("work:list"), {"status": ""}).content.decode()
    assert (
        client.post(
            reverse("work:item_set_status", args=[foreign.pk]), {"status": "done"}
        ).status_code
        == 404
    )
    assert client.get(reverse("work:item_edit", args=[foreign.pk])).status_code == 404
    assert client.post(reverse("work:item_unblock", args=[foreign.pk])).status_code == 404
    assert client.get(reverse("work:sprint_create", args=[foreign_project.pk])).status_code == 404
    foreign.refresh_from_db()
    assert foreign.current_status == S.TODO


def test_list_filters(login, owner_a, team_a, project):
    ann = Person.objects.create(team=team_a, name="Ann")
    item(project, "Todo thing")
    item(project, "Doing thing", S.IN_PROGRESS, assignee=ann)
    item(project, "Finished thing", S.DONE)
    blocked = item(project, "Stuck thing", S.IN_PROGRESS)
    svc.set_blocked(blocked, True, "x")
    client = login(owner_a)
    url = reverse("work:list")

    def titles(**params):
        html = client.get(url, params, **HX).content.decode()
        return {t for t in ("Todo", "Doing", "Finished", "Stuck") if f"{t} thing" in html}

    assert titles() == {"Todo", "Doing", "Stuck"}  # default: open items
    assert titles(status="") == {"Todo", "Doing", "Finished", "Stuck"}
    assert titles(status="done") == {"Finished"}
    assert titles(blocked="1") == {"Stuck"}
    assert titles(assignee=ann.pk) == {"Doing"}
    assert titles(assignee="none") == {"Todo", "Stuck"}
    assert titles(q="doing") == {"Doing"}
    assert titles(project=project.pk, status="in_progress", type="task") == {"Doing", "Stuck"}
    assert "<html" not in client.get(url, **HX).content.decode()


def test_oldest_first_sort_and_age(login, owner_a, project):
    old = timezone.now() - timedelta(days=20)
    item(project, "Newer", S.IN_PROGRESS)
    item(project, "Older", S.IN_PROGRESS, when=old)
    html = login(owner_a).get(reverse("work:list"), {"sort": "age"}).content.decode()
    assert html.index("Older") < html.index("Newer")
    assert "20d" in html


def test_list_paginates(login, owner_a, project):
    for n in range(55):
        item(project, f"Item {n:02d}")
    client = login(owner_a)
    first = client.get(reverse("work:list")).content.decode()
    assert "55 items" in first and "Next" in first
    assert (
        "Item 54" not in first
        and "Item 54" in client.get(reverse("work:list"), {"page": 2}).content.decode()
    )


# ---------- project overview ----------


def test_project_overview_shows_counts_blocked_aging_and_chart(login, owner_a, project):
    item(project, "Waiting", S.TODO)
    stuck = item(project, "Stuck item", S.IN_PROGRESS, when=timezone.now() - timedelta(days=9))
    svc.set_blocked(stuck, True, "Vendor delay")
    item(project, "Shipped", S.DONE)
    html = login(owner_a).get(reverse("projects:detail", args=[project.pk])).content.decode()
    assert "Vendor delay" in html and "9 days" in html
    assert 'id="burnup-data"' in html and "plotly" in html and "burnup.js" in html
    data = snapshots.burnup_series(project)[-1]
    assert (data.total_scope, data.done, data.blocked) == (3, 1, 1)


def test_status_bar_splits_blocked_out_and_percentages_total_100(project):
    from apps.work.services.overview import project_overview, status_breakdown

    item(project, "Waiting", S.TODO)
    item(project, "Waiting too", S.TODO)
    stuck = item(project, "Stuck", S.IN_PROGRESS)
    svc.set_blocked(stuck, True, "Vendor delay")
    item(project, "Shipped", S.DONE)
    bar = {s["key"]: s for s in project_overview(project)["status_bar"]}
    assert {k: s["count"] for k, s in bar.items()} == {
        "todo": 2,
        "in_progress": 0,
        "done": 1,
        "blocked": 1,
    }
    assert bar["todo"]["percent"] == 50 and bar["blocked"]["percent"] == 25
    assert sum(s["percent"] for s in status_breakdown(1, 1, 1, 0)) == 100
    assert status_breakdown(0, 0, 0, 0) == []


def test_status_bar_shown_on_project_page(login, owner_a, project):
    item(project, "Waiting", S.TODO)
    item(project, "Shipped", S.DONE)
    html = login(owner_a).get(reverse("projects:detail", args=[project.pk])).content.decode()
    assert "Items by status" in html and "To do: <strong>1</strong> (50%)" in html


def test_project_without_work_shows_empty_state_and_no_chart_script(login, owner_a, project):
    html = login(owner_a).get(reverse("projects:detail", args=[project.pk])).content.decode()
    assert "No work items yet" in html and "plotly" not in html


def test_points_toggle_only_when_estimates_exist(login, owner_a, project):
    item(project, "No estimate")
    client = login(owner_a)
    url = reverse("projects:detail", args=[project.pk])
    assert 'id="unit-points"' not in client.get(url).content.decode()
    item(project, "Estimated", estimate=5)
    assert 'id="unit-points"' in client.get(url).content.decode()


def test_sprint_crud(login, owner_a, project):
    client = login(owner_a)
    create = reverse("work:sprint_create", args=[project.pk])
    assert (
        client.post(
            create, {"name": "Sprint 1", "start": "2026-01-05", "end": "2026-01-16"}
        ).status_code
        == 204
    )
    sprint = Sprint.objects.get()
    assert client.post(create, {"name": "Sprint 1"}).status_code == 422  # duplicate name
    assert (
        client.post(create, {"name": "S2", "start": "2026-02-01", "end": "2026-01-01"}).status_code
        == 422
    )
    assert (
        client.post(
            reverse("work:sprint_edit", args=[sprint.pk]), {"name": "Sprint One"}
        ).status_code
        == 204
    )
    sprint.refresh_from_db()
    assert sprint.name == "Sprint One"
    tied = item(project, "In sprint", sprint=sprint)
    client.post(reverse("work:sprint_delete", args=[sprint.pk]))
    tied.refresh_from_db()
    assert tied.sprint is None and not Sprint.objects.exists()
