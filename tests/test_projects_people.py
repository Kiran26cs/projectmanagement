from datetime import date, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.people.models import Allocation, Holiday, Leave, Person, PersonSkill, Skill
from apps.projects.models import Milestone, Project
from apps.tenancy.models import Role

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def project(team_a):
    return Project.objects.create(team=team_a, name="Payments", key="PAY")


@pytest.fixture
def person(team_a):
    return Person.objects.create(team=team_a, name="Ann", weekly_hours=40)


def test_create_project_through_modal_form(login, owner_a, team_a):
    client = login(owner_a)
    assert client.get(reverse("projects:create"), **HX).status_code == 200
    response = client.post(
        reverse("projects:create"),
        {"name": "Payments", "key": "pay", "status": "active", "priority": 2},
        **HX,
    )
    assert response.status_code == 204
    assert response["HX-Refresh"] == "true"
    project = Project.objects.get()
    assert (project.team, project.key) == (team_a, "PAY")


def test_duplicate_project_key_is_a_form_error_not_a_crash(login, owner_a, project):
    response = login(owner_a).post(
        reverse("projects:create"),
        {"name": "Other", "key": "pay", "status": "planned", "priority": 3},
    )
    assert response.status_code == 422
    assert Project.objects.count() == 1


def test_target_date_before_start_is_rejected(login, owner_a):
    response = login(owner_a).post(
        reverse("projects:create"),
        {
            "name": "X",
            "key": "X",
            "status": "planned",
            "priority": 3,
            "start": "2026-03-01",
            "target_date": "2026-02-01",
        },
    )
    assert response.status_code == 422
    assert "Target date must be on or after" in response.content.decode()


def test_project_list_filters(login, owner_a, team_a, project):
    Project.objects.create(team=team_a, name="Search", key="SRC", status="active")
    Project.objects.create(team=team_a, name="Old", key="OLD", archived=True)
    client = login(owner_a)
    url = reverse("projects:list")
    html = client.get(url).content.decode()
    assert "PAY" in html and "SRC" in html and "OLD" not in html
    assert "OLD" in client.get(url, {"archived": "1"}).content.decode()
    only_active = client.get(url, {"status": "active"}, **HX).content.decode()
    assert "SRC" in only_active and "PAY" not in only_active
    assert "<html" not in only_active  # HTMX request gets the fragment only
    assert "PAY" in client.get(url, {"q": "pay"}).content.decode()


def test_archive_toggle(login, owner_a, project):
    login(owner_a).post(reverse("projects:toggle_archive", args=[project.pk]))
    project.refresh_from_db()
    assert project.archived


def test_milestone_completion_is_stamped(login, owner_a, project):
    client = login(owner_a)
    client.post(
        reverse("projects:milestone_create", args=[project.pk]),
        {"name": "UAT done", "phase": "uat", "due_date": "2026-05-01", "status": "pending"},
    )
    milestone = Milestone.objects.get()
    assert milestone.project == project and milestone.completed_at is None
    client.post(reverse("projects:milestone_toggle_done", args=[milestone.pk]))
    milestone.refresh_from_db()
    assert milestone.status == "done" and milestone.completed_at is not None
    client.post(reverse("projects:milestone_toggle_done", args=[milestone.pk]))
    milestone.refresh_from_db()
    assert milestone.completed_at is None


def test_overdue_milestone_is_flagged(login, owner_a, team_a, project):
    Milestone.objects.create(
        team=team_a, project=project, name="Late", due_date=timezone.localdate() - timedelta(days=3)
    )
    assert (
        "Overdue"
        in login(owner_a).get(reverse("projects:detail", args=[project.pk])).content.decode()
    )


def test_project_history_records_changes(login, owner_a, project):
    login(owner_a).post(
        reverse("projects:edit", args=[project.pk]),
        {"name": "Payments", "key": "PAY", "status": "active", "priority": 1},
    )
    assert project.history.count() == 2
    assert project.history.first().status == "active"


def test_viewer_can_read_but_not_write(login, make_user, team_a, project):
    viewer = make_user("v@example.com", team_a, Role.VIEWER)
    client = login(viewer)
    assert client.get(reverse("projects:list")).status_code == 200
    assert client.get(reverse("projects:detail", args=[project.pk])).status_code == 200
    assert client.get(reverse("projects:create")).status_code == 403
    assert client.post(reverse("projects:toggle_archive", args=[project.pk])).status_code == 403
    assert client.get(reverse("people:create")).status_code == 403
    html = client.get(reverse("projects:list")).content.decode()
    assert "New project" not in html


