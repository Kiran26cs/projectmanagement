from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.tenancy.models import Membership, Organization, Role, Team


class Command(BaseCommand):
    help = "Create the first owner (user, organization, team, owner membership). Safe to re-run."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="Google account email of the owner")
        parser.add_argument("--org", default="My Organization")
        parser.add_argument("--team", default="My Team")

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        email = options["email"].strip().lower()

        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User.objects.create_user(email=email)
            self.stdout.write(f"Created user {email}")

        org, _ = Organization.objects.get_or_create(name=options["org"])
        team, _ = Team.objects.get_or_create(organization=org, name=options["team"])
        membership, created = Membership.objects.get_or_create(
            user=user, team=team, defaults={"role": Role.OWNER}
        )
        if not created and membership.role != Role.OWNER:
            membership.role = Role.OWNER
            membership.save(update_fields=["role"])

        self.stdout.write(
            self.style.SUCCESS(
                f"{email} is owner of {org.name} / {team.name}. Sign in with Google."
            )
        )
