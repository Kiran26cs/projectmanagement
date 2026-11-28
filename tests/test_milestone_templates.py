import pytest
from django.db.models import ProtectedError
from django.urls import reverse

from apps.projects import milestone_templates as mt
from apps.projects.models import Milestone, MilestoneTemplate, Project
from apps.tenancy.models import Role
from apps.work.models import WorkItem

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def standard(team_a):
    mt.seed_default_template(team_a)
    return MilestoneTemplate.objects.for_team(team_a).get(key="standard")


def create_project(client, key, template="standard", **extra):
    return client.post(
        reverse("projects:create"),
        {
            "name": key,
            "key": key,
            "status": "planned",
            "priority": 3,
            "template": template,
            **extra,
        },
        **HX,
    )


def test_default_template_is_seeded_once_with_the_eleven_milestones(team_a, team_b):
    mt.seed_default_template(team_a)
    mt.seed_default_template(team_a)
    template = MilestoneTemplate.objects.for_team(team_a).get()
    assert (template.key, template.is_default) == ("standard", True)
    assert template.items.count() == 11
    assert not MilestoneTemplate.objects.for_team(team_b).exists()


def test_copies_share_the_template_milestone_id_across_projects(login, owner_a, standard):
    client = login(owner_a)
    assert create_project(client, "AAA").status_code == 204
    assert create_project(client, "BBB").status_code == 204
    review = standard.items.get(name="Design - review")
    copies = Milestone.objects.filter(template_item=review)
    assert sorted(m.project.key for m in copies) == ["AAA", "BBB"]
    assert Milestone.objects.filter(template_item__isnull=True).count() == 0


def test_adding_to_a_template_only_affects_new_projects(login, owner_a, team_a, standard):
    client = login(owner_a)
    create_project(client, "OLD")
    assert Milestone.objects.filter(project__key="OLD").count() == 11

    response = client.post(
        reverse("mtemplates:item_create", args=[standard.pk]),
        {"name": "Security review", "phase": "release"},
        **HX,
    )
    assert response.status_code == 204
    assert Milestone.objects.filter(project__key="OLD").count() == 11  # copy-once

    create_project(client, "NEW")
    names = list(Milestone.objects.filter(project__key="NEW").values_list("name", flat=True))
    assert len(names) == 12 and "Security review" in names


def test_archived_template_milestones_are_not_copied_but_existing_copies_stay(
    login, owner_a, standard
):
    client = login(owner_a)
    create_project(client, "OLD")
    item = standard.items.get(name="Performance test")
    assert client.post(reverse("mtemplates:item_archive", args=[item.pk])).status_code == 204

    create_project(client, "NEW")
    assert Milestone.objects.filter(project__key="NEW").count() == 10
    assert not Milestone.objects.filter(project__key="NEW", name="Performance test").exists()
    assert Milestone.objects.filter(project__key="OLD", name="Performance test").exists()


def test_a_template_milestone_that_has_been_copied_cannot_be_deleted(login, owner_a, standard):
    login(owner_a).post(reverse("projects:create"), {
        "name": "X", "key": "x", "status": "planned", "priority": 3, "template": "standard",
    }, **HX)
    item = standard.items.get(name="Build - UI")
    with pytest.raises(ProtectedError):
        item.delete()


def test_deleting_a_project_copy_leaves_the_template_alone(login, owner_a, standard):
    client = login(owner_a)
    create_project(client, "AAA")
    copy = Milestone.objects.filter(project__key="AAA").first()
    assert client.post(reverse("projects:milestone_delete", args=[copy.pk])).status_code == 204
    assert standard.items.count() == 11


