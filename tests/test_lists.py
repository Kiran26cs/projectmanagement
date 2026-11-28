import pytest
from django.urls import reverse

from apps.projects.models import Milestone, Project
from apps.tenancy import lists
from apps.tenancy.models import ListOption, Role
from apps.work.models import WorkItem
from apps.work.services import status as svc
from apps.work.services.csv_import import normalize_type
from apps.work.services.snapshots import snapshot_all_projects

pytestmark = pytest.mark.django_db
HX = {"HTTP_HX_REQUEST": "true"}
K = ListOption.Kind


@pytest.fixture
def lead(make_user, team_a):
    return make_user("lead@example.com", team_a, Role.LEAD)


@pytest.fixture
def member(make_user, team_a):
    return make_user("member@example.com", team_a, Role.MEMBER)


def option(team, kind, key):
    return ListOption.objects.get(team=team, kind=kind, key=key)


def add(client, kind, label, **extra):
    return client.post(
        reverse("tenancy:list_option_create", args=[kind]), {"label": label, **extra}
    )


# ---------- defaults ----------


def test_new_team_gets_the_default_lists(team_a):
    assert lists.keys(team_a, K.WORK_ITEM_TYPE) == ["story", "task", "bug", "epic"]
    assert lists.keys(team_a, K.MILESTONE_PHASE) == ["design", "build", "uat", "release", "closure"]
    assert lists.keys(team_a, K.PROJECT_STATUS) == [
        "planned",
        "active",
        "on_hold",
        "done",
        "cancelled",
    ]


def test_lists_are_per_team(team_a, team_b):
    option(team_a, K.WORK_ITEM_TYPE, "bug").delete()
    assert "bug" in lists.keys(team_b, K.WORK_ITEM_TYPE)


# ---------- settings page and permissions ----------


def test_viewers_can_see_lists_but_not_change_them(login, make_user, team_a):
    viewer = make_user("viewer@example.com", team_a, Role.VIEWER)
    client = login(viewer)
    html = client.get(reverse("tenancy:lists")).content.decode()
    assert "Work item types" in html and "Story" in html and "Add</button>" not in html
    pk = option(team_a, K.WORK_ITEM_TYPE, "bug").pk
    assert add(client, K.WORK_ITEM_TYPE, "Spike").status_code == 403
    assert client.post(reverse("tenancy:list_option_archive", args=[pk])).status_code == 403
    assert client.post(reverse("tenancy:list_option_delete", args=[pk])).status_code == 403


def test_members_cannot_change_lists(login, member, team_a):
    assert add(login(member), K.WORK_ITEM_TYPE, "Spike").status_code == 403


def test_other_teams_option_is_not_found(login, make_user, team_b, team_a):
    outsider = make_user("lead-b@example.com", team_b, Role.LEAD)
    pk = option(team_a, K.WORK_ITEM_TYPE, "bug").pk
    client = login(outsider)
    assert client.get(reverse("tenancy:list_option_edit", args=[pk])).status_code == 404
    assert client.post(reverse("tenancy:list_option_delete", args=[pk])).status_code == 404


# ---------- add, rename, duplicates ----------


def test_added_type_is_offered_on_work_items_and_gets_a_stable_key(login, lead, team_a):
    client = login(lead)
    assert add(client, K.WORK_ITEM_TYPE, "Tech Debt").status_code == 204
    new = ListOption.objects.get(team=team_a, label="Tech Debt")
    assert (new.key, new.position) == ("tech_debt", 5)
    html = client.get(reverse("work:item_create")).content.decode()
    assert 'value="tech_debt"' in html and "Tech Debt" in html


def test_duplicate_label_is_rejected_case_insensitively(login, lead, team_a):
    response = add(login(lead), K.WORK_ITEM_TYPE, "  bug ")
    assert response.status_code == 422
    assert ListOption.objects.filter(team=team_a, kind=K.WORK_ITEM_TYPE).count() == 4


def test_project_status_needs_a_behavior(login, lead, team_a):
    client = login(lead)
    assert add(client, K.PROJECT_STATUS, "Discovery").status_code == 422
    assert add(client, K.PROJECT_STATUS, "Discovery", behavior="not_started").status_code == 204


def test_renaming_changes_the_label_everywhere_but_not_the_key(login, lead, team_a):
    project = Project.objects.create(team=team_a, name="P", key="P", status="done")
    pk = option(team_a, K.PROJECT_STATUS, "done").pk
    response = login(lead).post(
        reverse("tenancy:list_option_edit", args=[pk]),
        {"label": "Wrapped up", "behavior": "finished"},
    )
    assert response.status_code == 204
    project.refresh_from_db()
    assert project.status == "done"
    html = login(lead).get(reverse("projects:list")).content.decode()
    assert "Wrapped up" in html and "text-bg-primary" in html  # badge follows the behaviour


# ---------- archive, restore, delete ----------


def test_archived_value_is_hidden_for_new_records_but_kept_on_existing(login, lead, team_a):
    project = Project.objects.create(team=team_a, name="P", key="P", status="on_hold")
    client = login(lead)
    pk = option(team_a, K.PROJECT_STATUS, "on_hold").pk
    assert client.post(reverse("tenancy:list_option_archive", args=[pk])).status_code == 204

    new_form = client.get(reverse("projects:create"), **HX).content.decode()
    assert 'value="on_hold"' not in new_form
    edit_form = client.get(reverse("projects:edit", args=[project.pk]), **HX).content.decode()
    assert "On hold (archived)" in edit_form
    assert "On hold" in client.get(reverse("projects:list")).content.decode()

    assert (
        client.post(reverse("tenancy:list_option_archive", args=[pk])).status_code == 204
    )  # restore
    assert 'value="on_hold"' in client.get(reverse("projects:create"), **HX).content.decode()