def test_other_team_project_is_invisible(login, owner_a, team_b):
    foreign = Project.objects.create(team=team_b, name="Secret", key="SEC")
    client = login(owner_a)
    assert "SEC" not in client.get(reverse("projects:list")).content.decode()
    assert client.get(reverse("projects:detail", args=[foreign.pk])).status_code == 404
    assert client.get(reverse("projects:edit", args=[foreign.pk])).status_code == 404
    assert client.post(reverse("projects:toggle_archive", args=[foreign.pk])).status_code == 404


def test_cannot_allocate_to_another_teams_project_or_person(login, owner_a, team_b, person):
    foreign_project = Project.objects.create(team=team_b, name="Secret", key="SEC")
    foreign_person = Person.objects.create(team=team_b, name="Eve")
    client = login(owner_a)
    for data in (
        {"person": person.pk, "project": foreign_project.pk},
        {"person": foreign_person.pk, "project": foreign_project.pk},
    ):
        response = client.post(
            reverse("people:allocation_create"),
            {**data, "percent": 50, "start": "2026-01-01"},
        )
        assert response.status_code == 422
    assert not Allocation.objects.exists()


def test_cannot_edit_or_delete_other_teams_records(login, owner_a, team_b):
    foreign = Person.objects.create(team=team_b, name="Eve")
    holiday = Holiday.objects.create(team=team_b, date=date(2026, 1, 1), name="NY")
    client = login(owner_a)
    assert client.get(reverse("people:detail", args=[foreign.pk])).status_code == 404
    assert client.post(reverse("people:edit", args=[foreign.pk]), {"name": "x"}).status_code == 404
    assert client.post(reverse("people:holiday_delete", args=[holiday.pk])).status_code == 404
    assert Holiday.objects.filter(pk=holiday.pk).exists()


def test_allocation_form_rejects_bad_percent_and_dates(login, owner_a, person, project):
    client = login(owner_a)
    base = {"person": person.pk, "project": project.pk, "start": "2026-02-01"}
    assert (
        client.post(reverse("people:allocation_create"), {**base, "percent": 150}).status_code
        == 422
    )
    assert (
        client.post(
            reverse("people:allocation_create"), {**base, "percent": 50, "end": "2026-01-01"}
        ).status_code
        == 422
    )
    ok = client.post(reverse("people:allocation_create"), {**base, "percent": 50})
    assert ok.status_code == 204


def test_person_over_allocated_across_projects_is_shown(login, owner_a, team_a, person, project):
    other = Project.objects.create(team=team_a, name="Search", key="SRC")
    today = timezone.localdate()
    for p, pct in ((project, 70), (other, 60)):
        Allocation.objects.create(
            team=team_a, person=person, project=p, percent=pct, start=today - timedelta(days=30)
        )
    client = login(owner_a)
    listing = client.get(reverse("people:list")).content.decode()
    assert "Over-allocated 130%" in listing
    detail = client.get(reverse("people:detail", args=[person.pk])).content.decode()
    assert "Over-allocated 130%" in detail


def test_person_not_over_allocated_shows_percent(login, owner_a, team_a, person, project):
    Allocation.objects.create(
        team=team_a,
        person=person,
        project=project,
        percent=60,
        start=timezone.localdate() - timedelta(days=1),
    )
    assert "60% allocated" in login(owner_a).get(reverse("people:list")).content.decode()


def test_person_list_hides_inactive_and_filters(login, owner_a, team_a, person):
    Person.objects.create(team=team_a, name="Zed", is_active=False)
    client = login(owner_a)
    url = reverse("people:list")
    assert "Zed" not in client.get(url).content.decode()
    assert "Zed" in client.get(url, {"inactive": "1"}).content.decode()
    assert "Ann" not in client.get(url, {"q": "zed", "inactive": "1"}).content.decode()


def test_weekly_hours_validation(login, owner_a):
    response = login(owner_a).post(
        reverse("people:create"), {"name": "Ann", "weekly_hours": "120", "is_active": "on"}
    )
    assert response.status_code == 422
    ok = login(owner_a).post(
        reverse("people:create"), {"name": "Ann", "weekly_hours": "32.5", "is_active": "on"}
    )
    assert ok.status_code == 204


def test_add_skill_reuses_existing_skill_case_insensitively(login, owner_a, team_a, person):
    other = Person.objects.create(team=team_a, name="Bob")
    client = login(owner_a)
    client.post(reverse("people:skill_add", args=[person.pk]), {"skill": "Python", "level": 4})
    client.post(reverse("people:skill_add", args=[other.pk]), {"skill": " python ", "level": 2})
    assert Skill.objects.count() == 1
    client.post(reverse("people:skill_add", args=[person.pk]), {"skill": "PYTHON", "level": 5})
    assert PersonSkill.objects.get(person=person).level == 5
    ps = PersonSkill.objects.get(person=person)
    client.post(reverse("people:skill_remove", args=[ps.pk]))
    assert not PersonSkill.objects.filter(person=person).exists()


