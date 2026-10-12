from datetime import timedelta
from io import StringIO

import pytest
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.auth import get_user_model
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.management import call_command
from django.db import IntegrityError
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts.adapters import AccountAdapter, SocialAccountAdapter
from apps.tenancy.models import Invitation, Membership, Role

pytestmark = pytest.mark.django_db
User = get_user_model()


def google_login(email, verified=True):
    user = User(email=email)
    return SocialLogin(
        user=user,
        account=SocialAccount(provider="google", uid=f"uid-{email}"),
        email_addresses=[EmailAddress(email=email, verified=verified, primary=True)],
    )


def invite(team, email, role=Role.MEMBER, **kwargs):
    return Invitation.objects.create(team=team, email=email, role=role, **kwargs)


def test_user_email_is_lowercased_and_unique_case_insensitively():
    user = User.objects.create_user(email="Mixed@Example.com")
    assert user.email == "mixed@example.com"
    assert not user.has_usable_password()
    with pytest.raises(IntegrityError):
        User.objects.create_user(email="MIXED@example.com")


def test_local_signup_is_closed():
    assert AccountAdapter().is_open_for_signup(RequestFactory().get("/")) is False


def test_uninvited_google_account_is_rejected(team_a):
    assert not SocialAccountAdapter().is_open_for_signup(None, google_login("stranger@example.com"))


def test_invited_google_account_is_admitted(team_a):
    invite(team_a, "new@example.com")
    assert SocialAccountAdapter().is_open_for_signup(None, google_login("New@Example.com"))


def test_unverified_email_is_rejected_even_with_invite(team_a):
    invite(team_a, "new@example.com")
    assert not SocialAccountAdapter().is_open_for_signup(
        None, google_login("new@example.com", verified=False)
    )


def test_expired_invitation_does_not_admit(team_a):
    invite(team_a, "late@example.com", expires_at=timezone.now() - timedelta(days=1))
    assert not SocialAccountAdapter().is_open_for_signup(None, google_login("late@example.com"))


def test_domain_restriction_blocks_other_domains(org, team_a):
    org.allowed_email_domains = ["acme.com"]
    org.save()
    invite(team_a, "outsider@gmail.com")
    assert not SocialAccountAdapter().is_open_for_signup(None, google_login("outsider@gmail.com"))
    invite(team_a, "insider@acme.com")
    assert SocialAccountAdapter().is_open_for_signup(None, google_login("insider@acme.com"))


def test_signup_creates_membership_with_invited_role(team_a):
    invite(team_a, "lead@example.com", Role.LEAD)
    request = RequestFactory().get("/")
    SessionMiddleware(lambda r: None).process_request(request)
    user = SocialAccountAdapter().save_user(request, google_login("lead@example.com"))
    membership = Membership.objects.get(user=user)
    assert (membership.team, membership.role) == (team_a, Role.LEAD)
    assert Invitation.objects.get(email="lead@example.com").accepted_at is not None


def test_createfirstowner_is_idempotent():
    for _ in range(2):
        call_command("createfirstowner", email="Boss@Example.com", stdout=StringIO())
    membership = Membership.objects.get()
    assert membership.user.email == "boss@example.com"
    assert membership.role == Role.OWNER


def test_first_owner_is_connected_to_their_google_login(team_a, make_user):
    owner = make_user("boss@example.com", team_a, Role.OWNER)
    request = RequestFactory().get("/")
    SessionMiddleware(lambda r: None).process_request(request)
    sociallogin = google_login("Boss@example.com")
    SocialAccountAdapter().pre_social_login(request, sociallogin)
    assert sociallogin.user == owner
    assert SocialAccount.objects.filter(user=owner, provider="google").exists()
    assert User.objects.count() == 1
