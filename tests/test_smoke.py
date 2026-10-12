import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_health_is_public(client):
    assert client.get(reverse("health")).status_code == 200


def test_home_requires_login(client):
    response = client.get(reverse("home"))
    assert response.status_code == 302
    assert reverse("account_login") in response["Location"]


def test_login_page_has_google_button(client):
    html = client.get(reverse("account_login")).content.decode()
    assert "Sign in with Google" in html


def test_home_has_layout_shell(login, owner_a):
    html = login(owner_a).get(reverse("home")).content.decode()
    assert "app-sidebar" in html
    assert "htmx.org" in html
    assert "bootstrap" in html


def test_user_without_team_sees_no_team_page(login, make_user):
    response = login(make_user("lonely@example.com")).get(reverse("home"))
    assert response.status_code == 403
    assert "not a member of any team" in response.content.decode()
