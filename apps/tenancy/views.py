from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import services
from .forms import InviteForm
from .middleware import SESSION_KEY
from .models import Invitation, Membership, Role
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
