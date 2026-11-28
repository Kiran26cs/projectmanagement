from django import forms
from django.utils import timezone

from apps.tenancy.crud import TeamForm, TeamModelForm, date_input

from .models import Allocation, Holiday, Leave, Person, PersonSkill, ReviewNote, Skill


class PersonForm(TeamModelForm):
    class Meta:
        model = Person
        fields = ["name", "email", "title", "weekly_hours", "is_active"]


class AllocationForm(TeamModelForm):
    class Meta:
        model = Allocation
        fields = ["person", "project", "percent", "start", "end"]
        widgets = {"start": date_input(), "end": date_input()}

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        self.fields["person"].queryset = self.fields["person"].queryset.filter(is_active=True)
        self.fields["project"].queryset = self.fields["project"].queryset.filter(archived=False)


class LeaveForm(TeamModelForm):
    class Meta:
        model = Leave
        fields = ["person", "type", "start", "end"]
        widgets = {"start": date_input(), "end": date_input()}


class HolidayForm(TeamModelForm):
    class Meta:
        model = Holiday
        fields = ["date", "name"]
        widgets = {"date": date_input()}


class PersonSkillForm(TeamForm):
    """Add a skill to a person; the skill is created on the fly if the team doesn't have it."""

    skill = forms.CharField(max_length=100)
    level = forms.ChoiceField(choices=PersonSkill.Level.choices, initial=PersonSkill.Level.WORKING)

    def __init__(self, *args, team, instance=None, initial=None, **kwargs):
        super().__init__(*args, team=team, initial=initial, **kwargs)
        self.person = instance

    def save(self):
        name = " ".join(self.cleaned_data["skill"].split())
        skill = Skill.objects.for_team(self.team).filter(name__iexact=name).first()
        if skill is None:
            skill = Skill.objects.create(team=self.team, name=name)
        PersonSkill.objects.update_or_create(
            team=self.team,
            person=self.person,
            skill=skill,
            defaults={"level": int(self.cleaned_data["level"])},
        )


class ReviewNoteForm(TeamModelForm):
    class Meta:
        model = ReviewNote
        fields = ["date", "category", "rating", "text"]
        widgets = {"date": date_input(), "text": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        if not self.instance.pk:
            self.fields["date"].initial = timezone.localdate()
