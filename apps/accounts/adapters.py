from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import redirect

from apps.tenancy import services


def verified_email(sociallogin) -> str | None:
    """The sociallogin's primary email, only if the provider verified it."""
    email = (sociallogin.user.email or "").strip().lower()
    for address in sociallogin.email_addresses:
        if address.verified and address.email.strip().lower() == email:
            return email
    return None


class AccountAdapter(DefaultAccountAdapter):
    """Local (email/password) signup is disabled; accounts come from Google only."""

    def is_open_for_signup(self, request):
        return False


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Invite-only: a new user is admitted only with a pending invitation for a verified email."""

    def pre_social_login(self, request, sociallogin):
        email = verified_email(sociallogin)
        if email is None:
            messages.error(request, "Your Google account has no verified email address.")
            raise ImmediateHttpResponse(redirect("account_login"))

        if not sociallogin.is_existing:
            # An owner or invited user may already exist (e.g. from createfirstowner).
            user = get_user_model().objects.filter(email__iexact=email).first()
            if user is not None:
                sociallogin.connect(request, user)

        if sociallogin.user.pk:
            services.accept_pending_invitations(sociallogin.user)

    def is_open_for_signup(self, request, sociallogin):
        email = verified_email(sociallogin)
        return email is not None and services.can_join(email)

    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form)
        services.accept_pending_invitations(user)
        return user
