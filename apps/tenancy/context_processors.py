from django.conf import settings


def tenancy(request):
    return {
        "google_configured": bool(settings.GOOGLE_CLIENT_ID),
        "current_team": getattr(request, "team", None),
        "current_membership": getattr(request, "membership", None),
        "user_memberships": getattr(request, "memberships", []),
    }
