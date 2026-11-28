"""Team-editable lists: work item types, milestone phases and project statuses.

Every team starts with the defaults below (seeded when the team is created). Records store an
option's `key`; labels, order and which values are offered can be changed in Settings.
Work item statuses are deliberately not here: burn-up, cycle time and the status service depend
on the fixed to do / in progress / done / cancelled set.
"""

from django.db.models import Exists, OuterRef, Q
from django.utils.text import slugify

from .models import ListOption, Team

Kind = ListOption.Kind
Behavior = ListOption.Behavior

# kind -> [(key, label, behavior)]
DEFAULTS = {
    Kind.WORK_ITEM_TYPE: [
        ("story", "Story", ""),
        ("task", "Task", ""),
        ("bug", "Bug", ""),
        ("epic", "Epic", ""),
    ],
    Kind.MILESTONE_PHASE: [
        ("design", "Design", ""),
        ("build", "Build", ""),
        ("uat", "UAT", ""),
        ("release", "Release", ""),
        ("closure", "Closure", ""),
    ],
    Kind.PROJECT_STATUS: [
        ("planned", "Planned", Behavior.NOT_STARTED),
        ("active", "Active", Behavior.IN_PROGRESS),
        ("on_hold", "On hold", Behavior.ON_HOLD),
        ("done", "Done", Behavior.FINISHED),
        ("cancelled", "Cancelled", Behavior.CANCELLED),
    ],
}

CLOSED = (Behavior.FINISHED, Behavior.CANCELLED)


def seed_team(team: Team) -> None:
    """Create the default values for any list the team doesn't have yet."""
    for kind, rows in DEFAULTS.items():
        if ListOption.objects.filter(team=team, kind=kind).exists():
            continue
        ListOption.objects.bulk_create(
            ListOption(
                team=team, kind=kind, key=key, label=label, behavior=behavior, position=position
            )
            for position, (key, label, behavior) in enumerate(rows, start=1)
        )


def options(team, kind, *, include_archived=False):
    queryset = ListOption.objects.for_team(team).filter(kind=kind)
    if not include_archived:
        queryset = queryset.filter(archived=False)
    return list(queryset)


def choices(team, kind, *, keep=None):
    """[(key, label)] of active values, plus `keep` (a value already in use) if it's archived."""
    rows = options(team, kind, include_archived=True)
    return [
        (o.key, f"{o.label} (archived)" if o.archived else o.label)
        for o in rows
        if not o.archived or o.key == keep
    ]


def keys(team, kind) -> list[str]:
    return [o.key for o in options(team, kind)]


def labels(team, kind) -> dict[str, str]:
    """key -> label for every value, archived included, so old records still read well."""
    return {o.key: o.label for o in options(team, kind, include_archived=True)}


def keys_with_behavior(team, *behaviors) -> list[str]:
    return list(
        ListOption.objects.for_team(team)
        .filter(kind=Kind.PROJECT_STATUS, behavior__in=behaviors)
        .values_list("key", flat=True)
    )


def new_key(team, kind, label: str) -> str:
    """A unique, url-safe key derived from the label."""
    base = slugify(label).replace("-", "_")[:30] or "value"
    taken = set(ListOption.objects.for_team(team).filter(kind=kind).values_list("key", flat=True))
    key, n = base, 2
    while key in taken:
        key, n = f"{base}_{n}", n + 1
    return key


def label_taken(team, kind, label: str, *, exclude_pk=None) -> bool:
    clash = ListOption.objects.for_team(team).filter(kind=kind, label__iexact=label.strip())
    return clash.exclude(pk=exclude_pk).exists() if exclude_pk else clash.exists()


def default_key(team, kind, preferred: str) -> str:
    """`preferred` if it is still offered, else the first active value (or '')."""
    active = keys(team, kind)
    return preferred if preferred in active else (active[0] if active else "")


def closed_status_q() -> Q:
    """Q (on Project) matching projects whose status counts as finished or cancelled."""
    return Q(
        Exists(
            ListOption.objects.filter(
                team=OuterRef("team"),
                kind=Kind.PROJECT_STATUS,
                key=OuterRef("status"),
                behavior__in=CLOSED,
            )
        )
    )
