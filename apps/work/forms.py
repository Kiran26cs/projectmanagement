from django import forms

from apps.tenancy.crud import TeamForm, TeamModelForm, date_input
from apps.work.models import Sprint, WorkItem
from apps.work.services import status as status_service


class WorkItemForm(TeamModelForm):
    class Meta:
        model = WorkItem
        fields = ["project", "type", "title", "assignee", "estimate", "milestone", "sprint"]

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        self.fields["project"].queryset = self.fields["project"].queryset.filter(archived=False)
        if self.instance.pk:
            self.fields["project"].disabled = True  # moving items between projects isn't supported
        self.fields["assignee"].queryset = self.fields["assignee"].queryset.filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        project = cleaned.get("project")
        for name in ("milestone", "sprint"):
            related = cleaned.get(name)
            if project and related and related.project_id != project.id:
                self.add_error(name, f"This {name} belongs to a different project.")
        return cleaned

    def save(self, commit=True):
        if self.instance.pk:
            return super().save(commit)
        # New items go through the status service so they get their initial transition.
        fields = {
            name: value
            for name, value in self.cleaned_data.items()
            if name in {f.name for f in WorkItem._meta.fields}
        }
        self.instance = status_service.create_item(
            team=self.team, source=WorkItem.Source.MANUAL, **fields
        )
        return self.instance


class BlockForm(TeamForm):
    reason = forms.CharField(max_length=300, label="Why is it blocked?")

    def __init__(self, *args, team, instance=None, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        self.item = instance

    def save(self):
        status_service.set_blocked(self.item, True, self.cleaned_data["reason"])


class SprintForm(TeamModelForm):
    class Meta:
        model = Sprint
        fields = ["name", "start", "end"]
        widgets = {"start": date_input(), "end": date_input()}
