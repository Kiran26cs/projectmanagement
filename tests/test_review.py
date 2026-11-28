from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.people.models import Person, ReviewNote
from apps.people.services.performance import person_stats
from apps.projects.models import Project
from apps.tenancy.models import Role
from apps.work.models import WorkItem
from apps.work.services import status as svc

pytestmark = pytest.mark.django_db
S = WorkItem.Status


@pytest.fixture
def person(team_a):
    return Person.objects.create(team=team_a, name="Dharshan")


@pytest.fixture
def project(team_a):
    return Project.objects.create(team=team_a, name="Writer", key="AGW")


@pytest.fixture
def lead(make_user, team_a):
    return make_user("lead@example.com", team_a, Role.LEAD)


@pytest.fixture
def member(make_user, team_a):
    return make_user("member@example.com", team_a, Role.MEMBER)


def note(team, person, author, **kw):
    kw.setdefault("date", timezone.localdate())
    kw.setdefault("text", "Great work on the launch")
    return ReviewNote.objects.create(team=team, person=person, author=author, **kw)


def finished_item(project, person, *, estimate, started_days_ago, done_days_ago):
    now = timezone.now()
    item = svc.create_item(
        team=project.team,
        project=project,
        title="x",
        assignee=person,
        estimate=estimate,
        status=S.IN_PROGRESS,
        when=now - timedelta(days=started_days_ago),
    )
    svc.change_status(item, S.DONE, when=now - timedelta(days=done_days_ago))
    return item


# ---------- stats ----------


def test_stats_count_done_points_cycle_time_and_ignore_other_people(team_a, project, person):
    other = Person.objects.create(team=team_a, name="Someone else")
    finished_item(project, person, estimate=5, started_days_ago=6, done_days_ago=2)  # 4 days
    finished_item(project, person, estimate=3, started_days_ago=3, done_days_ago=1)  # 2 days
    finished_item(project, other, estimate=8, started_days_ago=3, done_days_ago=1)
    svc.create_item(team=team_a, project=project, title="open", assignee=person)

    today = timezone.localdate()
    stats = person_stats(team_a, person, today - timedelta(days=30), today)
    assert stats.done == 2 and stats.done_points == 8
    assert stats.avg_cycle_days == 3.0 and stats.cycle_measured == 2
    assert stats.open_todo == 1 and stats.by_project[0].key == "AGW"


def test_stats_exclude_items_finished_outside_the_period(team_a, project, person):
    finished_item(project, person, estimate=5, started_days_ago=60, done_days_ago=50)
    today = timezone.localdate()
    assert person_stats(team_a, person, today - timedelta(days=30), today).done == 0
    assert person_stats(team_a, person, today - timedelta(days=90), today).done == 1


# ---------- access ----------


def test_members_cannot_see_stats_notes_or_exports(login, member, lead, team_a, person):
    n = note(team_a, person, lead)
    client = login(member)
    assert client.get(reverse("people:detail", args=[person.pk])).status_code == 200
    html = client.get(reverse("people:detail", args=[person.pk])).content.decode()
    assert "Review notes" not in html and "Great work" not in html
    for name, args in (
        ("people:review", [person.pk]),
        ("people:review_csv", [person.pk]),
        ("people:note_create", [person.pk]),
        ("people:note_edit", [n.pk]),
    ):
        assert client.get(reverse(name, args=args)).status_code == 403
    assert client.post(reverse("people:note_delete", args=[n.pk])).status_code == 403


def test_lead_sees_stats_and_notes_on_person_page(login, lead, team_a, person):
    note(team_a, person, lead)
    html = login(lead).get(reverse("people:detail", args=[person.pk])).content.decode()
    assert "Delivery stats" in html and "Great work on the launch" in html


def test_other_teams_person_is_not_found(login, make_user, team_b, person):
    outsider = make_user("lead-b@example.com", team_b, Role.LEAD)
    client = login(outsider)
    assert client.get(reverse("people:review", args=[person.pk])).status_code == 404
    assert client.get(reverse("people:review_csv", args=[person.pk])).status_code == 404


# ---------- notes ----------


def test_lead_adds_note_and_is_recorded_as_author(login, lead, team_a, person):
    response = login(lead).post(
        reverse("people:note_create", args=[person.pk]),
        {"date": "2026-10-01", "category": "kudos", "rating": "4", "text": "Led the release"},
    )
    assert response.status_code == 204
    saved = ReviewNote.objects.get()
    assert (saved.person, saved.author, saved.team, saved.rating) == (person, lead, team_a, 4)


def test_only_the_author_or_an_owner_can_change_a_note(
    login, lead, owner_a, make_user, team_a, person
):
    n = note(team_a, person, lead)
    other_lead = make_user("lead2@example.com", team_a, Role.LEAD)
    edit = reverse("people:note_edit", args=[n.pk])
    delete = reverse("people:note_delete", args=[n.pk])

    assert login(other_lead).get(edit).status_code == 403
    assert login(other_lead).post(delete).status_code == 403
    assert ReviewNote.objects.count() == 1

    assert login(lead).get(edit).status_code == 200
    assert login(owner_a).post(delete).status_code == 204
    assert ReviewNote.objects.count() == 0


# ---------- review page and CSV ----------


def test_review_page_lists_only_notes_in_the_period(login, lead, team_a, person):
    note(team_a, person, lead, date="2026-10-05", text="Inside the period")
    note(team_a, person, lead, date="2026-01-05", text="Outside the period")
    html = (
        login(lead)
        .get(
            reverse("people:review", args=[person.pk]), {"start": "2026-10-01", "end": "2026-10-31"}
        )
        .content.decode()
    )
    assert "Inside the period" in html and "Outside the period" not in html


def test_csv_export_has_metrics_notes_and_neutralises_formulas(
    login, lead, team_a, project, person
):
    finished_item(project, person, estimate=5, started_days_ago=3, done_days_ago=1)
    note(team_a, person, lead, text='=HYPERLINK("http://evil")')
    response = login(lead).get(reverse("people:review_csv", args=[person.pk]))
    body = response.content.decode("utf-8-sig")
    assert response["Content-Type"].startswith("text/csv")
    assert "Items done,1" in body and "AGW,1,5" in body
    assert "'=HYPERLINK" in body and ",=HYPERLINK" not in body
