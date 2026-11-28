from apps.tenancy.models import TeamOwnedModel
from apps.projects.models import Project
from apps.people.models import Person
from django.db.models import F

from django.db import models

class Todo(TeamOwnedModel):
    title = models.CharField(max_length=100)
    done = models.BooleanField(default=False)
    due_date = models.DateField(null=True, blank=True)
    assignee = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="todos")


    class Meta:
        ordering = ["done", F("due_date").asc(nulls_last=True), "id"]
        indexes = [models.Index(fields=["team", "done"])]

    def __str__(self):
            return self.title