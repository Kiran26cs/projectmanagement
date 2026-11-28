from django.urls import path

from . import views

app_name = "people"

urlpatterns = [
    path("", views.person_list, name="list"),
    path("new/", views.person_create, name="create"),
    path("<int:pk>/", views.person_detail, name="detail"),
    path("<int:pk>/edit/", views.person_edit, name="edit"),
    path("<int:pk>/skills/add/", views.skill_add, name="skill_add"),
    path("skills/<int:pk>/remove/", views.skill_remove, name="skill_remove"),
    path("<int:pk>/review/", views.person_review, name="review"),
    path("<int:pk>/review.csv", views.person_review_csv, name="review_csv"),
    path("<int:pk>/notes/new/", views.review_note_create, name="note_create"),
    path("notes/<int:pk>/edit/", views.review_note_edit, name="note_edit"),
    path("notes/<int:pk>/delete/", views.review_note_delete, name="note_delete"),
    path("allocations/new/", views.allocation_create, name="allocation_create"),
    path("allocations/<int:pk>/edit/", views.allocation_edit, name="allocation_edit"),
    path("allocations/<int:pk>/delete/", views.allocation_delete, name="allocation_delete"),
    path("leave/new/", views.leave_create, name="leave_create"),
    path("leave/<int:pk>/edit/", views.leave_edit, name="leave_edit"),
    path("leave/<int:pk>/delete/", views.leave_delete, name="leave_delete"),
    path("holidays/", views.holiday_list, name="holidays"),
    path("holidays/new/", views.holiday_create, name="holiday_create"),
    path("holidays/<int:pk>/edit/", views.holiday_edit, name="holiday_edit"),
    path("holidays/<int:pk>/delete/", views.holiday_delete, name="holiday_delete"),
]
