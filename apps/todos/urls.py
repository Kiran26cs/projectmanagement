from django.urls import path

from . import views

app_name = "todos"

urlpatterns = [
    path("", views.item_list, name="list"),
    path("new/", views.item_create , name="create"),
    path("<int:pk>/edit/", views.item_edit, name="edit"),
    path("<int:pk>/done/", views.item_toggle_done, name="toggle_done"),
    path("<int:pk>/delete/", views.item_delete, name="delete")
]
