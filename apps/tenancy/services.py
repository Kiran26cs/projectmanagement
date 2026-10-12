from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import Invitation, Membership, Role


def pending_invitations_for(email: str):
    """Open, unexpired invitations for this email."""
    return Invitation.objects.pending().filter(email=email.strip().lower())


def can_join(email: str) -> bool:
    """True if an open invitation exists whose organization allows this email's domain."""
    return any(
        i.team.organization.allows_email(email)
        for i in pending_invitations_for(email).select_related("team__organization")
    )


def accept_pending_invitations(user) -> list[Membership]:
    """Turn every open invitation for the user's email into a membership."""
    accepted = []
    now = timezone.now()
    with transaction.atomic():
        for invitation in pending_invitations_for(user.email).select_related("team__organization"):
            if not invitation.team.organization.allows_email(user.email):
                continue
            membership, _ = Membership.objects.get_or_create(
                user=user, team=invitation.team, defaults={"role": invitation.role}
            )
            invitation.accepted_at = now
            invitation.save(update_fields=["accepted_at"])
            accepted.append(membership)
    return accepted


def validate_invitation(team, email: str):
    email = email.strip().lower()
    if not team.organization.allows_email(email):
        raise ValidationError(f"{email} is not in this organization's allowed email domains.")
    if Membership.objects.filter(team=team, user__email__iexact=email).exists():
        raise ValidationError(f"{email} is already a member of this team.")
    if Invitation.objects.pending().filter(team=team, email=email).exists():
        raise ValidationError(f"{email} already has a pending invitation.")


def create_invitation(team, email: str, role: str, invited_by, login_url: str) -> Invitation:
    validate_invitation(team, email)
    # An expired, unaccepted invite would collide with the one-open-per-email constraint.
    Invitation.objects.filter(
        team=team, email=email.strip().lower(), accepted_at__isnull=True
    ).delete()
    invitation = Invitation.objects.create(team=team, email=email, role=role, invited_by=invited_by)
    send_mail(
        subject=f"You're invited to {team.name}",
        message=(
            f"{invited_by.email} invited you to join {team} as {invitation.get_role_display()}.\n\n"
            f"Sign in with the Google account for {invitation.email}: {login_url}\n"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[invitation.email],
    )
    return invitation


def _owner_count(team) -> int:
    return Membership.objects.filter(team=team, role=Role.OWNER).count()


def change_role(membership: Membership, new_role: str):
    if (
        membership.role == Role.OWNER
        and new_role != Role.OWNER
        and _owner_count(membership.team) <= 1
    ):
        raise ValidationError("A team needs at least one owner.")
    membership.role = new_role
    membership.save(update_fields=["role"])


def remove_member(membership: Membership):
    if membership.role == Role.OWNER and _owner_count(membership.team) <= 1:
        raise ValidationError("A team needs at least one owner.")
    membership.delete()
