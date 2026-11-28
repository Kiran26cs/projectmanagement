from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.projects.dashboard import dashboard_data
from apps.projects.models import Milestone, Project
from apps.work.models import WorkItem
from apps.work.services import status as svc

pytestmark = pytest.mark.django_db
S = WorkItem.Status


def make_project(team, key="PAY", **kwargs):
    return Project.objects.create(team=team, name=f"Project {key}", key=key, **kwargs)


def item(project, status=S.TODO, **kwargs):
    return svc.create_item(team=project.team, project=project, title="x", status=status, **kwargs)


def card_for(team, project):
    return next(c for c in dashboard_data(team)["cards"] if c["project"] == project)


# ---------- the numbers ----------


def test_card_counts_progress_and_blocked_ignore_cancelled_items(team_a):
    project = make_project(team_a)
    item(project, S.DONE)
    item(project, S.DONE)
    item(project, S.TODO)
    stuck = item(project, S.IN_PROGRESS)
    svc.set_blocked(stuck, True, "Waiting on vendor")
    item(project, S.CANCELLED)  # not part of scope

    card = card_for(team_a, project)
    assert (card["total"], card["done"], card["percent"], card["blocked"]) == (4, 2, 50, 1)


def test_project_without_items_shows_zero_not_a_crash(team_a):
    card = card_for(team_a, make_project(team_a))
    assert (card["total"], card["done"], card["percent"], card["blocked"]) == (0, 0, 0, 0)


def test_summary_adds_up_across_projects(team_a):
    one, two = make_project(team_a, "ONE"), make_project(team_a, "TWO")
    item(one, S.DONE)
    item(one, S.TODO)
    svc.set_blocked(item(two, S.TODO), True, "Blocked")
    summary = dashboard_data(team_a)["summary"]
    assert summary == {"projects": 2, "open_items": 2, "blocked": 1}


# ---------- which projects appear ----------


def test_archived_finished_and_other_teams_projects_are_left_out(team_a, team_b):
    shown = make_project(team_a, "SHOWN")
    make_project(team_a, "ARCH", archived=True)
    make_project(team_a, "DONE", status="done")  # counts as finished
    make_project(team_a, "CANC", status="cancelled")
    make_project(team_b, "OTHER")
    assert [c["project"] for c in dashboard_data(team_a)["cards"]] == [shown]


# ---------- next milestone ----------


def test_next_milestone_is_the_earliest_pending_one_and_overdue_is_flagged(team_a):
    project = make_project(team_a)
    today = timezone.localdate()
    Milestone.objects.create(
        team=team_a,
        project=project,
        name="Done one",
        status="done",
        due_date=today - timedelta(days=30),
    )
    Milestone.objects.create(
        team=team_a, project=project, name="Later", due_date=today + timedelta(days=20)
    )
    Milestone.objects.create(
        team=team_a, project=project, name="Late", due_date=today - timedelta(days=3)
    )

    card = card_for(team_a, project)
    assert card["next_milestone"].name == "Late" and card["overdue"] is True


def test_no_pending_milestone_means_none(team_a):
    card = card_for(team_a, make_project(team_a))
    assert card["next_milestone"] is None and card["overdue"] is False


# ---------- efficiency ----------


def test_query_count_does_not_grow_with_the_number_of_projects(team_a):
    def queries():
        with CaptureQueriesContext(connection) as ctx:
            dashboard_data(team_a)
        return len(ctx)

    make_project(team_a, "ONE")
    few = queries()
    for n in range(5):
        project = make_project(team_a, f"P{n}")
        item(project)
        Milestone.objects.create(
            team=team_a, project=project, name="M", due_date=timezone.localdate()
        )
    assert queries() == few


# ---------- the page ----------


def test_dashboard_page_shows_cards_and_empty_state(login, owner_a, team_a):
    client = login(owner_a)
    assert "No active projects yet" in client.get(reverse("home")).content.decode()

    project = make_project(team_a)
    item(project, S.DONE)
    item(project, S.TODO)
    html = client.get(reverse("home")).content.decode()
    assert "Project PAY" in html and "1 of 2 done" in html and "50%" in html
    assert "No upcoming milestones" in html
    assert reverse("projects:detail", args=[project.pk]) in html