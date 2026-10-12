from django import forms

from . import services
from .models import ROLE_RANK, Role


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
