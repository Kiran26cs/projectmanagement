"""Numbers for the project overview: status counts, blocked and aging items, burn-up series."""

from django.db.models import Count

from ..models import WorkItem
from .snapshots import burnup_series

Status = WorkItem.Status


def status_breakdown(todo: int, in_progress: int, done: int, blocked: int) -> list[dict]:
    """Segments for the status bar. Blocked items are open, so they are taken out of to do and
    in progress to keep the four segments disjoint. Percentages use largest-remainder rounding so
    they add up to exactly 100."""
    total = todo + in_progress + done + blocked
    segments = [
        {"key": "todo", "label": "To do", "count": todo},
        {"key": "in_progress", "label": "In progress", "count": in_progress},
        {"key": "done", "label": "Done", "count": done},
        {"key": "blocked", "label": "Blocked", "count": blocked},
    ]
    if not total:
        return []
    exact = [s["count"] * 100 / total for s in segments]
    floors = [int(x) for x in exact]
    by_remainder = sorted(range(len(segments)), key=lambda i: exact[i] - floors[i], reverse=True)
    for i in by_remainder[: 100 - sum(floors)]:
        floors[i] += 1
    for segment, percent in zip(segments, floors, strict=True):
        segment["percent"] = percent
    return segments


def project_overview(project, *, aging_limit: int = 5) -> dict:
    items = WorkItem.objects.for_team(project.team).filter(project=project)
    counts = {
        row["current_status"]: row["n"]
        for row in items.values("current_status").annotate(n=Count("id"))
    }
    open_items = items.filter(current_status__in=[Status.TODO, Status.IN_PROGRESS])

    aging = sorted(
        items.filter(current_status=Status.IN_PROGRESS).select_related("assignee"),
        key=lambda i: i.age_days,
        reverse=True,
    )[:aging_limit]
    blocked = list(
        open_items.filter(is_blocked=True).select_related("assignee").order_by("blocked_since")
    )

    series = burnup_series(project)
    blocked_todo = sum(1 for i in blocked if i.current_status == Status.TODO)
    blocked_doing = len(blocked) - blocked_todo
    return {
        "status_bar": status_breakdown(
            todo=counts.get(Status.TODO, 0) - blocked_todo,
            in_progress=counts.get(Status.IN_PROGRESS, 0) - blocked_doing,
            done=counts.get(Status.DONE, 0),
            blocked=len(blocked),
        ),
        "counts": {
            "todo": counts.get(Status.TODO, 0),
            "in_progress": counts.get(Status.IN_PROGRESS, 0),
            "done": counts.get(Status.DONE, 0),
            "cancelled": counts.get(Status.CANCELLED, 0),
        },
        "total": sum(v for k, v in counts.items() if k != Status.CANCELLED),
        "aging": aging,
        "blocked": blocked,
        "burnup": {
            "dates": [p.date.isoformat() for p in series],
            "scope": [p.total_scope for p in series],
            "done": [p.done for p in series],
            "scope_points": [float(p.total_points) for p in series],
            "done_points": [float(p.done_points) for p in series],
        },
        "has_burnup": len(series) > 0,
        "has_points": any(p.total_points for p in series),
    }
