"""CSV import of work items: parse, validate (plan), then apply.

`plan_import` is read-only and is used both for the preview screen and again at apply time, so
what you previewed is what gets written. Re-importing the same file is idempotent: rows are
matched on (project, source=csv, external_id), and rows that haven't changed are reported as
"unchanged".
"""

import csv
import io
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

from dateutil import parser as dateparser
from django.db import transaction
from django.utils import timezone

from apps.people.models import Person
from apps.tenancy import lists

from ..models import ImportJob, Sprint, WorkItem
from . import status as status_service
from .snapshots import backfill_snapshots

Status = WorkItem.Status

MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
MAX_STORED_ERRORS = 1000

# target field -> (label, required)
FIELDS = {
    "external_id": ("Issue key / ID", True),
    "title": ("Title", True),
    "type": ("Type", False),
    "status": ("Status", False),
    "assignee": ("Assignee", False),
    "estimate": ("Estimate / points", False),
    "created": ("Created date", False),
    "started": ("Started date", False),
    "done": ("Done / resolved date", False),
    "blocked": ("Blocked / flagged", False),
    "parent": ("Parent key / ID", False),
    "sprint": ("Sprint", False),
}

GUESSES = {
    "external_id": ["issue key", "key", "issue id", "id", "work item id", "external id"],
    "title": ["summary", "title", "name"],
    "type": ["issue type", "work item type", "type"],
    "status": ["status", "state"],
    "assignee": ["assignee", "assigned to"],
    "estimate": [
        "story points",
        "custom field (story points)",
        "story point estimate",
        "estimate",
        "effort",
        "size",
    ],
    "created": ["created", "created date"],
    "started": ["started", "start date", "activated date", "date started"],
    "done": ["resolved", "resolution date", "resolved date", "closed date", "done date"],
    "blocked": ["flagged", "blocked", "impediment"],
    "parent": ["parent", "parent id", "parent key"],
    "sprint": ["sprint"],
}

DONE_WORDS = {
    "done",
    "closed",
    "resolved",
    "complete",
    "completed",
    "finished",
    "released",
    "deployed",
}
CANCELLED_WORDS = {
    "cancelled",
    "canceled",
    "won't do",
    "wont do",
    "won't fix",
    "rejected",
    "obsolete",
    "declined",
    "abandoned",
    "duplicate",
}
PROGRESS_WORDS = {
    "in progress",
    "in-progress",
    "doing",
    "in development",
    "in review",
    "code review",
    "review",
    "testing",
    "in test",
    "in testing",
    "qa",
    "in qa",
    "active",
    "started",
    "implementing",
    "ready for test",
    "ready for review",
}
TODO_WORDS = {
    "to do",
    "todo",
    "open",
    "backlog",
    "new",
    "ready",
    "selected for development",
    "planned",
    "proposed",
    "approved",
    "reopened",
}
FALSEY = {"no", "false", "n", "0", "off"}


class CsvError(Exception):
    """The file as a whole can't be imported."""


# ---------- reading ----------


