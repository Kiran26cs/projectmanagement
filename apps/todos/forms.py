from apps.tenancy.crud import TeamModelForm, date_input
from .models import Todo


class TodoForm(TeamModelForm):
    class Meta:
        model = Todo
        fields = ["title", "project", "assignee", "due_date", "done"]
        widgets = {"due_date": date_input()}
    