"""Milestone templates offered when a project is created.

Templates are stored per team (Settings, Milestone templates). A template's milestones are copied
onto a project once, when it is created, with placeholder due dates spread between the project's
start and target date; users can edit or delete the copies afterwards. Each copy keeps a link to its
template milestone, which is the common ID used to filter the same milestone across projects.
"""

from datetime import date, timedelta

from django.utils import timezone
from django.utils.text import slugify

from apps.tenancy import lists

from .models import Milestone, MilestoneTemplate, TemplateMilestone

BLANK = "blank"
BLANK_LABEL = "Blank (no milestones)"

STANDARD_KEY = "standard"
STANDARD_NAME = "Standard delivery"
STANDARD_MILESTONES = [
    ("Design - development", "design"),
    ("Design - review", "design"),
    ("Design - completion", "design"),
    ("Build - backend", "build"),
    ("Build - UI", "build"),
    ("QA - test case prep", "uat"),
    ("QA - test case execution", "uat"),
    ("Performance test", "uat"),
    ("Release checklist prep", "release"),
    ("Pre-release migrations", "release"),
    ("Release migration", "release"),
]


def seed_default_template(team) -> None:
    """Give a team that has no template yet the standard one."""
    if MilestoneTemplate.objects.for_team(team).exists():
        return
    template = MilestoneTemplate.objects.create(
        team=team, key=STANDARD_KEY, name=STANDARD_NAME, is_default=True
    )
    TemplateMilestone.objects.bulk_create(
        TemplateMilestone(team=team, template=template, name=name, phase=phase, position=position)
        for position, (name, phase) in enumerate(STANDARD_MILESTONES, start=1)
    )


def active_templates(team):
    return MilestoneTemplate.objects.for_team(team).filter(archived=False).prefetch_related("items")


def choices(team) -> list[tuple[str, str]]:
    """[(key, label)] for the project form: Blank first, then the team's active templates."""
    rows = [(BLANK, BLANK_LABEL)]
    for template in active_templates(team):
        count = sum(1 for item in template.items.all() if not item.archived)
        rows.append((template.key, f"{template.name} ({count} milestones)"))
    return rows


def default_key(team) -> str:
    template = active_templates(team).filter(is_default=True).first()
    return template.key if template else BLANK


def new_key(team, name: str) -> str:
    base = slugify(name)[:50] or "template"
    taken = set(MilestoneTemplate.objects.for_team(team).values_list("key", flat=True))
    key, n = base, 2
    while key in taken:
        key, n = f"{base}-{n}", n + 1
    return key


def due_dates(count: int, start: date | None, target: date | None) -> list[date]:
    """`count` ascending dates. With a target date after the start they are spread evenly and the
    last one is the target; otherwise they are a week apart from the start (or today)."""
    begin = start or timezone.localdate()
    if count == 0:
        return []
    if target and target > begin:
        span = (target - begin).days
        dates = [begin + timedelta(days=round(span * (i + 1) / count)) for i in range(count)]
        dates[-1] = target
        return dates
    return [begin + timedelta(weeks=i + 1) for i in range(count)]


def apply_template(project, key: str) -> list[Milestone]:
    """Copy the template's active milestones onto `project`; unknown or blank keys add none."""
    template = (
        MilestoneTemplate.objects.for_team(project.team).filter(key=key, archived=False).first()
        if key and key != BLANK
        else None
    )
    if template is None:
        return []
    items = list(template.items.filter(archived=False))
    # A phase the team has removed from its list is left blank rather than stored as a stray value.
    offered = set(lists.keys(project.team, lists.Kind.MILESTONE_PHASE))
    created = []
    for item, due in zip(
        items, due_dates(len(items), project.start, project.target_date), strict=True
    ):
        created.append(
            Milestone.objects.create(
                team=project.team,
                project=project,
                template_item=item,
                name=item.name,
                phase=item.phase if item.phase in offered else "",
                due_date=due,
            )
        )
    return created
