from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import lists, services
from .crud import modal_form, refresh_response
from .forms import InviteForm, ListOptionForm
from .middleware import SESSION_KEY
from .models import Invitation, ListOption, Membership, Role
from .permissions import team_role_required


def _panel(request, *, form=None, error=None, status=200):
    """Render the members panel (HTMX fragment) or, for plain requests, the full page."""
    membership = request.membership
    can_manage = membership.has_role(Role.LEAD)
    context = {
        "team": request.team,
        "members": Membership.objects.filter(team=request.team)
        .select_related("user")
        .order_by("user__email"),
        "invitations": Invitation.objects.pending().filter(team=request.team),
        "can_manage": can_manage,
        "is_owner": membership.role == Role.OWNER,
        "roles": Role.choices,
        "error": error,
        "invite_form": form
        or (InviteForm(team=request.team, actor_membership=membership) if can_manage else None),
    }
    template = (
        "tenancy/partials/members_panel.html"
        if request.headers.get("HX-Request")
        else "tenancy/members.html"
    )
    return render(request, template, context, status=status)


@team_role_required(Role.VIEWER)
def members(request):
    return _panel(request)


@require_POST
@team_role_required(Role.LEAD)
def invite(request):
    form = InviteForm(request.POST, team=request.team, actor_membership=request.membership)
    if not form.is_valid():
        return _panel(request, form=form, status=422)
    services.create_invitation(
        request.team,
        form.cleaned_data["email"],
        form.cleaned_data["role"],
        invited_by=request.user,
        login_url=request.build_absolute_uri(reverse("account_login")),
    )
    return _panel(request)


@require_POST
@team_role_required(Role.LEAD)
def revoke_invitation(request, pk):
    get_object_or_404(Invitation, pk=pk, team=request.team).delete()
    return _panel(request)


@require_POST
@team_role_required(Role.OWNER)
def change_role(request, pk):
    target = get_object_or_404(Membership, pk=pk, team=request.team)
    role = request.POST.get("role")
    if role not in Role.values:
        return _panel(request, error="Unknown role.", status=422)
    try:
        services.change_role(target, role)
    except ValidationError as exc:
        return _panel(request, error=exc.message, status=422)
    return _panel(request)


@require_POST
@team_role_required(Role.OWNER)
def remove_member(request, pk):
    target = get_object_or_404(Membership, pk=pk, team=request.team)
    try:
        services.remove_member(target)
    except ValidationError as exc:
        return _panel(request, error=exc.message, status=422)
    if target.user_id == request.user.id:
        if request.headers.get("HX-Request"):
            return HttpResponse(headers={"HX-Redirect": reverse("home")})
        return redirect("home")
    return _panel(request)


@require_POST
def switch_team(request):
    try:
        team_id = int(request.POST.get("team_id", ""))
    except ValueError:
        raise Http404 from None
    if not any(m.team_id == team_id for m in request.memberships):
        raise Http404
    request.session[SESSION_KEY] = team_id
    return redirect("home")


# ---------- editable lists (Settings > Lists) ----------

LIST_SECTIONS = [
    (
        ListOption.Kind.WORK_ITEM_TYPE,
        "Work item types",
        "The type choices on work items (for example Story, Bug).",
    ),
    (
        ListOption.Kind.MILESTONE_PHASE,
        "Milestone phases",
        "The phase choices on project milestones (for example Design, Build).",
    ),
    (
        ListOption.Kind.PROJECT_STATUS,
        "Project statuses",
        "The status choices on projects. Each one counts as a fixed behaviour so reports keep "
        "working.",
    ),
]


def _usage(team) -> dict[str, dict[str, int]]:
    """How many records use each stored value, per list."""
    from django.db.models import Count

    from apps.projects.models import Milestone, Project
    from apps.work.models import WorkItem

    def counts(model, field):
        rows = model.objects.for_team(team).values(field).annotate(n=Count("id"))
        return {row[field]: row["n"] for row in rows}

    return {
        ListOption.Kind.WORK_ITEM_TYPE: counts(WorkItem, "type"),
        ListOption.Kind.MILESTONE_PHASE: counts(Milestone, "phase"),
        ListOption.Kind.PROJECT_STATUS: counts(Project, "status"),
    }


@team_role_required(Role.VIEWER)
def lists_page(request):
    team = request.team
    lists.seed_team(team)
    usage = _usage(team)
    sections = []
    for kind, title, hint in LIST_SECTIONS:
        rows = lists.options(team, kind, include_archived=True)
        active = [o for o in rows if not o.archived]
        sections.append(
            {
                "kind": kind,
                "title": title,
                "hint": hint,
                "has_behavior": kind == ListOption.Kind.PROJECT_STATUS,
                "rows": [
                    {
                        "option": o,
                        "in_use": usage[kind].get(o.key, 0),
                        "first": bool(active) and not o.archived and o.pk == active[0].pk,
                        "last": bool(active) and not o.archived and o.pk == active[-1].pk,
                        "only_active": len(active) == 1 and not o.archived,
                    }
                    for o in rows
                ],
            }
        )
    return render(
        request,
        "tenancy/lists.html",
        {"sections": sections, "can_manage": request.membership.has_role(Role.LEAD)},
    )


def _option(request, pk):
    return get_object_or_404(ListOption.objects.for_team(request.team), pk=pk)


@team_role_required(Role.LEAD)
def list_option_create(request, kind):
    if kind not in ListOption.Kind.values:
        raise Http404
    label = dict(ListOption.Kind.choices)[kind]
    return modal_form(
        request,
        ListOptionForm,
        instance=ListOption(kind=kind),
        title=f"Add to {label.lower()}",
        submit_label="Add",
    )


@team_role_required(Role.LEAD)
def list_option_edit(request, pk):
    option = _option(request, pk)
    return modal_form(request, ListOptionForm, instance=option, title=f"Edit {option.label}")


@require_POST
@team_role_required(Role.LEAD)
def list_option_move(request, pk, direction):
    option = _option(request, pk)
    if direction not in ("up", "down"):
        return HttpResponse("Unknown direction", status=400)
    siblings = lists.options(request.team, option.kind)
    if option not in siblings:
        return HttpResponse("Archived values cannot be moved", status=400)
    index = siblings.index(option)
    swap = index - 1 if direction == "up" else index + 1
    if 0 <= swap < len(siblings):
        siblings[index], siblings[swap] = siblings[swap], siblings[index]
        for position, row in enumerate(siblings, start=1):
            if row.position != position:
                row.position = position
                row.save(update_fields=["position"])
    return refresh_response()


@require_POST
@team_role_required(Role.LEAD)
def list_option_archive(request, pk):
    """Archive or restore a value. The last active value of a list cannot be archived."""
    option = _option(request, pk)
    if not option.archived and len(lists.options(request.team, option.kind)) <= 1:
        return HttpResponse("A list needs at least one active value", status=400)
    option.archived = not option.archived
    option.save(update_fields=["archived"])
    return refresh_response()


@require_POST
@team_role_required(Role.LEAD)
def list_option_delete(request, pk):
    """Delete a value nothing uses. Values in use can only be archived."""
    option = _option(request, pk)
    if _usage(request.team)[option.kind].get(option.key, 0):
        return HttpResponse("This value is in use; archive it instead", status=400)
    if not option.archived and len(lists.options(request.team, option.kind)) <= 1:
        return HttpResponse("A list needs at least one active value", status=400)
    option.delete()
    return refresh_response()
