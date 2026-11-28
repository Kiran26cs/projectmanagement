from django.urls import path

from . import views

app_name = "tenancy"

urlpatterns = [
    path("members/", views.members, name="members"),
    path("members/invite/", views.invite, name="invite"),
    path("members/invitations/<int:pk>/revoke/", views.revoke_invitation, name="revoke_invitation"),
    path("members/<int:pk>/role/", views.change_role, name="change_role"),
    path("members/<int:pk>/remove/", views.remove_member, name="remove_member"),
    path("lists/", views.lists_page, name="lists"),
    path("lists/<str:kind>/new/", views.list_option_create, name="list_option_create"),
    path("lists/option/<int:pk>/edit/", views.list_option_edit, name="list_option_edit"),
    path(
        "lists/option/<int:pk>/move/<str:direction>/",
        views.list_option_move,
        name="list_option_move",
    ),
    path("lists/option/<int:pk>/archive/", views.list_option_archive, name="list_option_archive"),
    path("lists/option/<int:pk>/delete/", views.list_option_delete, name="list_option_delete"),
    path("switch-team/", views.switch_team, name="switch_team"),
]
