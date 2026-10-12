from .models import Membership

SESSION_KEY = "current_team_id"


class TeamMiddleware:
    """Sets request.team / request.membership / request.memberships for the signed-in user.

    The team id kept in the session is only trusted if the user actually has a membership
    in that team; otherwise it falls back to their first team.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.team = None
        request.membership = None
        request.memberships = []

        if request.user.is_authenticated:
            memberships = list(
                Membership.objects.filter(user=request.user).select_related("team__organization")
            )
            request.memberships = memberships
            chosen = next(
                (m for m in memberships if m.team_id == request.session.get(SESSION_KEY)), None
            )
            if chosen is None and memberships:
                chosen = memberships[0]
                request.session[SESSION_KEY] = chosen.team_id
            if chosen is not None:
                request.membership = chosen
                request.team = chosen.team

        return self.get_response(request)
