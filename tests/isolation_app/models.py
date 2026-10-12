from django.db import models

from apps.tenancy.models import TeamOwnedModel


class Widget(TeamOwnedModel):
    name = models.CharField(max_length=50)
