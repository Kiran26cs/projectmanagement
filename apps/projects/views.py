from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.people.models import Allocation
from apps.people.services.capacity import capacity_for_team, project_weekly_hours
from apps.tenancy import lists
from apps.tenancy.crud import modal_form, refresh_response
from apps.tenancy.models import ListOption, Role
from apps.tenancy.permissions import team_role_required
from apps.work.models import Sprint
from apps.work.services.overview import project_overview

from .forms import MilestoneForm, ProjectForm
from .models import Milestone, Project, TemplateMilestone


def _project(request, pk):
    return get_object_or_404(Project.objects.for_team(request.team), pk=pk)


@team_role_required(Role.VIEWER)
def project_list(request):
    projects = Project.objects.for_team(request.team).select_related("owner")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    show_archived = request.GET.get("archived") == "1"

    if q:
        projects = projects.filter(Q(name__icontains=q) | Q(key__icontains=q))
    if status in lists.labels(request.team, ListOption.Kind.PROJECT_STATUS):
        projects = projects.filter(status=status)
    if not show_archived:
        projects = projects.filter(archived=False)
    projects = projects.prefetch_related("milestones")

    rows = []
    for project in projects:
        pending = [m for m in project.milestones.all() if m.status == Milestone.Status.PENDING]
        rows.append({"project": project, "next_milestone": pending[0] if pending else None})

    template = "projects/_list.html" if request.headers.get("HX-Request") else "projects/list.html"
    return render(
        request,
        template,
        {
            "rows": rows,
            "q": q,
            "status": status,
            "show_archived": show_archived,
            "statuses": lists.choices(request.team, ListOption.Kind.PROJECT_STATUS, keep=status),
            "can_edit": request.membership.has_role(Role.LEAD),
        },
    )


@team_role_required(Role.VIEWER)
def project_detail(request, pk):
    project = _project(request, pk)
    allocations = list(
        Allocation.objects.for_team(request.team).filter(project=project).select_related("person")
    )
    people = {a.person_id: a.person for a in allocations}.values()
    capacity = capacity_for_team(request.team, people=people)
    weekly = project_weekly_hours(capacity, project.id)
    first_week = next(iter(capacity.values()))[0].week_start if capacity else None
    weeks = [w.week_start for w in next(iter(capacity.values()))] if capacity else []
    return render(
        request,
        "projects/detail.html",
        {
            "project": project,
            "milestones": project.milestones.all(),
            "allocations": allocations,
            "weekly_hours": list(zip(weeks, weekly, strict=True)),
            "first_week": first_week,
            "overview": project_overview(project),
            "sprints": Sprint.objects.for_team(request.team).filter(project=project),
            "can_edit": request.membership.has_role(Role.LEAD),
        },
    )


@team_role_required(Role.LEAD)
def project_create(request):
    return modal_form(request, ProjectForm, title="New project", submit_label="Create")


@team_role_required(Role.LEAD)
def project_edit(request, pk):
    project = _project(request, pk)
    return modal_form(request, ProjectForm, instance=project, title=f"Edit {project.key}")


@require_POST
@team_role_required(Role.LEAD)
def project_toggle_archive(request, pk):
    project = _project(request, pk)
    project.archived = not project.archived
    project.save()
    return refresh_response()


@team_role_required(Role.LEAD)
def milestone_create(request, pk):
    project = _project(request, pk)
    return modal_form(
        request,
        MilestoneForm,
        instance=Milestone(project=project),
        title=f"New milestone for {project.key}",
        submit_label="Create",
    )


def _milestone(request, pk):
    return get_object_or_404(
        Milestone.objects.for_team(request.team).select_related("project"), pk=pk
    )


@team_role_required(Role.LEAD)
def milestone_edit(request, pk):
    milestone = _milestone(request, pk)
    return modal_form(request, MilestoneForm, instance=milestone, title="Edit milestone")


@require_POST
@team_role_required(Role.LEAD)
def milestone_toggle_done(request, pk):
    milestone = _milestone(request, pk)
    done = milestone.status != Milestone.Status.DONE
    milestone.status = Milestone.Status.DONE if done else Milestone.Status.PENDING
    milestone.save()
    return refresh_response()


@require_POST
@team_role_required(Role.LEAD)
def milestone_delete(request, pk):
    _milestone(request, pk).delete()
    return refresh_response()


@team_role_required(Role.VIEWER)
def milestone_list(request):
    """The same template milestone across every project, e.g. all "Performance test" milestones."""
    team = request.team
    params = request.GET
    milestones = (
        Milestone.objects.for_team(team)
        .select_related("project", "template_item")
        .order_by("due_date", "project__key")
    )
    item_id = params.get("milestone", "")
    project_id = params.get("project", "")
    status = params.get("status", "")
    if item_id.isdigit():
        milestones = milestones.filter(template_item_id=int(item_id))
    if project_id.isdigit():
        milestones = milestones.filter(project_id=int(project_id))
    if status in Milestone.Status.values:
        milestones = milestones.filter(status=status)
    return render(
        request,
        "projects/milestone_list.html",
        {
            "milestones": milestones,
            "filters": {"milestone": item_id, "project": project_id, "status": status},
            "milestone_items": TemplateMilestone.objects.for_team(team).select_related("template"),
            "projects": Project.objects.for_team(team).filter(archived=False),
            "statuses": Milestone.Status.choices,
            "phases": lists.labels(team, ListOption.Kind.MILESTONE_PHASE),
        },
    )
