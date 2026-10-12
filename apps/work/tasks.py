from celery import shared_task

from .services.snapshots import snapshot_all_projects


@shared_task
def nightly_snapshots() -> int:
    return snapshot_all_projects()
