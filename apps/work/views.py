from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.people.models import Person
from apps.projects.models import Project, TemplateMilestone
from apps.tenancy import lists
from apps.tenancy.crud import modal_form, refresh_response
from apps.tenancy.models import ListOption, Role
from apps.tenancy.permissions import team_role_required

from .forms import BlockForm, SprintForm, WorkItemForm
from .models import ImportJob, Sprint, WorkItem
from .services import csv_import
from .services import status as status_service

PAGE_SIZE = 50
OPEN = [WorkItem.Status.TODO, WorkItem.Status.IN_PROGRESS]


def _item(request, pk):
    return get_object_or_404(
        WorkItem.objects.for_team(request.team).select_related("project"), pk=pk
    )


def _job(request, pk):
    return get_object_or_404(
        ImportJob.objects.for_team(request.team).select_related("project"), pk=pk
    )


# ---------- work item list ----------


@team_role_required(Role.VIEWER)
def item_list(request):
    team = request.team
    items = WorkItem.objects.for_team(team).select_related("project", "assignee")
    params = request.GET
    project_id = params.get("project", "")
    status = params.get("status", "open")
    type_ = params.get("type", "")
    assignee_id = params.get("assignee", "")
    milestone_id = params.get("milestone", "")
    q = params.get("q", "").strip()
    blocked = params.get("blocked") == "1"
    sort = params.get("sort", "")

    if project_id.isdigit():
        items = items.filter(project_id=int(project_id))
    if status == "open":
        items = items.filter(current_status__in=OPEN)
    elif status in WorkItem.Status.values:
        items = items.filter(current_status=status)
    if type_ in lists.labels(team, ListOption.Kind.WORK_ITEM_TYPE):
        items = items.filter(type=type_)
    if assignee_id.isdigit():
        items = items.filter(assignee_id=int(assignee_id))
    elif assignee_id == "none":
        items = items.filter(assignee__isnull=True)
    if milestone_id.isdigit():
        # The template milestone id is shared by every project's copy of that milestone.
        items = items.filter(milestone__template_item_id=int(milestone_id))
    if blocked:
        items = items.filter(is_blocked=True)
    if q:
        items = items.filter(Q(title__icontains=q) | Q(external_id__icontains=q))

    if sort == "age":
        # Oldest first. Age is derived from started_at, falling back to created dates.
        items = sorted(items, key=lambda i: i.start_reference)
    else:
        items = items.order_by("project__key", "external_id", "id")

    page = Paginator(items, PAGE_SIZE).get_page(params.get("page"))
    query = params.copy()
    query.pop("page", None)

    context = {
        "page": page,
        "querystring": query.urlencode(),
        "filters": {
            "project": project_id,
            "status": status,
            "type": type_,
            "assignee": assignee_id,
            "milestone": milestone_id,
            "q": q,
            "blocked": blocked,
            "sort": sort,
        },
        "projects": Project.objects.for_team(team).filter(archived=False),
        "people": Person.objects.for_team(team).filter(is_active=True),
        "milestone_items": TemplateMilestone.objects.for_team(team).select_related("template"),
        "statuses": WorkItem.Status.choices,
        "types": lists.choices(team, ListOption.Kind.WORK_ITEM_TYPE, keep=type_),
        "can_edit": request.membership.has_role(Role.MEMBER),
        "can_import": request.membership.has_role(Role.LEAD),
    }
    template = "work/_list.html" if request.headers.get("HX-Request") else "work/list.html"
    return render(request, template, context)


@team_role_required(Role.MEMBER)
def item_create(request):
    initial = {}
    if request.GET.get("project", "").isdigit():
        initial["project"] = int(request.GET["project"])
    return modal_form(
        request, WorkItemForm, title="New work item", submit_label="Create", initial=initial
    )


@team_role_required(Role.MEMBER)
def item_edit(request, pk):
    item = _item(request, pk)
    return modal_form(request, WorkItemForm, instance=item, title=f"Edit {item}")


@require_POST
@team_role_required(Role.MEMBER)
def item_set_status(request, pk):
    item = _item(request, pk)
    new_status = request.POST.get("status")
    if new_status not in WorkItem.Status.values:
        return HttpResponse("Unknown status", status=400)
    status_service.change_status(item, new_status, changed_by=request.user)
    return refresh_response()


@team_role_required(Role.MEMBER)
def item_block(request, pk):
    item = _item(request, pk)
    if not item.is_open:
        return HttpResponse("Only open items can be blocked", status=400)
    return modal_form(
        request, BlockForm, instance=item, title=f"Block {item}", submit_label="Mark blocked"
    )


@require_POST
@team_role_required(Role.MEMBER)
def item_unblock(request, pk):
    status_service.set_blocked(_item(request, pk), False)
    return refresh_response()


# ---------- sprints ----------


@team_role_required(Role.LEAD)
def sprint_create(request, project_pk):
    project = get_object_or_404(Project.objects.for_team(request.team), pk=project_pk)
    return modal_form(
        request,
        SprintForm,
        instance=Sprint(project=project),
        title=f"New sprint for {project.key}",
        submit_label="Create",
    )


