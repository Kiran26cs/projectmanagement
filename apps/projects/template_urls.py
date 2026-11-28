from django.urls import path

from . import template_views as views

app_name = "mtemplates"

urlpatterns = [
    path("", views.template_list, name="list"),
    path("new/", views.template_create, name="create"),
    path("<int:pk>/edit/", views.template_edit, name="edit"),
    path("<int:pk>/archive/", views.template_archive, name="archive"),
    path("<int:pk>/items/new/", views.item_create, name="item_create"),
    path("items/<int:pk>/edit/", views.item_edit, name="item_edit"),
    path("items/<int:pk>/archive/", views.item_archive, name="item_archive"),
    path("items/<int:pk>/move/<str:direction>/", views.item_move, name="item_move"),
]
