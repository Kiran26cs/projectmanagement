from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.people.models import Person
from apps.projects.models import Project
from apps.tenancy.crud import modal_form, refresh_response
from apps.tenancy.models import Role
from apps.tenancy.permissions import team_role_required

from .forms import TodoForm
from .models import Todo

PAGE_SIZE = 50


def _todo(request, pk):
    return get_object_or_404(
        Todo.objects.for_team(request.team).select_related("project", "assignee"), pk=pk
    )


@team_role_required(Role.VIEWER)
def item_list(request):
    team = request.team
    todos = Todo.objects.for_team(team).select_related("project", "assignee")
    params = request.GET
    project_id = params.get("project", "")
    assignee_id = params.get("assignee", "")
    status = params.get("status", "open")
    q = params.get("q", "").strip()

    if project_id.isdigit():
        todos = todos.filter(project_id=int(project_id))
    if assignee_id.isdigit():
        todos = todos.filter(assignee_id=int(assignee_id))
    elif assignee_id == "none":
        todos = todos.filter(assignee__isnull=True)
    if status == "open":
        todos = todos.filter(done=False)
    elif status == "done":
        todos = todos.filter(done=True)
    if q:
        todos = todos.filter(title__icontains=q)

    page = Paginator(todos, PAGE_SIZE).get_page(params.get("page"))
    query = params.copy()
    query.pop("page", None)

    context = {
        "page": page,
        "querystring": query.urlencode(),
        "filters": {
            "project": project_id,
            "assignee": assignee_id,
            "status": status,
            "q": q,
        },
        "projects": Project.objects.for_team(team).filter(archived=False),
        "people": Person.objects.for_team(team).filter(is_active=True),
        "today": timezone.localdate(),
        "can_edit": request.membership.has_role(Role.MEMBER),
    }
    template = "todos/_list.html" if request.headers.get("HX-Request") else "todos/list.html"
    return render(request, template, context)


@team_role_required(Role.MEMBER)
def item_create(request):
    return modal_form(request, TodoForm, title="New to-do", submit_label="Create")


@team_role_required(Role.MEMBER)
def item_edit(request, pk):
    todo = _todo(request, pk)
    return modal_form(request, TodoForm, instance=todo, title="Edit to-do")


@require_POST
@team_role_required(Role.MEMBER)
def item_toggle_done(request, pk):
    todo = _todo(request, pk)
    todo.done = not todo.done
    todo.save()
    return refresh_response()


@require_POST
@team_role_required(Role.MEMBER)
def item_delete(request, pk):
    _todo(request, pk).delete()
    return refresh_response()
