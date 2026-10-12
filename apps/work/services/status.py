"""The only place that writes WorkItem.current_status (design rule 5).

Every change happens inside one transaction together with its WorkItemTransition row, so the
transition history can always be replayed into the current state.
"""

from django.db import transaction
from django.utils import timezone

from ..models import WorkItem, WorkItemTransition

Status = WorkItem.Status


def _record(item, from_status, to_status, when, by):
    return WorkItemTransition.objects.create(
        team=item.team,
        work_item=item,
        from_status=from_status,
        to_status=to_status,
        changed_at=when,
        changed_by=by,
    )


@transaction.atomic
def create_item(*, status=Status.TODO, when=None, changed_by=None, **fields) -> WorkItem:
    """Create a work item in `status`, with its initial transition."""
    when = when or timezone.now()
    item = WorkItem(**fields)
    item.current_status = status
    if status == Status.IN_PROGRESS:
        item.started_at = when
    elif status == Status.DONE:
        item.done_at = when
    item.save()
    _record(item, "", status, when, changed_by)
    return item


@transaction.atomic
def change_status(item, new_status, *, when=None, changed_by=None):
    """Move `item` to `new_status`. Returns the transition, or None if nothing changed."""
    if new_status not in Status.values:
        raise ValueError(f"Unknown status {new_status!r}")
    when = when or timezone.now()
    # Re-read under a row lock so two concurrent changes can't both record the same from_status.
    locked = WorkItem.objects.select_for_update().get(pk=item.pk)
    old = locked.current_status
    if old == new_status:
        return None

    locked.current_status = new_status
    if new_status == Status.IN_PROGRESS and locked.started_at is None:
        locked.started_at = when
    if new_status == Status.DONE:
        locked.done_at = when
        if locked.is_blocked:
            _clear_block(locked)
    elif old == Status.DONE:
        locked.done_at = None  # reopened
    if new_status == Status.CANCELLED and locked.is_blocked:
        _clear_block(locked)
    locked.save()
    transition = _record(locked, old, new_status, when, changed_by)

    # Keep the caller's instance in sync.
    for name in (
        "current_status",
        "started_at",
        "done_at",
        "is_blocked",
        "blocked_reason",
        "blocked_since",
    ):
        setattr(item, name, getattr(locked, name))
    return transition


def _clear_block(item):
    item.is_blocked = False
    item.blocked_reason = ""
    item.blocked_since = None


@transaction.atomic
def set_blocked(item, blocked: bool, reason: str = "", *, when=None):
    """Flag or unflag an item as blocked. Done and cancelled items can't be blocked."""
    item.refresh_from_db(fields=["current_status", "is_blocked", "blocked_since"])
    if blocked and item.is_open:
        if not item.is_blocked:
            item.blocked_since = when or timezone.now()
        item.is_blocked = True
        item.blocked_reason = reason.strip()[:300]
    elif not blocked:
        _clear_block(item)
    item.save(update_fields=["is_blocked", "blocked_reason", "blocked_since"])
    return item
