from django.db.models import Count, Prefetch, Q
from django.utils import timezone

from apps.tenancy import lists
from apps.work.models import WorkItem

from .models import Milestone, Project

Status = WorkItem.Status
OPEN = [Status.TODO, Status.IN_PROGRESS]


def dashboard_data(team) -> dict:
    """Cards and a summary for `team`'s projects that are not archived and not finished."""
    today = timezone.localdate()

    pending_milestones = Prefetch(
        "milestones",
        queryset=Milestone.objects.filter(status=Milestone.Status.PENDING).order_by("due_date"),
        to_attr="pending_milestones",
    )
    projects = (
        Project.objects.for_team(team)
        .filter(archived=False)
        .exclude(lists.closed_status_q())  # statuses that count as finished or cancelled
        .annotate(
            # Scope leaves out cancelled items, the same rule the burn-up chart uses.
            total=Count(
                "work_items",
                filter=Q(work_items__current_status__in=[*OPEN, Status.DONE]),
            ),
            done=Count("work_items", filter=Q(work_items__current_status=Status.DONE)),
            blocked=Count(
                "work_items",
                filter=Q(work_items__is_blocked=True, work_items__current_status__in=OPEN),
            ),
        )
        .prefetch_related(pending_milestones)
    )

    cards = []
    for project in projects:
        next_milestone = project.pending_milestones[0] if project.pending_milestones else None
        cards.append(
            {
                "project": project,
                "total": project.total,
                "done": project.done,
                "percent": round(project.done * 100 / project.total) if project.total else 0,
                "blocked": project.blocked,
                "next_milestone": next_milestone,
                "overdue": bool(next_milestone and next_milestone.due_date < today),
            }
        )

    return {
        "cards": cards,
        "summary": {
            "projects": len(cards),
            "open_items": sum(c["total"] - c["done"] for c in cards),
            "blocked": sum(c["blocked"] for c in cards),
        },
    }