def test_same_skill_name_allowed_in_different_teams(login, owner_a, make_user, team_b, person):
    other_lead = make_user("lead-b@example.com", team_b, Role.LEAD)
    foreign_person = Person.objects.create(team=team_b, name="Eve")
    login(owner_a).post(reverse("people:skill_add", args=[person.pk]), {"skill": "Go", "level": 3})
    login(other_lead).post(
        reverse("people:skill_add", args=[foreign_person.pk]), {"skill": "Go", "level": 3}
    )
    assert Skill.objects.filter(name="Go").count() == 2


def test_leave_and_holiday_crud_affect_capacity(login, owner_a, person):
    client = login(owner_a)
    monday = date.today() - timedelta(days=date.today().weekday())
    assert (
        client.post(
            reverse("people:leave_create"),
            {"person": person.pk, "type": "annual", "start": monday, "end": monday},
        ).status_code
        == 204
    )
    assert Leave.objects.count() == 1
    assert (
        client.post(
            reverse("people:holiday_create"),
            {"date": monday + timedelta(days=1), "name": "Day off"},
        ).status_code
        == 204
    )
    dup = client.post(
        reverse("people:holiday_create"), {"date": monday + timedelta(days=1), "name": "Again"}
    )
    assert dup.status_code == 422
    html = client.get(reverse("people:detail", args=[person.pk])).content.decode()
    # Tuesday holiday: nominal 32h. Monday leave on top: net 24h.
    assert "<td>32.0</td><td>24.0</td>" in html


def test_leave_end_before_start_rejected(login, owner_a, person):
    response = login(owner_a).post(
        reverse("people:leave_create"),
        {"person": person.pk, "type": "annual", "start": "2026-02-10", "end": "2026-02-01"},
    )
    assert response.status_code == 422


# ---------- milestone templates ----------


def test_project_form_offers_blank_and_standard_templates_first(login, owner_a):
    html = login(owner_a).get(reverse("projects:create"), **HX).content.decode()
    assert "Start from template" in html
    assert "Blank (no milestones)" in html and "Standard delivery (11 milestones)" in html
    assert html.index("Start from template") < html.index("Name")


def test_standard_template_adds_the_eleven_milestones_with_dates_up_to_target(
    login, owner_a, team_a
):
    response = login(owner_a).post(
        reverse("projects:create"),
        {
            "name": "Writer",
            "key": "wr",
            "status": "planned",
            "priority": 3,
            "start": "2026-11-02",
            "target_date": "2027-01-18",
            "template": "standard",
        },
        **HX,
    )
    assert response.status_code == 204
    milestones = list(Milestone.objects.filter(project__key="WR"))
    assert [m.name for m in milestones] == [
        "Design - development",
        "Design - review",
        "Design - completion",
        "Build - backend",
        "Build - UI",
        "QA - test case prep",
        "QA - test case execution",
        "Performance test",
        "Release checklist prep",
        "Pre-release migrations",
        "Release migration",
    ]
    dates = [m.due_date for m in milestones]
    assert dates == sorted(dates) and str(dates[-1]) == "2027-01-18"
    assert dates[0] > date(2026, 11, 2)
    assert all(m.team == team_a for m in milestones)


@pytest.mark.parametrize("extra", [{"template": "blank"}, {}])
def test_blank_template_or_none_adds_no_milestones(login, owner_a, extra):
    response = login(owner_a).post(
        reverse("projects:create"),
        {"name": "Plain", "key": "pl", "status": "planned", "priority": 3, **extra},
        **HX,
    )
    assert response.status_code == 204
    assert Project.objects.count() == 1 and Milestone.objects.count() == 0


def test_template_milestones_can_be_deleted_and_edit_form_has_no_template(login, owner_a):
    client = login(owner_a)
    client.post(
        reverse("projects:create"),
        {"name": "W", "key": "w", "status": "planned", "priority": 3, "template": "standard"},
        **HX,
    )
    project = Project.objects.get()
    assert Milestone.objects.count() == 11
    first = Milestone.objects.first()
    assert client.post(reverse("projects:milestone_delete", args=[first.pk])).status_code == 204
    assert Milestone.objects.count() == 10
    edit = client.get(reverse("projects:edit", args=[project.pk]), **HX).content.decode()
    assert "Start from template" not in edit


def test_unknown_template_is_rejected(login, owner_a):
    response = login(owner_a).post(
        reverse("projects:create"),
        {"name": "W", "key": "w", "status": "planned", "priority": 3, "template": "nope"},
    )
    assert response.status_code == 422 and not Project.objects.exists()


def test_due_dates_without_a_target_are_a_week_apart():
    from apps.projects.milestone_templates import due_dates

    assert due_dates(3, date(2026, 1, 1), None) == [
        date(2026, 1, 8),
        date(2026, 1, 15),
        date(2026, 1, 22),
    ]
    assert due_dates(0, None, None) == []
