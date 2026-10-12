"""Net capacity per person, per week and per project.

`compute_week` is pure (no database) so it is easy to unit test. `capacity_for_team` loads the
rows with a fixed number of queries and feeds it.

Rules:
- A working day is Monday to Friday that is not a team holiday.
- A person's daily hours are weekly_hours / 5.
- Nominal hours = daily hours on working days. Net hours also drop days on leave.
- Allocation percent is a share of the person's time. If the allocations active on a day add up
  to more than 100%, the person is over-allocated, and hours are scaled down proportionally so
  that planned project hours never exceed net hours.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from ..models import Allocation, Holiday, Leave, Person

WORKDAYS = 5


@dataclass(frozen=True)
class AllocationSpan:
    project_id: int
    percent: int
    start: date
    end: date | None


@dataclass
class WeekCapacity:
    week_start: date
    nominal_hours: float
    net_hours: float
    peak_percent: int
    project_hours: dict[int, float] = field(default_factory=dict)

    @property
    def over_allocated(self) -> bool:
        return self.peak_percent > 100

    @property
    def allocated_hours(self) -> float:
        return round(sum(self.project_hours.values()), 2)

    @property
    def free_hours(self) -> float:
        return round(self.net_hours - self.allocated_hours, 2)


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def compute_week(
    *,
    weekly_hours: float,
    week_start: date,
    holidays: set[date],
    leave_days: set[date],
    allocations: list[AllocationSpan],
) -> WeekCapacity:
    daily = float(weekly_hours) / WORKDAYS
    nominal = net = 0.0
    peak = 0
    project_hours: dict[int, float] = defaultdict(float)

    for offset in range(WORKDAYS):
        day = week_start + timedelta(days=offset)
        if day in holidays:
            continue
        nominal += daily
        active = [a for a in allocations if a.start <= day and (a.end is None or day <= a.end)]
        total = sum(a.percent for a in active)
        peak = max(peak, total)
        if day in leave_days:
            continue
        net += daily
        scale = min(1.0, 100 / total) if total else 1.0
        for a in active:
            project_hours[a.project_id] += daily * a.percent / 100 * scale

    return WeekCapacity(
        week_start=week_start,
        nominal_hours=round(nominal, 2),
        net_hours=round(net, 2),
        peak_percent=peak,
        project_hours={k: round(v, 2) for k, v in project_hours.items()},
    )


def capacity_for_team(
    team, *, first_week: date | None = None, weeks: int = 8, people=None
) -> dict[int, list[WeekCapacity]]:
    """Weekly capacity for each person (id -> list of `weeks` WeekCapacity)."""
    from django.utils import timezone

    first = monday_of(first_week or timezone.localdate())
    last = first + timedelta(days=7 * weeks - 1)

    people = list(people if people is not None else Person.objects.for_team(team))
    ids = [p.id for p in people]

    holidays = set(
        Holiday.objects.for_team(team)
        .filter(date__range=(first, last))
        .values_list("date", flat=True)
    )

    leave_days: dict[int, set[date]] = defaultdict(set)
    for leave in Leave.objects.for_team(team).filter(
        person_id__in=ids, start__lte=last, end__gte=first
    ):
        day = max(leave.start, first)
        while day <= min(leave.end, last):
            leave_days[leave.person_id].add(day)
            day += timedelta(days=1)

    spans: dict[int, list[AllocationSpan]] = defaultdict(list)
    for a in (
        Allocation.objects.for_team(team)
        .filter(person_id__in=ids, start__lte=last)
        .exclude(end__lt=first)
    ):
        spans[a.person_id].append(AllocationSpan(a.project_id, a.percent, a.start, a.end))

    return {
        person.id: [
            compute_week(
                weekly_hours=person.weekly_hours,
                week_start=first + timedelta(days=7 * i),
                holidays=holidays,
                leave_days=leave_days[person.id],
                allocations=spans[person.id],
            )
            for i in range(weeks)
        ]
        for person in people
    }


def project_weekly_hours(capacity: dict[int, list[WeekCapacity]], project_id: int) -> list[float]:
    """Planned hours per week on one project, summed over everyone in `capacity`."""
    if not capacity:
        return []
    weeks = len(next(iter(capacity.values())))
    return [
        round(sum(w[i].project_hours.get(project_id, 0.0) for w in capacity.values()), 2)
        for i in range(weeks)
    ]
