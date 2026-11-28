"""Delivery statistics for one person over a period, derived from their assigned work items.

These are inputs to a review conversation, not a score: estimates are subjective, and an item
that went straight from to do to done has no start date, so it is left out of cycle time.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone

from apps.work.models import WorkItem

Status = WorkItem.Status


@dataclass
class ProjectStat:
    key: str
    name: str
    done: int
    points: Decimal


@dataclass
class PersonStats:
    start: date
    end: date
    done: int = 0
    done_points: Decimal = Decimal(0)
    done_without_estimate: int = 0
    avg_cycle_days: float | None = None
    cycle_measured: int = 0
    open_todo: int = 0
    open_in_progress: int = 0
    blocked_now: int = 0
    by_project: list[ProjectStat] = field(default_factory=list)

    @property
    def points_per_item(self) -> Decimal | None:
        estimated = self.done - self.done_without_estimate
        return round(self.done_points / estimated, 1) if estimated else None


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(start, time.min), tz),
        timezone.make_aware(datetime.combine(end, time.max), tz),
    )


def person_stats(team, person, start: date, end: date) -> PersonStats:
    first, last = _bounds(start, end)
    mine = WorkItem.objects.for_team(team).filter(assignee=person)
    done = mine.filter(current_status=Status.DONE, done_at__range=(first, last))

    stats = PersonStats(start=start, end=end)
    agg = done.aggregate(n=Count("id"), points=Sum("estimate"))
    stats.done = agg["n"]
    stats.done_points = agg["points"] or Decimal(0)
    stats.done_without_estimate = done.filter(estimate__isnull=True).count()

    cycles = [
        (done_at - started_at).total_seconds() / 86400
        for started_at, done_at in done.filter(started_at__isnull=False).values_list(
            "started_at", "done_at"
        )
    ]
    stats.cycle_measured = len(cycles)
    if cycles:
        stats.avg_cycle_days = round(sum(cycles) / len(cycles), 1)

    stats.open_todo = mine.filter(current_status=Status.TODO).count()
    stats.open_in_progress = mine.filter(current_status=Status.IN_PROGRESS).count()
    stats.blocked_now = mine.filter(
        current_status__in=[Status.TODO, Status.IN_PROGRESS], is_blocked=True
    ).count()

    stats.by_project = [
        ProjectStat(
            key=row["project__key"],
            name=row["project__name"],
            done=row["n"],
            points=row["points"] or Decimal(0),
        )
        for row in done.values("project__key", "project__name")
        .annotate(n=Count("id"), points=Sum("estimate"))
        .order_by("project__key")
    ]
    return stats


def current_quarter_start(today: date) -> date:
    return date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
