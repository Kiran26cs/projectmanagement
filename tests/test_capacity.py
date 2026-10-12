from datetime import date

import pytest

from apps.people.models import Allocation, Holiday, Leave, Person
from apps.people.services.capacity import (
    AllocationSpan,
    capacity_for_team,
    compute_week,
    monday_of,
    project_weekly_hours,
)
from apps.projects.models import Project

MON = date(2026, 1, 5)  # a Monday


def week(*, hours=40, holidays=(), leave=(), allocations=()):
    return compute_week(
        weekly_hours=hours,
        week_start=MON,
        holidays=set(holidays),
        leave_days=set(leave),
        allocations=list(allocations),
    )


def span(project_id, percent, start=date(2026, 1, 1), end=None):
    return AllocationSpan(project_id, percent, start, end)


def test_monday_of():
    assert monday_of(date(2026, 1, 9)) == MON
    assert monday_of(MON) == MON


def test_plain_week_has_full_capacity():
    w = week()
    assert (w.nominal_hours, w.net_hours, w.peak_percent) == (40, 40, 0)
    assert w.free_hours == 40
    assert not w.over_allocated


def test_part_time_hours_scale():
    assert week(hours=20).net_hours == 20


def test_holiday_reduces_nominal_and_net():
    w = week(holidays=[date(2026, 1, 6)])
    assert (w.nominal_hours, w.net_hours) == (32, 32)


def test_leave_reduces_net_but_not_nominal():
    w = week(leave=[date(2026, 1, 7), date(2026, 1, 8)])
    assert (w.nominal_hours, w.net_hours) == (40, 24)


def test_weekend_leave_does_not_matter():
    assert week(leave=[date(2026, 1, 10), date(2026, 1, 11)]).net_hours == 40


def test_project_hours_follow_allocation_percent():
    w = week(allocations=[span(1, 50), span(2, 30)])
    assert w.project_hours == {1: 20, 2: 12}
    assert w.peak_percent == 80
    assert w.free_hours == 8


def test_leave_reduces_project_hours():
    w = week(leave=[date(2026, 1, 5)], allocations=[span(1, 100)])
    assert w.project_hours == {1: 32}
    assert w.free_hours == 0


def test_over_allocation_is_flagged_and_hours_are_scaled_down():
    w = week(allocations=[span(1, 80), span(2, 40)])
    assert w.over_allocated
    assert w.peak_percent == 120
    assert w.allocated_hours == pytest.approx(40)
    assert w.project_hours[1] == pytest.approx(26.67)
    assert w.free_hours == pytest.approx(0)


def test_over_allocation_only_on_overlapping_days():
    w = week(
        allocations=[
            span(1, 80),
            span(2, 40, start=date(2026, 1, 8)),  # Thursday onwards
        ]
    )
    assert w.peak_percent == 120


def test_allocation_ending_midweek_only_counts_active_days():
    w = week(allocations=[span(1, 100, end=date(2026, 1, 6))])
    assert w.project_hours == {1: 16}


def test_over_allocation_counts_even_on_leave_days():
    w = week(
        leave=[date(2026, 1, 5)],
        allocations=[span(1, 70, end=date(2026, 1, 5)), span(2, 70, end=date(2026, 1, 5))],
    )
    assert w.over_allocated


@pytest.mark.django_db
def test_capacity_for_team_reads_holidays_leave_and_allocations(team_a, team_b):
    person = Person.objects.create(team=team_a, name="Ann", weekly_hours=40)
    project = Project.objects.create(team=team_a, name="Pay", key="PAY")
    Allocation.objects.create(
        team=team_a, person=person, project=project, percent=50, start=date(2026, 1, 1)
    )
    Holiday.objects.create(team=team_a, date=date(2026, 1, 6), name="Holiday")
    Leave.objects.create(team=team_a, person=person, start=date(2026, 1, 12), end=date(2026, 1, 16))
    # Another team's holiday must not affect this team.
    Holiday.objects.create(team=team_b, date=date(2026, 1, 7), name="Other")

    caps = capacity_for_team(team_a, first_week=MON, weeks=3)[person.id]
    assert [w.nominal_hours for w in caps] == [32, 40, 40]
    assert [w.net_hours for w in caps] == [32, 0, 40]
    assert caps[0].project_hours == {project.id: 16}
    assert project_weekly_hours({person.id: caps}, project.id) == [16, 0, 20]


@pytest.mark.django_db
def test_capacity_query_count_is_constant(team_a, django_assert_max_num_queries):
    for i in range(5):
        Person.objects.create(team=team_a, name=f"P{i}")
    with django_assert_max_num_queries(5):
        capacity_for_team(team_a, first_week=MON, weeks=8)
