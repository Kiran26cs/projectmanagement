from django.core.management.base import BaseCommand

from apps.work.services.snapshots import snapshot_all_projects


class Command(BaseCommand):
    help = "Take today's daily snapshot for every active project (the nightly job, run by hand)."

    def handle(self, *args, **options):
        count = snapshot_all_projects()
        self.stdout.write(self.style.SUCCESS(f"Snapshotted {count} project(s)."))
