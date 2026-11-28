from django import forms
from django.db.models import Max

from . import lists, services
from .crud import TeamModelForm
from .models import ROLE_RANK, ListOption, Role


class InviteForm(forms.Form):
    email = forms.EmailField()
    role = forms.ChoiceField(choices=Role.choices, initial=Role.MEMBER)

    def __init__(self, *args, team, actor_membership, **kwargs):
        super().__init__(*args, **kwargs)
        self.team = team
        # You can't hand out a role above your own.
        self.fields["role"].choices = [
            (value, label)
            for value, label in Role.choices
            if ROLE_RANK[value] <= actor_membership.rank
            and (actor_membership.role == Role.OWNER or value in (Role.MEMBER, Role.VIEWER))
        ]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        services.validate_invitation(self.team, email)
        return email


class ListOptionForm(TeamModelForm):
    """Add or rename a value in one of the team lists (the kind comes from the instance)."""

    class Meta:
        model = ListOption
        fields = ["label", "behavior"]

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, team=team, **kwargs)
        if self.instance.kind == ListOption.Kind.PROJECT_STATUS:
            self.fields["behavior"].choices = ListOption.Behavior.choices
            self.fields["behavior"].required = True
            self.fields["behavior"].label = "Counts as"
            self.fields["behavior"].help_text = (
                "Keeps reports working when you rename or add statuses: Finished and Cancelled "
                "projects stop getting nightly snapshots, and the badge colour follows this."
            )
        else:
            del self.fields["behavior"]

    def clean_label(self):
        label = " ".join(self.cleaned_data["label"].split())
        if lists.label_taken(self.team, self.instance.kind, label, exclude_pk=self.instance.pk):
            raise forms.ValidationError("This list already has a value with that name.")
        return label

    def save(self, commit=True):
        if not self.instance.pk:
            kind = self.instance.kind
            rows = ListOption.objects.for_team(self.team).filter(kind=kind)
            self.instance.position = (rows.aggregate(m=Max("position"))["m"] or 0) + 1
            self.instance.key = lists.new_key(self.team, kind, self.cleaned_data["label"])
        return super().save(commit)
