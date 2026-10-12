"""Daily snapshots and the burn-up series.

Real snapshots are taken nightly by `take_snapshot`. Before the tool has been running (for
example right after a CSV import) `backfill_snapshots` reconstructs history from the items'
created and done dates and marks those rows `reconstructed`; real snapshots are never overwritten.

Reconstruction is an approximation: it ignores items that were later cancelled or removed, and
it knows nothing about past blocked counts (stored as 0).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from ..models import DailySnapshot, WorkItem

Status = WorkItem.Status


@dataclass(frozen=True)
class Point:
    date: date
    total_scope: int
    done: int
    open: int
    blocked: int = 0
    total_points: Decimal = Decimal(0)
    done_points: Decimal = Decimal(0)


def current_counts(project, day: date) -> Point:
    """The project's live numbers, cancelled items excluded from scope."""
    scope = (
        WorkItem.objects.for_team(project.team)
        .filter(project=project)
        .exclude(current_status=Status.CANCELLED)
    )
    agg = scope.aggregate(
        total=Count("id"),
        done=Count("id", filter=Q(current_status=Status.DONE)),
        blocked=Count("id", filter=Q(is_blocked=True)),
        points=Sum("estimate"),
        done_points=Sum("estimate", filter=Q(current_status=Status.DONE)),
    )
    return Point(
        date=day,
        total_scope=agg["total"],
        done=agg["done"],
        open=agg["total"] - agg["done"],
        blocked=agg["blocked"],
        total_points=agg["points"] or Decimal(0),
        done_points=agg["done_points"] or Decimal(0),
    )


def take_snapshot(project, day: date | None = None) -> DailySnapshot:
    point = current_counts(project, day or timezone.localdate())
    snapshot, _ = DailySnapshot.objects.update_or_create(
        team=project.team,
        project=project,
        date=point.date,
        defaults={
            "total_scope": point.total_scope,
            "done": point.done,
            "open": point.open,
            "blocked": point.blocked,
            "total_points": point.total_points,
            "done_points": point.done_points,
            "reconstructed": False,
        },
    )
    return snapshot


def reconstruct_series(
    items: list[tuple[date, date | None, Decimal | None]], start: date, end: date
) -> list[Point]:
    """Pure: per-day scope/done from (created, done, points) tuples, for start..end inclusive."""
    created = defaultdict(lambda: [0, Decimal(0)])
    finished = defaultdict(lambda: [0, Decimal(0)])
    for created_day, done_day, points in items:
        points = points or Decimal(0)
        created_day = max(created_day, start)
        created[created_day][0] += 1
        created[created_day][1] += points
        if done_day is not None:
            done_day = max(done_day, created_day)
            finished[done_day][0] += 1
            finished[done_day][1] += points

    series = []
    scope = done = 0
    scope_pts = done_pts = Decimal(0)
    day = start
    while day <= end:
        if day in created:
            scope += created[day][0]
            scope_pts += created[day][1]
        if day in finished:
            done += finished[day][0]
            done_pts += finished[day][1]
        series.append(Point(day, scope, done, scope - done, 0, scope_pts, done_pts))
        day += timedelta(days=1)
    return series


@transaction.atomic
def backfill_snapshots(project) -> int:
    """Rebuild reconstructed history up to yesterday. Returns the number of rows written."""
    today = timezone.localdate()
    items = []
    for created_src, created_at, done_at, status, points in (
        WorkItem.objects.for_team(project.team)
        .filter(project=project)
        .exclude(current_status=Status.CANCELLED)
        .values_list("created_src", "created_at", "done_at", "current_status", "estimate")
    ):
        created_day = timezone.localtime(created_src or created_at).date()
        done_day = (
            timezone.localtime(done_at).date()
            if status == Status.DONE and done_at is not None
            else None
        )
        items.append((created_day, done_day, points))
    if not items:
        return 0

    start = min(i[0] for i in items)
    end = today - timedelta(days=1)
    if start > end:
        return 0

    real_days = set(
        DailySnapshot.objects.for_team(project.team)
        .filter(project=project, reconstructed=False)
        .values_list("date", flat=True)
    )
    DailySnapshot.objects.for_team(project.team).filter(
        project=project, reconstructed=True
    ).delete()
    rows = [
        DailySnapshot(
            team=project.team,
            project=project,
            date=p.date,
            total_scope=p.total_scope,
            done=p.done,
            open=p.open,
            blocked=p.blocked,
            total_points=p.total_points,
            done_points=p.done_points,
            reconstructed=True,
        )
        for p in reconstruct_series(items, start, end)
        if p.date not in real_days
    ]
    DailySnapshot.objects.bulk_create(rows)
    return len(rows)


def burnup_series(project) -> list[Point]:
    """Stored snapshots plus today's live point."""
    points = [
        Point(s.date, s.total_scope, s.done, s.open, s.blocked, s.total_points, s.done_points)
        for s in DailySnapshot.objects.for_team(project.team).filter(project=project)
    ]
    today = timezone.localdate()
    live = current_counts(project, today)
    points = [p for p in points if p.date != today]
    if live.total_scope or points:
        points.append(live)
    return points


def snapshot_all_projects() -> int:
    """Nightly job: snapshot every active, non-archived project."""
    from apps.projects.models import Project

    count = 0
    projects = (
        Project.objects.filter(archived=False)
        .exclude(status__in=[Project.Status.DONE, Project.Status.CANCELLED])
        .select_related("team")
    )
    for project in projects:
        take_snapshot(project)
        count += 1
    return count
