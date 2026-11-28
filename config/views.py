from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse
from django.shortcuts import render

from apps.projects.dashboard import dashboard_data

def home(request):
    if request.team is None:
        return render(request, "no_team.html", status=403)
    return render(request, "home.html", dashboard_data(request.team))


@login_not_required
def health(request):
    return JsonResponse({"status": "ok"})
