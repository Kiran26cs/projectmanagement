from django import forms

from apps.tenancy.crud import TeamForm, TeamModelForm, date_input, option_field
from apps.tenancy.models import ListOption
from apps.work.models import Sprint, WorkItem
from apps.work.services import status as status_service


class ProjectScopedSelect(forms.Select):
    """Tags each option with its project so the page can hide other projects' options."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        instance = getattr(value, "instance", None)
        if instance is not None:
            option["attrs"]["data-project"] = instance.project_id
        return option


class WorkItemForm(TeamModelForm):
    class Meta:
        model = WorkItem
        fields = ["project", "type", "title", "assignee", "estimate", "milestone", "sprint"]
        widgets = {"milestone": ProjectScopedSelect, "sprint": ProjectScopedSelect}

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        self.fields["project"].queryset = self.fields["project"].queryset.filter(archived=False)
        if self.instance.pk:
            self.fields["project"].disabled = True  # moving items between projects isn't supported
        self.fields["assignee"].queryset = self.fields["assignee"].queryset.filter(is_active=True)
        self.fields["type"] = option_field(
            team,
            ListOption.Kind.WORK_ITEM_TYPE,
            label="Type",
            keep=self.instance.type if self.instance.pk else None,
            preferred=WorkItem.Type.TASK,
        )
        # Once the project is known, only offer its own milestones and sprints. When it isn't yet
        # (blank form), all are listed and the page narrows them as the project is picked.
        project_id = self._selected_project_id()
        if project_id:
            for name in ("milestone", "sprint"):
                field = self.fields[name]
                field.queryset = field.queryset.filter(project_id=project_id)

    def _selected_project_id(self) -> int | None:
        if self.instance.pk:
            return self.instance.project_id
        raw = self.data.get(self.add_prefix("project")) if self.is_bound else None
        raw = raw or self.initial.get("project")
        raw = getattr(raw, "pk", raw)
        return int(raw) if str(raw or "").isdigit() else None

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
