"""Small helpers shared by the HTMX modal CRUD screens."""

from django import forms
from django.http import HttpResponse
from django.shortcuts import render

from .models import TeamOwnedModel


def refresh_response() -> HttpResponse:
    """Tell HTMX to reload the current page (used after a successful write)."""
    return HttpResponse(status=204, headers={"HX-Refresh": "true"})


class BootstrapFormMixin:
    """Adds Bootstrap 5 classes to every widget."""

    def _style_widgets(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(widget, forms.Select | forms.SelectMultiple):
                css = "form-select"
            else:
                css = "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()


class TeamModelForm(BootstrapFormMixin, forms.ModelForm):
    """ModelForm for a TeamOwnedModel.

    Stamps the team on the instance, limits every foreign key to rows of that team, and keeps
    team-scoped unique constraints in validation.
    """

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, **kwargs)
        self.team = team
        self.instance.team = team
        for field in self.fields.values():
            if isinstance(field, forms.ModelChoiceField):
                model = field.queryset.model
                if issubclass(model, TeamOwnedModel):
                    field.queryset = field.queryset.for_team(team)
        self._style_widgets()

    def _get_validation_exclusions(self):
        # Relations the view has already set on the instance (team, and parents such as project)
        # aren't form fields, but unique constraints that include them must still be validated.
        exclude = super()._get_validation_exclusions()
        for model_field in self.instance._meta.concrete_fields:
            if (
                model_field.is_relation
                and model_field.name not in self.fields
                and getattr(self.instance, model_field.attname) is not None
            ):
                exclude.discard(model_field.name)
        return exclude


class TeamForm(BootstrapFormMixin, forms.Form):
    """Plain (non-model) form that is built the same way as TeamModelForm."""

    def __init__(self, *args, team, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.team = team
        self._style_widgets()


def option_field(team, kind, *, label, required=True, keep=None, preferred=None):
    """Dropdown of a team's editable list (see lists.py). `keep` is a value already in use that
    stays selectable even if it has since been archived; `preferred` is the default choice."""
    from . import lists

    options = lists.choices(team, kind, keep=keep)
    if not required:
        options = [("", "---------"), *options]
    return forms.ChoiceField(
        label=label,
        choices=options,
        required=required,
        initial=lists.default_key(team, kind, preferred) if preferred else None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )


def date_input():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def modal_form(request, form_class, *, title, instance=None, initial=None, submit_label="Save"):
    """GET: render the form as a modal body. POST: save and refresh, or re-render with errors."""
    bound = request.method == "POST"
    form = form_class(
        request.POST if bound else None,
        instance=instance,
        initial=initial,
        team=request.team,
    )
    if bound and form.is_valid():
        form.save()
        return refresh_response()
    return render(
        request,
        "partials/modal_form.html",
        {
            "form": form,
            "title": title,
            "action": request.get_full_path(),
            "submit_label": submit_label,
        },
        status=422 if bound else 200,
    )
