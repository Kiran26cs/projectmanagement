"""Numbers for the project overview: status counts, blocked and aging items, burn-up series."""

from django.db.models import Count

from ..models import WorkItem
from .snapshots import burnup_series

Status = WorkItem.Status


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
    return {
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
