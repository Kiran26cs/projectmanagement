from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from apps.tenancy.models import TeamOwnedModel


class Project(TeamOwnedModel):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        ACTIVE = "active", "Active"
        ON_HOLD = "on_hold", "On hold"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"

    class Priority(models.IntegerChoices):
        CRITICAL = 1, "Critical"
        HIGH = 2, "High"
        MEDIUM = 3, "Medium"
        LOW = 4, "Low"

    name = models.CharField(max_length=200)
    key = models.CharField(max_length=10, help_text="Short code, e.g. PAY")
    description = models.TextField("Scope", blank=True)
    status = models.CharField(max_length=40, default=Status.PLANNED)  # a ListOption key
    priority = models.PositiveSmallIntegerField(choices=Priority.choices, default=Priority.MEDIUM)
    start = models.DateField(null=True, blank=True)
    target_date = models.DateField(null=True, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    archived = models.BooleanField(default=False)

    history = HistoricalRecords()

    class Meta:
        ordering = ["priority", "name"]
        constraints = [
            models.UniqueConstraint(fields=["team", "key"], name="projects_project_key_uniq"),
            models.CheckConstraint(
                condition=Q(start__isnull=True)
                | Q(target_date__isnull=True)
                | Q(target_date__gte=F("start")),
                name="projects_project_dates_ordered",
                violation_error_message="Target date must be on or after the start date.",
            ),
        ]

    def __str__(self):
        return f"{self.key} {self.name}"


class MilestoneTemplate(TeamOwnedModel):
    """A named set of milestones that is copied onto a project when it is created.

    Templates are never deleted (archive them instead) and changing one does not touch existing
    projects: the milestones are copied once, at creation.
    """

    key = models.SlugField(max_length=60, editable=False)
    name = models.CharField(max_length=100)
    is_default = models.BooleanField(
        default=False, help_text="Preselected when a new project is created."
    )
    archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["team", "key"], name="projects_mtemplate_key_uniq"),
            models.UniqueConstraint(fields=["team", "name"], name="projects_mtemplate_name_uniq"),
        ]

    def __str__(self):
        return self.name


class TemplateMilestone(TeamOwnedModel):
    """One milestone of a template. Its id is the "common ID" shared by every project's copy, so
    milestones can be filtered across projects. Archive it instead of deleting it."""

    template = models.ForeignKey(
        MilestoneTemplate, on_delete=models.PROTECT, related_name="items"
    )
    name = models.CharField(max_length=200)
    phase = models.CharField(max_length=40, blank=True)  # a ListOption key
    position = models.PositiveIntegerField(default=0)
    archived = models.BooleanField(default=False)

    history = HistoricalRecords()

    class Meta:
        ordering = ["template", "position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["template", "name"], name="projects_titem_name_uniq"),
        ]

    def __str__(self):
        return self.name


class Milestone(TeamOwnedModel):
    class Phase(models.TextChoices):
        DESIGN = "design", "Design"
        BUILD = "build", "Build"
        UAT = "uat", "UAT"
        RELEASE = "release", "Release"
        CLOSURE = "closure", "Closure"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DONE = "done", "Done"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="milestones")
    name = models.CharField(max_length=200)
    phase = models.CharField(max_length=40, blank=True)  # a ListOption key
    template_item = models.ForeignKey(
        TemplateMilestone,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name="milestones",
        help_text="Set when the milestone was copied from a template; shared by all projects.",
    )
    due_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    completed_at = models.DateTimeField(null=True, blank=True, editable=False)

    history = HistoricalRecords()

    class Meta:
        ordering = ["due_date", "name"]

    def __str__(self):
        return f"{self.project.key}: {self.name}"

    def save(self, *args, **kwargs):
        if self.status == self.Status.DONE and self.completed_at is None:
            self.completed_at = timezone.now()
        elif self.status != self.Status.DONE:
            self.completed_at = None
        super().save(*args, **kwargs)

    @property
    def is_overdue(self) -> bool:
        return self.status != self.Status.DONE and self.due_date < timezone.localdate()
