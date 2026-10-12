from datetime import timedelta

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.tenancy import services
from apps.tenancy.models import Invitation, Membership, Role
from tests.isolation_app.models import Widget

pytestmark = pytest.mark.django_db


def test_for_team_never_leaks_across_teams(team_a, team_b):
    Widget.objects.create(team=team_a, name="a")
    Widget.objects.create(team=team_b, name="b")
    assert list(Widget.objects.for_team(team_a).values_list("name", flat=True)) == ["a"]
    assert list(Widget.objects.for_team(team_b).values_list("name", flat=True)) == ["b"]


def test_session_team_is_ignored_when_user_is_not_a_member(login, owner_a, team_a, team_b):
    client = login(owner_a)
    session = client.session
    session["current_team_id"] = team_b.id
    session.save()
    response = client.get(reverse("tenancy:members"))
    assert response.context["team"] == team_a


def test_members_page_shows_only_current_team(login, owner_a, make_user, team_b):
    make_user("other@example.com", team_b)
    html = login(owner_a).get(reverse("tenancy:members")).content.decode()
    assert "owner-a@example.com" in html
    assert "other@example.com" not in html


def test_cannot_switch_to_foreign_team(login, owner_a, team_b):
    response = login(owner_a).post(reverse("tenancy:switch_team"), {"team_id": team_b.id})
    assert response.status_code == 404


def test_switch_team_between_own_teams(login, owner_a, team_b):
    Membership.objects.create(user=owner_a, team=team_b, role=Role.VIEWER)
    client = login(owner_a)
    assert client.post(reverse("tenancy:switch_team"), {"team_id": team_b.id}).status_code == 302
    assert client.get(reverse("tenancy:members")).context["team"] == team_b


def test_cannot_touch_another_teams_member_or_invitation(login, owner_a, make_user, team_b):
    victim = make_user("victim@example.com", team_b)
    pk = victim.memberships.get().pk
    invitation = Invitation.objects.create(team=team_b, email="x@example.com")
    client = login(owner_a)
    assert client.post(reverse("tenancy:remove_member", args=[pk])).status_code == 404
    assert (
        client.post(reverse("tenancy:change_role", args=[pk]), {"role": "owner"}).status_code == 404
    )
    assert (
        client.post(reverse("tenancy:revoke_invitation", args=[invitation.pk])).status_code == 404
    )
    assert Membership.objects.filter(user=victim, role=Role.MEMBER).exists()


def test_viewer_and_member_cannot_invite(login, make_user, team_a):
    for role in (Role.VIEWER, Role.MEMBER):
        user = make_user(f"{role}@example.com", team_a, role)
        response = login(user).post(
            reverse("tenancy:invite"), {"email": "new@example.com", "role": "member"}
        )
        assert response.status_code == 403
    assert not Invitation.objects.exists()


def test_viewer_can_view_members(login, make_user, team_a):
    user = make_user("v@example.com", team_a, Role.VIEWER)
    assert login(user).get(reverse("tenancy:members")).status_code == 200


def test_lead_can_invite_member_but_not_owner(login, make_user, team_a):
    lead = make_user("lead@example.com", team_a, Role.LEAD)
    client = login(lead)
    ok = client.post(reverse("tenancy:invite"), {"email": "A@Example.com", "role": "member"})
    assert ok.status_code == 200
    assert Invitation.objects.get().email == "a@example.com"
    assert len(mail.outbox) == 1
    bad = client.post(reverse("tenancy:invite"), {"email": "b@example.com", "role": "owner"})
    assert bad.status_code == 422
    assert Invitation.objects.count() == 1


def test_duplicate_invite_and_existing_member_rejected(login, owner_a):
    client = login(owner_a)
    client.post(reverse("tenancy:invite"), {"email": "dup@example.com", "role": "member"})
    again = client.post(reverse("tenancy:invite"), {"email": "dup@example.com", "role": "member"})
    assert again.status_code == 422
    existing = client.post(reverse("tenancy:invite"), {"email": owner_a.email, "role": "member"})
    assert existing.status_code == 422


def test_only_owner_can_change_roles(login, make_user, team_a):
    lead = make_user("lead@example.com", team_a, Role.LEAD)
    target = make_user("m@example.com", team_a)
    response = login(lead).post(
        reverse("tenancy:change_role", args=[target.memberships.get().pk]), {"role": "lead"}
    )
    assert response.status_code == 403


def test_owner_changes_role(login, owner_a, make_user, team_a):
    target = make_user("m@example.com", team_a)
    login(owner_a).post(
        reverse("tenancy:change_role", args=[target.memberships.get().pk]), {"role": "lead"}
    )
    assert target.memberships.get().role == Role.LEAD


def test_last_owner_cannot_be_demoted_or_removed(login, owner_a):
    membership = owner_a.memberships.get()
    client = login(owner_a)
    demote = client.post(reverse("tenancy:change_role", args=[membership.pk]), {"role": "member"})
    remove = client.post(reverse("tenancy:remove_member", args=[membership.pk]))
    assert demote.status_code == remove.status_code == 422
    membership.refresh_from_db()
    assert membership.role == Role.OWNER


def test_expired_invitation_can_be_reissued(owner_a, team_a):
    Invitation.objects.create(
        team=team_a, email="old@example.com", expires_at=timezone.now() - timedelta(days=1)
    )
    services.create_invitation(team_a, "old@example.com", Role.MEMBER, owner_a, "http://x/")
    assert Invitation.objects.pending().filter(email="old@example.com").count() == 1


def test_accepting_invitation_for_second_team_adds_membership(make_user, team_a, team_b):
    user = make_user("multi@example.com", team_a)
    Invitation.objects.create(team=team_b, email="multi@example.com", role=Role.LEAD)
    services.accept_pending_invitations(user)
    assert set(user.memberships.values_list("team_id", "role")) == {
        (team_a.id, Role.MEMBER),
        (team_b.id, Role.LEAD),
    }
