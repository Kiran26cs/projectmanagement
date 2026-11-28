import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

INVITATION_TTL_DAYS = 14


class Role(models.TextChoices):
    OWNER = "owner", "Owner"
    LEAD = "lead", "Lead"
    MEMBER = "member", "Member"
    VIEWER = "viewer", "Viewer"


ROLE_RANK = {Role.VIEWER: 0, Role.MEMBER: 1, Role.LEAD: 2, Role.OWNER: 3}


class Organization(models.Model):
    name = models.CharField(max_length=200, unique=True)
    # Empty list means any email domain may be invited.
    allowed_email_domains = models.JSONField(default=list, blank=True)

    def __str__(self):
        return self.name

    def allows_email(self, email: str) -> bool:
        domains = [d.lower().lstrip("@") for d in self.allowed_email_domains]
        return not domains or email.rsplit("@", 1)[-1].lower() in domains


class Team(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="teams")
    name = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="tenancy_team_name_uniq")
        ]
        ordering = ["organization__name", "name"]

    def __str__(self):
        return f"{self.organization.name} / {self.name}"


class Membership(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "team"], name="tenancy_membership_uniq")
        ]

    def __str__(self):
        return f"{self.user} @ {self.team} ({self.role})"

    @property
    def rank(self) -> int:
        return ROLE_RANK[self.role]

    def has_role(self, minimum: str) -> bool:
        return self.rank >= ROLE_RANK[minimum]


def default_expiry():
    return timezone.now() + timedelta(days=INVITATION_TTL_DAYS)


def new_token():
    return secrets.token_urlsafe(32)


class InvitationQuerySet(models.QuerySet):
    def pending(self):
        return self.filter(accepted_at__isnull=True, expires_at__gt=timezone.now())


class Invitation(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField()
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    token = models.CharField(max_length=64, unique=True, default=new_token, editable=False)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(default=default_expiry)
    accepted_at = models.DateTimeField(null=True, blank=True)

    objects = InvitationQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["team", "email"],
                condition=models.Q(accepted_at__isnull=True),
                name="tenancy_invitation_one_open_per_email",
            )
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.email} -> {self.team} ({self.role})"

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)


class TeamQuerySet(models.QuerySet):
    def for_team(self, team):
        return self.filter(team=team)


class TeamOwnedModel(models.Model):
    """Base for every tenant-owned table. Always query via `.for_team(request.team)`."""

    team = models.ForeignKey(
        Team, on_delete=models.CASCADE, related_name="%(app_label)s_%(class)s_set"
    )

    objects = TeamQuerySet.as_manager()

    class Meta:
        abstract = True


class ListOption(TeamOwnedModel):
    """One value in a team-editable list (work item types, milestone phases, project statuses).

    `key` is what records store and never changes; `label` is what people see and can be renamed.
    Values are archived rather than removed so existing records keep a meaningful label.
    """

    class Kind(models.TextChoices):
        WORK_ITEM_TYPE = "work_item_type", "Work item types"
        MILESTONE_PHASE = "milestone_phase", "Milestone phases"
        PROJECT_STATUS = "project_status", "Project statuses"

    class Behavior(models.TextChoices):
        """What a project status counts as, so reports and badges keep working when renamed."""

        NOT_STARTED = "not_started", "Not started"
        IN_PROGRESS = "in_progress", "In progress"
        ON_HOLD = "on_hold", "On hold"
        FINISHED = "finished", "Finished"
        CANCELLED = "cancelled", "Cancelled"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    key = models.CharField(max_length=40)
    label = models.CharField(max_length=60)
    behavior = models.CharField(max_length=12, choices=Behavior.choices, blank=True)
    position = models.PositiveIntegerField(default=0)
    archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["kind", "position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["team", "kind", "key"], name="tenancy_listoption_uniq")
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.label}"
