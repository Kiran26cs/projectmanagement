from django import forms
from django.contrib.auth import get_user_model
from django.db import transaction

from apps.tenancy.crud import TeamModelForm, date_input, option_field
from apps.tenancy.models import ListOption

from . import milestone_templates as mt
from .models import Milestone, MilestoneTemplate, Project, TemplateMilestone


class ProjectForm(TeamModelForm):
    template = forms.ChoiceField(
        label="Start from template",
        required=False,
        help_text=(
            "A template adds ready-made milestones with placeholder dates spread up to the target "
            "date. You can edit or delete any of them afterwards."
        ),
    )

    class Meta:
        model = Project
        fields = [
            "name",
            "key",
            "status",
            "priority",
            "owner",
            "start",
            "target_date",
            "description",
        ]
        widgets = {
            "start": date_input(),
            "target_date": date_input(),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        self.fields["owner"].queryset = get_user_model().objects.filter(memberships__team=team)
        self.fields["status"] = option_field(
            team,
            ListOption.Kind.PROJECT_STATUS,
            label="Status",
            keep=self.instance.status if self.instance.pk else None,
            preferred=Project.Status.PLANNED,
        )
        if self.instance.pk:
            del self.fields["template"]  # only offered when a project is created
        else:
            mt.seed_default_template(team)
            self.fields["template"].choices = mt.choices(team)
            self.fields["template"].initial = mt.default_key(team)
            self.order_fields(["template"])

    def clean_key(self):
        return self.cleaned_data["key"].strip().upper()

    @transaction.atomic
    def save(self, commit=True):
        creating = self.instance.pk is None
        project = super().save(commit)
        if commit and creating:
            mt.apply_template(project, self.cleaned_data.get("template") or mt.BLANK)
        return project


class MilestoneForm(TeamModelForm):
    class Meta:
        model = Milestone
        fields = ["name", "phase", "due_date", "status"]
        widgets = {"due_date": date_input()}

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        self.fields["phase"] = option_field(
            team,
            ListOption.Kind.MILESTONE_PHASE,
            label="Phase",
            required=False,
            keep=self.instance.phase if self.instance.pk else None,
        )


class MilestoneTemplateForm(TeamModelForm):
    class Meta:
        model = MilestoneTemplate
        fields = ["name", "is_default"]

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    @transaction.atomic
    def save(self, commit=True):
        template = super().save(commit=False)
        if not template.pk:
            template.key = mt.new_key(self.team, template.name)
        if commit:
            template.save()
            if template.is_default:
                MilestoneTemplate.objects.for_team(self.team).exclude(pk=template.pk).update(
                    is_default=False
                )
        return template


class TemplateMilestoneForm(TeamModelForm):
    class Meta:
        model = TemplateMilestone
        fields = ["name", "phase"]

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        self.fields["phase"] = option_field(
            team,
            ListOption.Kind.MILESTONE_PHASE,
            label="Phase",
            required=False,
            keep=self.instance.phase if self.instance.pk else None,
        )

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def save(self, commit=True):
        item = super().save(commit=False)
        if not item.pk:
            last = item.template.items.order_by("-position").first()
            item.position = (last.position + 1) if last else 1
        if commit:
            item.save()
        return item
