from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.people.models import Person
from apps.projects.models import Milestone, Project
from apps.tenancy.models import TeamOwnedModel


class Sprint(TeamOwnedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="sprints")
    name = models.CharField(max_length=100)
    start = models.DateField(null=True, blank=True)
    end = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["start", "name"]
        constraints = [
            models.UniqueConstraint(fields=["project", "name"], name="work_sprint_name_uniq"),
            models.CheckConstraint(
                condition=Q(start__isnull=True) | Q(end__isnull=True) | Q(end__gte=F("start")),
                name="work_sprint_dates_ordered",
                violation_error_message="End date must be on or after the start date.",
            ),
        ]

    def __str__(self):
        return f"{self.project.key} {self.name}"


class WorkItem(TeamOwnedModel):
    """A story, task or bug.

    `current_status` is only ever written by `work.services.status` (design rule 5), which also
    writes the WorkItemTransition row in the same transaction.
    """

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual"
        CSV = "csv", "CSV import"
        JIRA = "jira", "Jira"
        ADO = "ado", "Azure DevOps"

    class Type(models.TextChoices):
        STORY = "story", "Story"
        TASK = "task", "Task"
        BUG = "bug", "Bug"
        EPIC = "epic", "Epic"

    class Status(models.TextChoices):
        TODO = "todo", "To do"
        IN_PROGRESS = "in_progress", "In progress"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="work_items")
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    external_id = models.CharField(max_length=100, blank=True)
    type = models.CharField(max_length=10, choices=Type.choices, default=Type.TASK)
    title = models.CharField(max_length=300)
    assignee = models.ForeignKey(
        Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="work_items"
    )
    estimate = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    current_status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.TODO, editable=False
    )
    source_status = models.CharField(
        max_length=100, blank=True, editable=False, help_text="Status text as imported"
    )
    created_src = models.DateTimeField(
        null=True, blank=True, help_text="Created date in the source"
    )
    started_at = models.DateTimeField(null=True, blank=True, editable=False)
    done_at = models.DateTimeField(null=True, blank=True, editable=False)
    is_blocked = models.BooleanField(default=False, editable=False)
    blocked_reason = models.CharField(max_length=300, blank=True, editable=False)
    blocked_since = models.DateTimeField(null=True, blank=True, editable=False)
    milestone = models.ForeignKey(
        Milestone, null=True, blank=True, on_delete=models.SET_NULL, related_name="work_items"
    )
    sprint = models.ForeignKey(
        Sprint, null=True, blank=True, on_delete=models.SET_NULL, related_name="work_items"
    )
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["project__key", "external_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["team", "project", "source", "external_id"],
                condition=~Q(external_id=""),
                name="work_item_external_id_uniq",
            ),
        ]
        indexes = [models.Index(fields=["project", "current_status"])]

    def __str__(self):
        return f"{self.external_id or self.pk} {self.title}"

    @property
    def is_open(self) -> bool:
        return self.current_status in (self.Status.TODO, self.Status.IN_PROGRESS)

    @property
    def start_reference(self):
        return self.started_at or self.created_src or self.created_at

    @property
    def age_days(self) -> int:
        """Days since the item started (falls back to created), for items still open."""
        return max(0, (timezone.now() - self.start_reference).days)

    @property
    def blocked_days(self) -> int | None:
        if not self.is_blocked or self.blocked_since is None:
            return None
        return max(0, (timezone.now() - self.blocked_since).days)


class WorkItemTransition(TeamOwnedModel):
    work_item = models.ForeignKey(WorkItem, on_delete=models.CASCADE, related_name="transitions")
    from_status = models.CharField(max_length=12, blank=True)
    to_status = models.CharField(max_length=12)
    changed_at = models.DateTimeField()
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["changed_at", "id"]

    def __str__(self):
        return f"{self.work_item_id}: {self.from_status or '-'} -> {self.to_status}"


class DailySnapshot(TeamOwnedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="snapshots")
    date = models.DateField()
    total_scope = models.PositiveIntegerField()
    done = models.PositiveIntegerField()
    open = models.PositiveIntegerField()
    blocked = models.PositiveIntegerField(default=0)
    total_points = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    done_points = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    reconstructed = models.BooleanField(
        default=False, help_text="Rebuilt from item dates rather than captured on the day"
    )

    class Meta:
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(fields=["project", "date"], name="work_snapshot_day_uniq")
        ]

    def __str__(self):
        return f"{self.project.key} {self.date}: {self.done}/{self.total_scope}"


class ImportJob(TeamOwnedModel):
    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Uploaded"
        COMPLETED = "completed", "Completed"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="import_jobs")
    source = models.CharField(max_length=10, default="csv")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UPLOADED)
    filename = models.CharField(max_length=255)
    raw_data = models.TextField(editable=False)
    mapping = models.JSONField(default=dict, blank=True)
    options = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    rows_total = models.PositiveIntegerField(default=0)
    rows_created = models.PositiveIntegerField(default=0)
    rows_updated = models.PositiveIntegerField(default=0)
    rows_unchanged = models.PositiveIntegerField(default=0)
    rows_failed = models.PositiveIntegerField(default=0)
    errors = models.JSONField(default=list, blank=True)
    warnings = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.filename} -> {self.project.key} ({self.status})"

    @property
    def rows_ok(self) -> int:
        return self.rows_created + self.rows_updated + self.rows_unchanged