def decode_upload(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise CsvError(f"File is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvError("Could not read the file as text (tried UTF-8 and Windows-1252).")


def read_csv(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Returns (headers, [(row_number, cells)]). Row 1 is the header; blank rows are skipped."""
    text = text.lstrip("﻿")
    if not text.strip():
        raise CsvError("The file is empty.")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    try:
        all_rows = list(csv.reader(io.StringIO(text), dialect))
    except csv.Error as exc:
        raise CsvError(f"Not a valid CSV file: {exc}") from exc
    headers = [h.strip() for h in all_rows[0]]
    if not any(headers):
        raise CsvError("The first row must contain column headers.")
    rows = [
        (number, cells)
        for number, cells in enumerate(all_rows[1:], start=2)
        if any(c.strip() for c in cells)
    ]
    if not rows:
        raise CsvError("The file has headers but no data rows.")
    if len(rows) > MAX_ROWS:
        raise CsvError(f"The file has {len(rows)} rows; the limit is {MAX_ROWS}. Split it up.")
    return headers, rows


def guess_mapping(headers: list[str]) -> dict[str, int]:
    """Field -> column index, using the first header that matches a known name."""
    lowered = [h.lower() for h in headers]
    mapping = {}
    for field_name, names in GUESSES.items():
        for name in names:
            if name in lowered:
                mapping[field_name] = lowered.index(name)
                break
    return mapping


# ---------- parsing single values ----------


def guess_status(text: str) -> tuple[str, bool]:
    """(normalized status, recognised?). Blank counts as recognised "to do"."""
    key = " ".join(text.lower().split())
    if not key:
        return Status.TODO, True
    for words, status in (
        (DONE_WORDS, Status.DONE),
        (CANCELLED_WORDS, Status.CANCELLED),
        (PROGRESS_WORDS, Status.IN_PROGRESS),
        (TODO_WORDS, Status.TODO),
    ):
        if key in words:
            return status, True
    return Status.TODO, False


def normalize_type(text: str, types: list[tuple[str, str]]) -> str:
    """Map a source type to one of the team's active types: an exact key or label match first,
    then keyword guesses (bug, epic, story), then Task, then the first type in the list."""
    key = text.strip().lower()
    for type_key, label in types:
        if key and key in (type_key.lower(), label.lower()):
            return type_key
    available = {type_key for type_key, _label in types}
    for word, default in (("bug", "bug"), ("defect", "bug"), ("epic", "epic"), ("story", "story")):
        if word in key and default in available:
            return default
    if WorkItem.Type.TASK in available:
        return WorkItem.Type.TASK
    return types[0][0] if types else WorkItem.Type.TASK


def parse_datetime(text: str, dayfirst: bool) -> datetime:
    value = dateparser.parse(text, dayfirst=dayfirst)
    return timezone.make_aware(value) if timezone.is_naive(value) else value


def parse_estimate(text: str) -> Decimal:
    cleaned = text.strip()
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    value = Decimal(cleaned)
    if not value.is_finite() or value < 0 or value >= 100000:
        raise InvalidOperation
    return value.quantize(Decimal("0.01"))


def parse_bool(text: str) -> bool:
    key = text.strip().lower()
    return bool(key) and key not in FALSEY


# ---------- planning ----------


@dataclass
class ParsedRow:
    external_id: str
    title: str
    type: str
    status: str
    source_status: str
    assignee_name: str
    estimate: Decimal | None
    created: datetime | None
    started: datetime | None
    done: datetime | None
    blocked: bool
    parent_id: str
    sprint_name: str


@dataclass
class RowResult:
    row_number: int
    errors: list[str]
    action: str  # create | update | unchanged | error
    parsed: ParsedRow | None = None


@dataclass
class Plan:
    results: list[RowResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    status_values: dict[str, dict] = field(default_factory=dict)

    def count(self, action: str) -> int:
        return sum(1 for r in self.results if r.action == action)

    @property
    def errors(self) -> list[RowResult]:
        return [r for r in self.results if r.action == "error"]


def _cell(cells: list[str], mapping: dict, name: str) -> str:
    index = mapping.get(name)
    if index is None or index >= len(cells):
        return ""
    return cells[index].strip()


def _parse_row(cells, mapping, options, seen_ids, types) -> tuple[ParsedRow | None, list[str]]:
    errors = []
    dayfirst = bool(options.get("dayfirst"))
    overrides = options.get("status_overrides", {})

    external_id = _cell(cells, mapping, "external_id")
    title = _cell(cells, mapping, "title")
    if not external_id:
        errors.append("Missing issue key / ID.")
    elif len(external_id) > 100:
        errors.append("Issue key / ID is longer than 100 characters.")
    elif external_id in seen_ids:
        errors.append(
            f"Duplicate issue key / ID {external_id!r} (first seen on row {seen_ids[external_id]})."
        )
    if not title:
        errors.append("Missing title.")
    elif len(title) > 300:
        errors.append("Title is longer than 300 characters.")

    source_status = _cell(cells, mapping, "status")
    status, _known = guess_status(source_status)
    override = overrides.get(source_status.lower())
    if override in Status.values:
        status = override

    estimate = None
    raw = _cell(cells, mapping, "estimate")
    if raw:
        try:
            estimate = parse_estimate(raw)
        except (InvalidOperation, ValueError):
            errors.append(f"Estimate {raw!r} is not a number between 0 and 99999.")

    dates = {}
    for name in ("created", "started", "done"):
        raw = _cell(cells, mapping, name)
        dates[name] = None
        if raw:
            try:
                dates[name] = parse_datetime(raw, dayfirst)
            except (ValueError, OverflowError):
                errors.append(f"{FIELDS[name][0]} {raw!r} is not a recognisable date.")

    if errors:
        return None, errors
    return (
        ParsedRow(
            external_id=external_id,
            title=title,
            type=normalize_type(_cell(cells, mapping, "type"), types),
            status=status,
            source_status=source_status[:100],
            assignee_name=_cell(cells, mapping, "assignee"),
            estimate=estimate,
            created=dates["created"],
            started=dates["started"],
            done=dates["done"],
            blocked=parse_bool(_cell(cells, mapping, "blocked")),
            parent_id=_cell(cells, mapping, "parent"),
            sprint_name=_cell(cells, mapping, "sprint")[:100],
        ),
        [],
    )


def _people_lookup(team) -> dict[str, Person]:
    lookup = {}
    for person in Person.objects.for_team(team):
        lookup.setdefault(person.name.lower(), person)
        if person.email:
            lookup.setdefault(person.email.lower(), person)
    return lookup


def _differs(item: WorkItem, row: ParsedRow, assignee, sprint) -> bool:
    return any(
        (
            item.title != row.title,
            item.type != row.type,
            item.estimate != row.estimate,
            item.assignee_id != (assignee.id if assignee else None),
            row.created is not None and item.created_src != row.created,
            item.source_status != row.source_status,
            item.sprint_id != (sprint.id if sprint else None),
            item.current_status != row.status,
            item.is_blocked != (row.blocked and row.status in (Status.TODO, Status.IN_PROGRESS)),
            row.status == Status.DONE and row.done is not None and item.done_at != row.done,
        )
    )


def validate_mapping(mapping: dict) -> list[str]:
    return [
        f"Choose a column for “{label}”."
        for name, (label, required) in FIELDS.items()
        if required and mapping.get(name) is None
    ]


def plan_import(job: ImportJob) -> Plan:
    """Dry run: parse and validate every row and decide create / update / unchanged."""
    team, project = job.team, job.project
    headers, rows = read_csv(job.raw_data)
    mapping = {k: int(v) for k, v in job.mapping.items() if v not in (None, "")}
    options = job.options

    existing = {
        item.external_id: item
        for item in WorkItem.objects.for_team(team).filter(
            project=project, source=WorkItem.Source.CSV
        )
    }
    people = _people_lookup(team)
    sprints = {s.name.lower(): s for s in Sprint.objects.for_team(team).filter(project=project)}
    types = lists.choices(team, lists.Kind.WORK_ITEM_TYPE)

    plan = Plan()
    seen_ids: dict[str, int] = {}
    unmatched_people: dict[str, int] = {}
    parent_refs: list[tuple[int, str]] = []

    for number, cells in rows:
        parsed, errors = _parse_row(cells, mapping, options, seen_ids, types)
        if errors:
            plan.results.append(RowResult(number, errors, "error"))
            continue
        seen_ids[parsed.external_id] = number

        status_key = parsed.source_status
        entry = plan.status_values.setdefault(
            status_key,
            {
                "source": status_key,
                "status": parsed.status,
                "known": guess_status(status_key)[1],
                "count": 0,
            },
        )
        entry["count"] += 1

        assignee = people.get(parsed.assignee_name.lower()) if parsed.assignee_name else None
        if parsed.assignee_name and assignee is None:
            unmatched_people[parsed.assignee_name] = (
                unmatched_people.get(parsed.assignee_name, 0) + 1
            )
        sprint = sprints.get(parsed.sprint_name.lower()) if parsed.sprint_name else None
        if parsed.parent_id:
            parent_refs.append((number, parsed.parent_id))

        item = existing.get(parsed.external_id)
        if item is None:
            action = "create"
        elif _differs(item, parsed, assignee, sprint):
            action = "update"
        else:
            action = "unchanged"
        plan.results.append(RowResult(number, [], action, parsed))

    for name, count in sorted(unmatched_people.items()):
        plan.warnings.append(
            f"Assignee “{name}” ({count} row{'s' if count != 1 else ''}) isn't on the People list; "
            "those items will be unassigned."
        )
    missing_parents = {
        pid for _n, pid in parent_refs if pid not in seen_ids and pid not in existing
    }
    for pid in sorted(missing_parents):
        plan.warnings.append(
            f"Parent {pid!r} isn't in this file or the project; the link is skipped."
        )
    unknown = [v["source"] for v in plan.status_values.values() if not v["known"]]
    if unknown:
        plan.warnings.append(
            "Unrecognised statuses treated as To do unless you change them below: "
            + ", ".join(f"“{s}”" for s in unknown)
            + "."
        )
    return plan


# ---------- applying ----------


def _apply_row(job, row: ParsedRow, existing, people, sprints, user, now) -> str:
    """Create or update one item. Returns 'create' | 'update' | 'unchanged'."""
    team, project = job.team, job.project
    assignee = people.get(row.assignee_name.lower()) if row.assignee_name else None
    sprint = None
    if row.sprint_name:
        sprint = sprints.get(row.sprint_name.lower())
        if sprint is None:
            sprint = Sprint.objects.create(team=team, project=project, name=row.sprint_name)
            sprints[row.sprint_name.lower()] = sprint

    item = existing.get(row.external_id)
    if item is None:
        item = status_service.create_item(
            team=team,
            project=project,
            source=WorkItem.Source.CSV,
            external_id=row.external_id,
            type=row.type,
            title=row.title,
            assignee=assignee,
            estimate=row.estimate,
            source_status=row.source_status,
            created_src=row.created,
            sprint=sprint,
            when=row.created or now,
            changed_by=user,
        )
        existing[row.external_id] = item
        action = "create"
    else:
        if not _differs(item, row, assignee, sprint):
            return "unchanged"
        item.title, item.type, item.estimate = row.title, row.type, row.estimate
        item.assignee, item.sprint, item.source_status = assignee, sprint, row.source_status
        if row.created is not None:
            item.created_src = row.created
        item.save()
        action = "update"

    if item.current_status != row.status:
        when = now
        if row.status == Status.DONE and row.done:
            when = row.done
        elif row.status == Status.IN_PROGRESS and row.started:
            when = row.started
        status_service.change_status(item, row.status, when=when, changed_by=user)

    # Dates the source knows better than the moment of import.
    fields = []
    if row.status == Status.DONE and row.done is not None and item.done_at != row.done:
        item.done_at = row.done
        fields.append("done_at")
    if row.status in (Status.IN_PROGRESS, Status.DONE):
        started = row.started
        if started is None and (action == "create" or item.started_at is None):
            started = row.created  # best guess when the file has no start date
        if started is not None and item.started_at != started:
            item.started_at = started
            fields.append("started_at")
    if fields:
        item.save(update_fields=fields)

    wants_block = row.blocked and row.status in (Status.TODO, Status.IN_PROGRESS)
    if wants_block != item.is_blocked:
        status_service.set_blocked(item, wants_block, "Flagged in import")
    return action


@transaction.atomic
def apply_import(job: ImportJob, user=None) -> ImportJob:
    plan = plan_import(job)
    team, project = job.team, job.project
    existing = {
        item.external_id: item
        for item in WorkItem.objects.for_team(team).filter(
            project=project, source=WorkItem.Source.CSV
        )
    }
    people = _people_lookup(team)
    sprints = {s.name.lower(): s for s in Sprint.objects.for_team(team).filter(project=project)}
    now = timezone.now()

    counts = {"create": 0, "update": 0, "unchanged": 0}
    for result in plan.results:
        if result.action == "error":
            continue
        counts[_apply_row(job, result.parsed, existing, people, sprints, user, now)] += 1

    # Parent links need every item to exist, so they're a second pass.
    for result in plan.results:
        if result.action == "error" or not result.parsed.parent_id:
            continue
        item = existing[result.parsed.external_id]
        parent = existing.get(result.parsed.parent_id)
        parent_id = parent.id if parent and parent.id != item.id else None
        if item.parent_id != parent_id:
            item.parent_id = parent_id
            item.save(update_fields=["parent"])

    errors = plan.errors
    job.rows_total = len(plan.results)
    job.rows_created = counts["create"]
    job.rows_updated = counts["update"]
    job.rows_unchanged = counts["unchanged"]
    job.rows_failed = len(errors)
    job.errors = [{"row": r.row_number, "errors": r.errors} for r in errors[:MAX_STORED_ERRORS]]
    job.warnings = plan.warnings
    job.status = ImportJob.Status.COMPLETED
    job.completed_at = now
    job.save()

    backfill_snapshots(project)
    return job


TEMPLATE_CSV = (
    "Issue key,Summary,Issue type,Status,Assignee,Story points,"
    "Created,Started,Resolved,Flagged,Parent,Sprint\n"
    "PRJ-1,Example epic,Epic,In Progress,,,2026-10-01,2026-10-01,,,,\n"
    "PRJ-2,Example story,Story,In Progress,Jane Doe,8,2026-10-01,2026-10-05,,,PRJ-1,Sprint 1\n"
    "PRJ-3,Example task,Task,To Do,Jane Doe,3,2026-10-02,,,,PRJ-2,Sprint 1\n"
    "PRJ-4,Example bug,Bug,Done,,2,2026-10-01,2026-10-03,2026-10-08,,PRJ-1,Sprint 1\n"
    "PRJ-5,Example blocked story,Story,To Do,,5,2026-10-03,,,Yes,PRJ-1,Sprint 2\n"
)


def errors_as_csv(job: ImportJob) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["row", "problem"])
    for entry in job.errors:
        for message in entry["errors"]:
            writer.writerow([entry["row"], message])
    return out.getvalue()
