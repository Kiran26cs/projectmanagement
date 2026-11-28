import csv
from datetime import date

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.projects.models import Project
from apps.tenancy.crud import modal_form, refresh_response
from apps.tenancy.models import Role
from apps.tenancy.permissions import team_role_required

from .forms import (
    AllocationForm,
    HolidayForm,
    LeaveForm,
    PersonForm,
    PersonSkillForm,
    ReviewNoteForm,
)
from .models import Allocation, Holiday, Leave, Person, PersonSkill, ReviewNote
from .services.capacity import capacity_for_team
from .services.performance import current_quarter_start, person_stats


def _person(request, pk):
    return get_object_or_404(Person.objects.for_team(request.team), pk=pk)


def _can_edit(request):
    return request.membership.has_role(Role.LEAD)


def _period(request) -> tuple[date, date]:
    """Review period from ?start=&end=, defaulting to the quarter so far."""
    today = timezone.localdate()
    parsed = []
    for name, default in (("start", current_quarter_start(today)), ("end", today)):
        try:
            parsed.append(date.fromisoformat(request.GET.get(name, "")))
        except ValueError:
            parsed.append(default)
    start, end = parsed
    return (start, end) if start <= end else (end, start)


def _period_notes(request, person, start, end):
    return (
        ReviewNote.objects.for_team(request.team)
        .filter(person=person, date__range=(start, end))
        .select_related("author")
    )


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
    can_review = _can_edit(request)
    review = {}
    if can_review:
        start, end = _period(request)
        notes = list(
            ReviewNote.objects.for_team(request.team).filter(person=person).select_related("author")
        )
        for note in notes:
            note.can_change = _can_change_note(request, note)
        review = {
            "stats": person_stats(request.team, person, start, end),
            "period_start": start,
            "period_end": end,
            "review_notes": notes,
        }
    return render(
        request,
        "people/detail.html",
        {
            **review,
            "can_review": can_review,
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


# ---------- performance review (Lead and above only) ----------


def _can_change_note(request, note):
    return note.author_id == request.user.pk or request.membership.has_role(Role.OWNER)


@team_role_required(Role.LEAD)
def review_note_create(request, pk):
    person = _person(request, pk)
    return modal_form(
        request,
        ReviewNoteForm,
        instance=ReviewNote(person=person, author=request.user),
        title=f"Review note for {person.name}",
        submit_label="Add note",
    )


@team_role_required(Role.LEAD)
def review_note_edit(request, pk):
    note = get_object_or_404(ReviewNote.objects.for_team(request.team), pk=pk)
    if not _can_change_note(request, note):
        raise PermissionDenied
    return modal_form(request, ReviewNoteForm, instance=note, title="Edit review note")


@require_POST
@team_role_required(Role.LEAD)
def review_note_delete(request, pk):
    note = get_object_or_404(ReviewNote.objects.for_team(request.team), pk=pk)
    if not _can_change_note(request, note):
        raise PermissionDenied
    note.delete()
    return refresh_response()


@team_role_required(Role.LEAD)
def person_review(request, pk):
    """Printable summary: delivery stats and notes for the chosen period."""
    person = _person(request, pk)
    start, end = _period(request)
    return render(
        request,
        "people/review.html",
        {
            "person": person,
            "stats": person_stats(request.team, person, start, end),
            "period_start": start,
            "period_end": end,
            "notes": _period_notes(request, person, start, end),
        },
    )


def _safe_cell(value) -> str:
    """Stop spreadsheet apps from running a cell that starts like a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@team_role_required(Role.LEAD)
def person_review_csv(request, pk):
    person = _person(request, pk)
    start, end = _period(request)
    stats = person_stats(request.team, person, start, end)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="review-{person.pk}-{start:%Y%m%d}-{end:%Y%m%d}.csv"'
    )
    response.write("﻿")  # BOM so Excel reads UTF-8
    out = csv.writer(response)
    out.writerow(["Review summary", _safe_cell(person.name), f"{start} to {end}"])
    out.writerow([])
    out.writerow(["Metric", "Value"])
    cycle = "" if stats.avg_cycle_days is None else stats.avg_cycle_days
    out.writerows(
        [
            ["Items done", stats.done],
            ["Points done", stats.done_points],
            ["Done items without an estimate", stats.done_without_estimate],
            ["Average cycle time (days)", cycle],
            ["Items measured for cycle time", stats.cycle_measured],
            ["Open: to do (now)", stats.open_todo],
            ["Open: in progress (now)", stats.open_in_progress],
            ["Blocked (now)", stats.blocked_now],
        ]
    )
    out.writerow([])
    out.writerow(["Project", "Items done", "Points done"])
    for row in stats.by_project:
        out.writerow([row.key, row.done, row.points])
    out.writerow([])
    out.writerow(["Date", "Category", "Rating", "Author", "Note"])
    for note in _period_notes(request, person, start, end).order_by("date", "id"):
        out.writerow(
            [
                note.date,
                note.get_category_display(),
                note.rating or "",
                _safe_cell(note.author.email if note.author else ""),
                _safe_cell(note.text),
            ]
        )
    return response
