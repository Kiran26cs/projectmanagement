from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.projects.models import Project
from apps.tenancy.crud import modal_form, refresh_response
from apps.tenancy.models import Role
from apps.tenancy.permissions import team_role_required

from .forms import AllocationForm, HolidayForm, LeaveForm, PersonForm, PersonSkillForm
from .models import Allocation, Holiday, Leave, Person, PersonSkill
from .services.capacity import capacity_for_team


def _person(request, pk):
    return get_object_or_404(Person.objects.for_team(request.team), pk=pk)


def _can_edit(request):
    return request.membership.has_role(Role.LEAD)


@team_role_required(Role.VIEWER)
def person_list(request):
    people = Person.objects.for_team(request.team)
    q = request.GET.get("q", "").strip()
    show_inactive = request.GET.get("inactive") == "1"
    if q:
        people = people.filter(Q(name__icontains=q) | Q(title__icontains=q))
    if not show_inactive:
        people = people.filter(is_active=True)
    people = list(people)

    capacity = capacity_for_team(request.team, people=people)
    rows = []
    for person in people:
        weeks = capacity[person.id]
        rows.append(
            {
                "person": person,
                "this_week": weeks[0],
                "peak_percent": max(w.peak_percent for w in weeks),
                "over_allocated": any(w.over_allocated for w in weeks),
            }
        )

    template = "people/_list.html" if request.headers.get("HX-Request") else "people/list.html"
    return render(
        request,
        template,
        {"rows": rows, "q": q, "show_inactive": show_inactive, "can_edit": _can_edit(request)},
    )


@team_role_required(Role.VIEWER)
def person_detail(request, pk):
    person = _person(request, pk)
    weeks = capacity_for_team(request.team, people=[person])[person.id]
    projects = {
        p.id: p for p in Project.objects.for_team(request.team).filter(allocations__person=person)
    }
    today = timezone.localdate()
    return render(
        request,
        "people/detail.html",
        {
            "person": person,
            "project_columns": [projects[pid] for pid in sorted(projects)],
            "week_rows": [
                {"week": w, "cells": [w.project_hours.get(pid, 0) for pid in sorted(projects)]}
                for w in weeks
            ],
            "person_skills": PersonSkill.objects.for_team(request.team)
            .filter(person=person)
            .select_related("skill"),
            "allocations": Allocation.objects.for_team(request.team)
            .filter(person=person)
            .select_related("project"),
            "leaves": Leave.objects.for_team(request.team).filter(person=person, end__gte=today),
            "peak_percent": max(w.peak_percent for w in weeks),
            "can_edit": _can_edit(request),
        },
    )


@team_role_required(Role.LEAD)
def person_create(request):
    return modal_form(request, PersonForm, title="New person", submit_label="Create")


@team_role_required(Role.LEAD)
def person_edit(request, pk):
    person = _person(request, pk)
    return modal_form(request, PersonForm, instance=person, title=f"Edit {person.name}")


@team_role_required(Role.LEAD)
def skill_add(request, pk):
    person = _person(request, pk)
    return modal_form(
        request, PersonSkillForm, instance=person, title=f"Add skill for {person.name}"
    )


@require_POST
@team_role_required(Role.LEAD)
def skill_remove(request, pk):
    get_object_or_404(PersonSkill.objects.for_team(request.team), pk=pk).delete()
    return refresh_response()


def _initial_from_query(request, *names):
    return {n: request.GET[n] for n in names if request.GET.get(n, "").isdigit()}


@team_role_required(Role.LEAD)
def allocation_create(request):
    return modal_form(
        request,
        AllocationForm,
        title="New allocation",
        submit_label="Create",
        initial=_initial_from_query(request, "person", "project"),
    )


@team_role_required(Role.LEAD)
def allocation_edit(request, pk):
    allocation = get_object_or_404(Allocation.objects.for_team(request.team), pk=pk)
    return modal_form(request, AllocationForm, instance=allocation, title="Edit allocation")


@require_POST
@team_role_required(Role.LEAD)
def allocation_delete(request, pk):
    get_object_or_404(Allocation.objects.for_team(request.team), pk=pk).delete()
    return refresh_response()


@team_role_required(Role.LEAD)
def leave_create(request):
    return modal_form(
        request,
        LeaveForm,
        title="Add leave",
        submit_label="Add",
        initial=_initial_from_query(request, "person"),
    )


@team_role_required(Role.LEAD)
def leave_edit(request, pk):
    leave = get_object_or_404(Leave.objects.for_team(request.team), pk=pk)
    return modal_form(request, LeaveForm, instance=leave, title="Edit leave")


@require_POST
@team_role_required(Role.LEAD)
def leave_delete(request, pk):
    get_object_or_404(Leave.objects.for_team(request.team), pk=pk).delete()
    return refresh_response()


@team_role_required(Role.VIEWER)
def holiday_list(request):
    return render(
        request,
        "people/holidays.html",
        {"holidays": Holiday.objects.for_team(request.team), "can_edit": _can_edit(request)},
    )


@team_role_required(Role.LEAD)
def holiday_create(request):
    return modal_form(request, HolidayForm, title="New holiday", submit_label="Add")


@team_role_required(Role.LEAD)
def holiday_edit(request, pk):
    holiday = get_object_or_404(Holiday.objects.for_team(request.team), pk=pk)
    return modal_form(request, HolidayForm, instance=holiday, title="Edit holiday")


@require_POST
@team_role_required(Role.LEAD)
def holiday_delete(request, pk):
    get_object_or_404(Holiday.objects.for_team(request.team), pk=pk).delete()
    return refresh_response()