def test_the_last_active_value_cannot_be_archived_or_deleted(login, lead, team_a):
    client = login(lead)
    for key in ("story", "bug", "epic"):
        pk = option(team_a, K.WORK_ITEM_TYPE, key).pk
        assert client.post(reverse("tenancy:list_option_archive", args=[pk])).status_code == 204
    last = option(team_a, K.WORK_ITEM_TYPE, "task")
    assert client.post(reverse("tenancy:list_option_archive", args=[last.pk])).status_code == 400
    assert client.post(reverse("tenancy:list_option_delete", args=[last.pk])).status_code == 400


def test_delete_only_works_for_values_nothing_uses(login, lead, team_a):
    project = Project.objects.create(team=team_a, name="P", key="P")
    svc.create_item(team=team_a, project=project, title="x", type="bug")
    client = login(lead)
    in_use = option(team_a, K.WORK_ITEM_TYPE, "bug")
    unused = option(team_a, K.WORK_ITEM_TYPE, "epic")
    assert client.post(reverse("tenancy:list_option_delete", args=[in_use.pk])).status_code == 400
    assert client.post(reverse("tenancy:list_option_delete", args=[unused.pk])).status_code == 204
    assert not ListOption.objects.filter(pk=unused.pk).exists()
    assert ListOption.objects.filter(pk=in_use.pk).exists()


# ---------- ordering ----------


def test_move_up_and_down_reorders_the_dropdown(login, lead, team_a):
    client = login(lead)
    bug = option(team_a, K.WORK_ITEM_TYPE, "bug")
    assert client.post(reverse("tenancy:list_option_move", args=[bug.pk, "up"])).status_code == 204
    assert lists.keys(team_a, K.WORK_ITEM_TYPE) == ["story", "bug", "task", "epic"]
    assert (
        client.post(reverse("tenancy:list_option_move", args=[bug.pk, "down"])).status_code == 204
    )
    assert lists.keys(team_a, K.WORK_ITEM_TYPE) == ["story", "task", "bug", "epic"]
    top = option(team_a, K.WORK_ITEM_TYPE, "story")  # already first: no change, no error
    assert client.post(reverse("tenancy:list_option_move", args=[top.pk, "up"])).status_code == 204
    assert lists.keys(team_a, K.WORK_ITEM_TYPE)[0] == "story"


# ---------- forms validate against the team list ----------


def test_work_item_form_rejects_a_type_the_team_does_not_offer(login, lead, team_a):
    project = Project.objects.create(team=team_a, name="P", key="P")
    response = login(lead).post(
        reverse("work:item_create"), {"project": project.pk, "type": "nonsense", "title": "x"}
    )
    assert response.status_code == 422 and not WorkItem.objects.exists()


def test_custom_type_can_be_used_on_a_work_item(login, lead, team_a):
    project = Project.objects.create(team=team_a, name="P", key="P")
    add(login(lead), K.WORK_ITEM_TYPE, "Spike")
    response = login(lead).post(
        reverse("work:item_create"), {"project": project.pk, "type": "spike", "title": "x"}
    )
    assert response.status_code == 204 and WorkItem.objects.get().type == "spike"


# ---------- behaviour keeps reports working ----------


def test_nightly_snapshots_skip_projects_whose_status_counts_as_finished(team_a):
    add_status = ListOption.objects.create(
        team=team_a,
        kind=K.PROJECT_STATUS,
        key="wrapped",
        label="Wrapped up",
        behavior="finished",
        position=9,
    )
    live = Project.objects.create(team=team_a, name="Live", key="LV", status="active")
    Project.objects.create(team=team_a, name="Old", key="OLD", status=add_status.key)
    svc.create_item(team=team_a, project=live, title="x")
    assert snapshot_all_projects() == 1


# ---------- CSV import and templates ----------


def test_csv_type_maps_to_team_types_by_label_then_keyword_then_task(team_a):
    ListOption.objects.create(team=team_a, kind=K.WORK_ITEM_TYPE, key="spike", label="Spike")
    types = lists.choices(team_a, K.WORK_ITEM_TYPE)
    assert normalize_type("spike", types) == "spike"
    assert normalize_type("Defect", types) == "bug"
    assert normalize_type("Sub-task", types) == "task"
    only_story = [("story", "Story")]
    assert normalize_type("Bug", only_story) == "story"


def test_template_milestones_get_no_phase_when_the_team_removed_it(login, lead, team_a):
    for key in ("design", "uat"):
        option(team_a, K.MILESTONE_PHASE, key).delete()
    login(lead).post(
        reverse("projects:create"),
        {"name": "W", "key": "w", "status": "planned", "priority": 3, "template": "standard"},
        **HX,
    )
    phases = {m.name: m.phase for m in Milestone.objects.all()}
    assert phases["Design - review"] == "" and phases["QA - test case prep"] == ""
    assert phases["Build - UI"] == "build" and phases["Release migration"] == "release"
