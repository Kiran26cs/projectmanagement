from django.contrib import admin
from django.urls import include, path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("health/", views.health, name="health"),
    path("accounts/", include("allauth.urls")),
    path("settings/milestone-templates/", include("apps.projects.template_urls")),
    path("settings/", include("apps.tenancy.urls")),
    path("projects/", include("apps.projects.urls")),
    path("people/", include("apps.people.urls")),
    path("work/", include("apps.work.urls")),
    path("admin/", admin.site.urls),
    path("todos/", include("apps.todos.urls"))
]