@team_role_required(Role.LEAD)
def sprint_edit(request, pk):
    sprint = get_object_or_404(Sprint.objects.for_team(request.team), pk=pk)
    return modal_form(request, SprintForm, instance=sprint, title="Edit sprint")


@require_POST
@team_role_required(Role.LEAD)
def sprint_delete(request, pk):
    get_object_or_404(Sprint.objects.for_team(request.team), pk=pk).delete()
    return refresh_response()


# ---------- CSV import ----------


@team_role_required(Role.LEAD)
def import_start(request):
    projects = Project.objects.for_team(request.team).filter(archived=False)
    error = None
    if request.method == "POST":
        project = projects.filter(pk=request.POST.get("project") or 0).first()
        upload = request.FILES.get("file")
        if project is None:
            error = "Choose a project."
        elif upload is None:
            error = "Choose a CSV file."
        else:
            try:
                text = csv_import.decode_upload(upload.read(csv_import.MAX_BYTES + 1))
                headers, _rows = csv_import.read_csv(text)
            except csv_import.CsvError as exc:
                error = str(exc)
            else:
                job = ImportJob.objects.create(
                    team=request.team,
                    project=project,
                    filename=upload.name[:255],
                    raw_data=text,
                    mapping=csv_import.guess_mapping(headers),
                    created_by=request.user,
                )
                return redirect("work:import_map", pk=job.pk)
    return render(
        request,
        "work/import_start.html",
        {
            "projects": projects,
            "error": error,
            "jobs": ImportJob.objects.for_team(request.team)
            .defer("raw_data")
            .select_related("project")[:20],
        },
        status=422 if error else 200,
    )


def _editable_job(request, pk):
    job = _job(request, pk)
    return job, (
        redirect("work:import_result", pk=job.pk)
        if job.status == ImportJob.Status.COMPLETED
        else None
    )


@team_role_required(Role.LEAD)
def import_map(request, pk):
    job, done = _editable_job(request, pk)
    if done:
        return done
    try:
        headers, rows = csv_import.read_csv(job.raw_data)
    except csv_import.CsvError as exc:
        messages.error(request, str(exc))
        return redirect("work:import_start")

    errors = []
    if request.method == "POST":
        mapping = {
            name: int(request.POST[name])
            for name in csv_import.FIELDS
            if request.POST.get(name, "").isdigit() and int(request.POST[name]) < len(headers)
        }
        errors = csv_import.validate_mapping(mapping)
        job.mapping = mapping
        job.options = {**job.options, "dayfirst": request.POST.get("dayfirst") == "on"}
        if not errors:
            job.save(update_fields=["mapping", "options"])
            return redirect("work:import_preview", pk=job.pk)

    fields = [
        {
            "name": name,
            "label": label,
            "required": required,
            "selected": job.mapping.get(name),
        }
        for name, (label, required) in csv_import.FIELDS.items()
    ]
    return render(
        request,
        "work/import_map.html",
        {
            "job": job,
            "fields": fields,
            "columns": list(enumerate(headers)),
            "sample": rows[:3],
            "sample_headers": headers,
            "errors": errors,
            "dayfirst": job.options.get("dayfirst", False),
            "row_count": len(rows),
        },
        status=422 if errors else 200,
    )


@team_role_required(Role.LEAD)
def import_preview(request, pk):
    job, done = _editable_job(request, pk)
    if done:
        return done
    if csv_import.validate_mapping(job.mapping):
        return redirect("work:import_map", pk=job.pk)

    if request.method == "POST":
        overrides = {
            key.removeprefix("status::"): value
            for key, value in request.POST.items()
            if key.startswith("status::") and value in WorkItem.Status.values
        }
        job.options = {**job.options, "status_overrides": overrides}
        job.save(update_fields=["options"])
        return redirect("work:import_preview", pk=job.pk)

    plan = csv_import.plan_import(job)
    return render(
        request,
        "work/import_preview.html",
        {
            "job": job,
            "plan": plan,
            "creates": plan.count("create"),
            "updates": plan.count("update"),
            "unchanged": plan.count("unchanged"),
            "errors": plan.errors[:100],
            "error_count": len(plan.errors),
            "status_values": sorted(plan.status_values.values(), key=lambda v: -v["count"]),
            "statuses": WorkItem.Status.choices,
            "sample": [r for r in plan.results if r.parsed][:5],
        },
    )


@require_POST
@team_role_required(Role.LEAD)
def import_confirm(request, pk):
    job, done = _editable_job(request, pk)
    if done:
        return done
    if csv_import.validate_mapping(job.mapping):
        return redirect("work:import_map", pk=job.pk)
    csv_import.apply_import(job, user=request.user)
    return redirect("work:import_result", pk=job.pk)


@team_role_required(Role.LEAD)
def import_result(request, pk):
    job = _job(request, pk)
    return render(request, "work/import_result.html", {"job": job})


@team_role_required(Role.LEAD)
def import_template(request):
    response = HttpResponse(csv_import.TEMPLATE_CSV, content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="work-items-template.csv"'
    return response


@team_role_required(Role.LEAD)
def import_errors_csv(request, pk):
    job = _job(request, pk)
    response = HttpResponse(csv_import.errors_as_csv(job), content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="import-{job.pk}-errors.csv"'
    return response
