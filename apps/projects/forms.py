from django import forms
from django.contrib.auth import get_user_model

from apps.tenancy.crud import TeamModelForm, date_input

from .models import Milestone, Project


class ProjectForm(TeamModelForm):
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

    def clean_key(self):
        return self.cleaned_data["key"].strip().upper()


class MilestoneForm(TeamModelForm):
    class Meta:
        model = Milestone
        fields = ["name", "phase", "due_date", "status"]
        widgets = {"due_date": date_input()}
