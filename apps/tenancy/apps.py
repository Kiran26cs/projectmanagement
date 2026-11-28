from django.apps import AppConfig
from django.db.models.signals import post_save


class TenancyConfig(AppConfig):
    name = "apps.tenancy"
    label = "tenancy"

    def ready(self):
        from .lists import seed_team
        from .models import Team

        def seed_new_team(sender, instance, created, raw=False, **kwargs):
            if created and not raw:
                seed_team(instance)

        # weak=False: the receiver is a local function and would otherwise be garbage collected.
        post_save.connect(
            seed_new_team, sender=Team, weak=False, dispatch_uid="tenancy_seed_team_lists"
        )
