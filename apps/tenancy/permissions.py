from functools import wraps

from django.core.exceptions import PermissionDenied

from .models import Role


def team_role_required(minimum: str = Role.VIEWER):
    """View decorator: the user needs a membership in request.team with at least this role."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            membership = getattr(request, "membership", None)
            if membership is None or not membership.has_role(minimum):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


class TeamRoleRequiredMixin:
    """Class-based view equivalent; set `minimum_role`."""

    minimum_role = Role.VIEWER

    def dispatch(self, request, *args, **kwargs):
        membership = getattr(request, "membership", None)
        if membership is None or not membership.has_role(self.minimum_role):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)
