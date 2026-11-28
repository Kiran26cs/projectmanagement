from django.urls import path

from . import views

app_name = "work"

urlpatterns = [
    path("", views.item_list, name="list"),
    path("items/new/", views.item_create, name="item_create"),
    path("items/<int:pk>/edit/", views.item_edit, name="item_edit"),
    path("items/<int:pk>/status/", views.item_set_status, name="item_set_status"),
    path("items/<int:pk>/block/", views.item_block, name="item_block"),
    path("items/<int:pk>/unblock/", views.item_unblock, name="item_unblock"),
    path("projects/<int:project_pk>/sprints/new/", views.sprint_create, name="sprint_create"),
    path("sprints/<int:pk>/edit/", views.sprint_edit, name="sprint_edit"),
    path("sprints/<int:pk>/delete/", views.sprint_delete, name="sprint_delete"),
    path("import/", views.import_start, name="import_start"),
    path("import/template.csv", views.import_template, name="import_template"),
    path("import/<int:pk>/map/", views.import_map, name="import_map"),
    path("import/<int:pk>/preview/", views.import_preview, name="import_preview"),
    path("import/<int:pk>/confirm/", views.import_confirm, name="import_confirm"),
    path("import/<int:pk>/", views.import_result, name="import_result"),
    path("import/<int:pk>/errors.csv", views.import_errors_csv, name="import_errors_csv"),
]
