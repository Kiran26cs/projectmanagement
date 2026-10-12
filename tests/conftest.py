import pytest
from django.contrib.auth import get_user_model

from apps.tenancy.models import Membership, Organization, Role, Team


@pytest.fixture
def org(db):
    return Organization.objects.create(name="Acme")


@pytest.fixture
def team_a(org):
    return Team.objects.create(organization=org, name="Alpha")


@pytest.fixture
def team_b(org):
    return Team.objects.create(organization=org, name="Beta")


@pytest.fixture
def make_user(db):
    def make(email, team=None, role=Role.MEMBER):
        user = get_user_model().objects.create_user(email=email)
        if team is not None:
            Membership.objects.create(user=user, team=team, role=role)
        return user

    return make


@pytest.fixture
def owner_a(make_user, team_a):
    return make_user("owner-a@example.com", team_a, Role.OWNER)


@pytest.fixture
def login(client):
    def do(user):
        client.force_login(user)
        return client

    return do
