from django.conf import settings
from django.db import models
from django.db.models import F, Q
from simple_history.models import HistoricalRecords

from apps.projects.models import Project
from apps.tenancy.models import TeamOwnedModel


class Person(TeamOwnedModel):
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True)
    title = models.CharField(max_length=100, blank=True)
    weekly_hours = models.DecimalField(
        max_digits=5, decimal_places=2, default=40, help_text="Contracted hours per week"
    )
    is_active = models.BooleanField(default=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "people"
        constraints = [
            models.CheckConstraint(
                condition=Q(weekly_hours__gt=0, weekly_hours__lte=80),
                name="people_person_weekly_hours_range",
                violation_error_message="Weekly hours must be between 0 and 80.",
            )
        ]

    def __str__(self):
        return self.name


class Skill(TeamOwnedModel):
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["team", "name"], name="people_skill_uniq")]

    def __str__(self):
        return self.name


class PersonSkill(TeamOwnedModel):
    class Level(models.IntegerChoices):
        BEGINNER = 1, "1 - Beginner"
        WORKING = 2, "2 - Working"
        PROFICIENT = 3, "3 - Proficient"
        ADVANCED = 4, "4 - Advanced"
        EXPERT = 5, "5 - Expert"

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="person_skills")
    skill = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name="person_skills")
    level = models.PositiveSmallIntegerField(choices=Level.choices, default=Level.WORKING)

    class Meta:
        ordering = ["skill__name"]
        constraints = [
            models.UniqueConstraint(fields=["person", "skill"], name="people_personskill_uniq")
        ]

    def __str__(self):
        return f"{self.person} - {self.skill} ({self.level})"


class Allocation(TeamOwnedModel):
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="allocations")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="allocations")
    percent = models.PositiveSmallIntegerField(help_text="Share of this person's time, 1-100")
    start = models.DateField()
    end = models.DateField(null=True, blank=True, help_text="Leave empty if open-ended")

    history = HistoricalRecords()

    class Meta:
        ordering = ["start", "person__name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(percent__gte=1, percent__lte=100),
                name="people_allocation_percent_range",
                violation_error_message="Percent must be between 1 and 100.",
            ),
            models.CheckConstraint(
                condition=Q(end__isnull=True) | Q(end__gte=F("start")),
                name="people_allocation_dates_ordered",
                violation_error_message="End date must be on or after the start date.",
            ),
        ]

    def __str__(self):
        return f"{self.person} on {self.project} at {self.percent}%"


class Leave(TeamOwnedModel):
    class Type(models.TextChoices):
        ANNUAL = "annual", "Annual leave"
        SICK = "sick", "Sick leave"
        PARENTAL = "parental", "Parental leave"
        TRAINING = "training", "Training"
        OTHER = "other", "Other"

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="leaves")
    type = models.CharField(max_length=10, choices=Type.choices, default=Type.ANNUAL)
    start = models.DateField()
    end = models.DateField()

    class Meta:
        ordering = ["start"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end__gte=F("start")),
                name="people_leave_dates_ordered",
                violation_error_message="End date must be on or after the start date.",
            )
        ]

    def __str__(self):
        return f"{self.person} {self.get_type_display()} {self.start}..{self.end}"


class Holiday(TeamOwnedModel):
    date = models.DateField()
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["team", "date"], name="people_holiday_uniq")]

    def __str__(self):
        return f"{self.date} {self.name}"


class ReviewNote(TeamOwnedModel):
    """A private, dated note about a person for performance reviews (Lead and above only)."""

    class Category(models.TextChoices):
        GENERAL = "general", "General"
        STRENGTH = "strength", "Strength"
        GROWTH = "growth", "Growth area"
        KUDOS = "kudos", "Kudos"
        CONCERN = "concern", "Concern"
        GOAL = "goal", "Goal"

    class Rating(models.IntegerChoices):
        NEEDS_IMPROVEMENT = 1, "1 - Needs improvement"
        BELOW = 2, "2 - Below expectations"
        MEETS = 3, "3 - Meets expectations"
        EXCEEDS = 4, "4 - Exceeds expectations"
        OUTSTANDING = 5, "5 - Outstanding"

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="review_notes")
    date = models.DateField(help_text="When this happened or was observed")
    category = models.CharField(max_length=10, choices=Category.choices, default=Category.GENERAL)
    rating = models.PositiveSmallIntegerField(choices=Rating.choices, null=True, blank=True)
    text = models.TextField(max_length=4000)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.person} {self.date} {self.get_category_display()}"
