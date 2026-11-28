from django import template

from apps.tenancy import lists

register = template.Library()


@register.simple_tag(takes_context=True)
def option_label(context, kind, key):
    """Display label for a stored list value, cached for the request."""
    request = context.get("request")
    team = getattr(request, "team", None)
    if team is None or not key:
        return key or ""
    cache = request.__dict__.setdefault("_option_labels", {})
    if kind not in cache:
        cache[kind] = lists.labels(team, kind)
    return cache[kind].get(key, key)


@register.simple_tag(takes_context=True)
def option_behavior(context, key):
    """What a project status counts as (not_started, in_progress, on_hold, finished, cancelled)."""
    request = context.get("request")
    team = getattr(request, "team", None)
    if team is None:
        return ""
    cache = request.__dict__.setdefault("_option_behaviors", {})
    if "all" not in cache:
        cache["all"] = {
            o.key: o.behavior
            for o in lists.options(team, lists.Kind.PROJECT_STATUS, include_archived=True)
        }
    return cache["all"].get(key, "")
