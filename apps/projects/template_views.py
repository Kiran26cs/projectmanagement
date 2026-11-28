from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.tenancy import lists
from apps.tenancy.crud import modal_form, refresh_response
from apps.tenancy.models import Role
from apps.tenancy.permissions import team_role_required

from . import milestone_templates as mt
from .forms import MilestoneTemplateForm, TemplateMilestoneForm
from .models import MilestoneTemplate, TemplateMilestone


def _template(request, pk):
    return get_object_or_404(MilestoneTemplate.objects.for_team(request.team), pk=pk)


def _item(request, pk):
    return get_object_or_404(
        TemplateMilestone.objects.for_team(request.team).select_related("template"), pk=pk
    )


@team_role_required(Role.VIEWER)
def template_list(request):
    mt.seed_default_template(request.team)
    templates = MilestoneTemplate.objects.for_team(request.team).prefetch_related(
        "items__milestones"
    )
    rows = []
    for template in templates:
        items = list(template.items.all())
        active = [i for i in items if not i.archived]
        rows.append(
            {
                "template": template,
                "items": [
                    {
                        "item": item,
                        "used": len(item.milestones.all()),
                        "first": not item.archived and item.pk == active[0].pk,
                        "last": not item.archived and item.pk == active[-1].pk,
                    }
                    for item in items
                ],
            }
        )
    return render(
        request,
        "projects/milestone_templates.html",
        {
            "rows": rows,
            "phases": lists.labels(request.team, lists.Kind.MILESTONE_PHASE),
            "can_manage": request.membership.has_role(Role.LEAD),
        },
    )


@team_role_required(Role.LEAD)
def template_create(request):
    return modal_form(
        request, MilestoneTemplateForm, title="New milestone template", submit_label="Create"
    )


@team_role_required(Role.LEAD)
def template_edit(request, pk):
    template = _template(request, pk)
    return modal_form(
        request, MilestoneTemplateForm, instance=template, title=f"Edit {template.name}"
    )


@require_POST
@team_role_required(Role.LEAD)
def template_archive(request, pk):
    """Archive or restore a template. Existing projects keep their milestones either way."""
    template = _template(request, pk)
    template.archived = not template.archived
    if template.archived:
        template.is_default = False
    template.save(update_fields=["archived", "is_default"])
    return refresh_response()


@team_role_required(Role.LEAD)
def item_create(request, pk):
    template = _template(request, pk)
    return modal_form(
        request,
        TemplateMilestoneForm,
        instance=TemplateMilestone(template=template),
        title=f"Add milestone to {template.name}",
        submit_label="Add",
    )


@team_role_required(Role.LEAD)
def item_edit(request, pk):
    item = _item(request, pk)
    return modal_form(request, TemplateMilestoneForm, instance=item, title=f"Edit {item.name}")


@require_POST
@team_role_required(Role.LEAD)
def item_archive(request, pk):
    """Template milestones are never deleted; archive one to stop copying it to new projects."""
    item = _item(request, pk)
    item.archived = not item.archived
    item.save(update_fields=["archived"])
    return refresh_response()


@require_POST
@team_role_required(Role.LEAD)
def item_move(request, pk, direction):
    item = _item(request, pk)
    if direction not in ("up", "down"):
        return HttpResponse("Unknown direction", status=400)
    siblings = list(item.template.items.filter(archived=False))
    if item not in siblings:
        return HttpResponse("Archived milestones cannot be moved", status=400)
    index = siblings.index(item)
    swap = index - 1 if direction == "up" else index + 1
    if 0 <= swap < len(siblings):
        siblings[index], siblings[swap] = siblings[swap], siblings[index]
        for position, row in enumerate(siblings, start=1):
            if row.position != position:
                row.position = position
                row.save(update_fields=["position"])
    return refresh_response()