def test_custom_template_and_default_switch(login, owner_a, team_a, standard):
    client = login(owner_a)
    response = client.post(
        reverse("mtemplates:create"), {"name": "Quick fix", "is_default": "on"}, **HX
    )
    assert response.status_code == 204
    quick = MilestoneTemplate.objects.get(name="Quick fix")
    standard.refresh_from_db()
    assert quick.key == "quick-fix" and quick.is_default and not standard.is_default

    client.post(reverse("mtemplates:item_create", args=[quick.pk]), {"name": "Fix"}, **HX)
    client.post(reverse("mtemplates:item_create", args=[quick.pk]), {"name": "Verify"}, **HX)
    assert list(quick.items.values_list("name", "position")) == [("Fix", 1), ("Verify", 2)]

    html = client.get(reverse("projects:create"), **HX).content.decode()
    assert "Quick fix (2 milestones)" in html and "Standard delivery (11 milestones)" in html
    create_project(client, "QF", template="quick-fix")
    assert list(Milestone.objects.filter(project__key="QF").values_list("name", flat=True)) == [
        "Fix",
        "Verify",
    ]


def test_duplicate_template_or_item_names_are_form_errors(login, owner_a, standard):
    client = login(owner_a)
    dup = client.post(reverse("mtemplates:create"), {"name": "Standard delivery"})
    assert dup.status_code == 422
    dup_item = client.post(
        reverse("mtemplates:item_create", args=[standard.pk]), {"name": "Build - UI"}
    )
    assert dup_item.status_code == 422


def test_archived_template_is_no_longer_offered_for_new_projects(login, owner_a, standard):
    client = login(owner_a)
    client.post(reverse("mtemplates:archive", args=[standard.pk]))
    standard.refresh_from_db()
    assert standard.archived and not standard.is_default
    html = client.get(reverse("projects:create"), **HX).content.decode()
    assert "Standard delivery" not in html
    assert create_project(client, "ZZZ").status_code == 422  # key no longer offered


def test_move_reorders_active_items(login, owner_a, standard):
    client = login(owner_a)
    second = standard.items.get(name="Design - review")
    client.post(reverse("mtemplates:item_move", args=[second.pk, "up"]))
    names = list(standard.items.filter(archived=False).values_list("name", flat=True))
    assert names[:2] == ["Design - review", "Design - development"]


def test_only_leads_can_manage_templates_and_teams_are_isolated(
    login, make_user, owner_a, team_a, team_b, standard
):
    member = make_user("m@example.com", team_a, Role.MEMBER)
    client = login(member)
    assert client.get(reverse("mtemplates:list")).status_code == 200
    assert client.get(reverse("mtemplates:create"), **HX).status_code == 403
    assert client.post(reverse("mtemplates:archive", args=[standard.pk])).status_code == 403

    outsider = make_user("o@example.com", team_b, Role.OWNER)
    other = login(outsider)
    assert other.get(reverse("mtemplates:edit", args=[standard.pk]), **HX).status_code == 404
    assert other.post(reverse("mtemplates:archive", args=[standard.pk])).status_code == 404
    item = standard.items.first()
    assert other.post(reverse("mtemplates:item_archive", args=[item.pk])).status_code == 404


def test_milestone_list_filters_one_milestone_across_projects(login, owner_a, standard):
    client = login(owner_a)
    create_project(client, "AAA")
    create_project(client, "BBB")
    perf = standard.items.get(name="Performance test")
    html = client.get(reverse("projects:milestone_list"), {"milestone": perf.pk}).content.decode()
    assert "AAA" in html and "BBB" in html
    assert "<td>Design - review</td>" not in html
    only_a = client.get(
        reverse("projects:milestone_list"),
        {"milestone": perf.pk, "project": Project.objects.get(key="AAA").pk},
    ).content.decode()
    assert ">AAA</a>" in only_a and ">BBB</a>" not in only_a  # table rows, not the dropdown


def test_work_list_filters_by_the_common_milestone(login, owner_a, team_a, standard):
    client = login(owner_a)
    create_project(client, "AAA")
    create_project(client, "BBB")
    perf = standard.items.get(name="Performance test")
    review = standard.items.get(name="Design - review")
    for key, item in (("AAA", perf), ("BBB", perf), ("AAA", review)):
        project = Project.objects.get(key=key)
        WorkItem.objects.create(
            team=team_a,
            project=project,
            title=f"{key} on {item.name}",
            milestone=Milestone.objects.get(project=project, template_item=item),
        )
    html = client.get(reverse("work:list"), {"milestone": perf.pk, "status": ""}).content.decode()
    assert "AAA on Performance test" in html and "BBB on Performance test" in html
    assert "AAA on Design - review" not in html
