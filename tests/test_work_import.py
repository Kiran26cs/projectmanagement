from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.people.models import Person
from apps.projects.models import Project
from apps.tenancy.models import Role
from apps.work.models import DailySnapshot, ImportJob, Sprint, WorkItem, WorkItemTransition
from apps.work.services import csv_import

pytestmark = pytest.mark.django_db
S = WorkItem.Status

HEADER = (
    "Issue key,Summary,Issue Type,Status,Assignee,Story Points,"
    "Created,Resolved,Flagged,Parent,Sprint"
)
CSV = f"""{HEADER}
PAY-1,Checkout epic,Epic,In Progress,,,01/Jan/26 9:00 AM,,,,
PAY-2,Card form,Story,Done,Ann,5,02/Jan/26 9:00 AM,10/Jan/26 5:00 PM,,PAY-1,Sprint 1
PAY-3,Fix rounding,Bug,In Progress,Bob,2,05/Jan/26 9:00 AM,,Impediment,PAY-1,Sprint 1
PAY-4,Receipts,Task,To Do,,3,06/Jan/26 9:00 AM,,,PAY-1,Sprint 2
PAY-5,Dropped idea,Story,Won't Do,,8,06/Jan/26 9:00 AM,,,,
"""


@pytest.fixture
def project(team_a):
    return Project.objects.create(team=team_a, name="Payments", key="PAY")


@pytest.fixture
def people(team_a):
    return [Person.objects.create(team=team_a, name=n) for n in ("Ann", "Bob")]


def make_job(project, text=CSV, **options):
    headers, _ = csv_import.read_csv(text)
    return ImportJob.objects.create(
        team=project.team,
        project=project,
        filename="export.csv",
        raw_data=text,
        mapping=csv_import.guess_mapping(headers),
        options=options,
    )


# ---------- reading ----------


def test_guess_mapping_recognises_jira_columns():
    headers, _ = csv_import.read_csv(CSV)
    mapping = csv_import.guess_mapping(headers)
    assert mapping["external_id"] == 0 and mapping["title"] == 1 and mapping["sprint"] == 10
    assert mapping["done"] == 7 and mapping["blocked"] == 8 and mapping["estimate"] == 5


def test_reads_bom_semicolons_and_skips_blank_rows():
    text = "﻿Key;Summary\nA-1;One\n\n;\nA-2;Two\n"
    headers, rows = csv_import.read_csv(text)
    assert headers == ["Key", "Summary"]
    assert [n for n, _ in rows] == [2, 5]


@pytest.mark.parametrize("text", ["", "   \n", "Key,Summary\n"])
def test_unusable_files_raise(text):
    with pytest.raises(csv_import.CsvError):
        csv_import.read_csv(text)


def test_row_limit(monkeypatch):
    monkeypatch.setattr(csv_import, "MAX_ROWS", 2)
    with pytest.raises(csv_import.CsvError, match="limit"):
        csv_import.read_csv("Key,Summary\n1,a\n2,b\n3,c\n")


def test_decode_falls_back_to_windows_1252():
    assert csv_import.decode_upload("Résumé".encode("cp1252")) == "Résumé"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Done", (S.DONE, True)),
        ("  in   progress ", (S.IN_PROGRESS, True)),
        ("Won't Do", (S.CANCELLED, True)),
        ("", (S.TODO, True)),
        ("Awaiting sign-off", (S.TODO, False)),
    ],
)
def test_guess_status(text, expected):
    assert csv_import.guess_status(text) == expected


# ---------- planning ----------


def test_plan_counts_and_warnings(project, people):
    plan = csv_import.plan_import(make_job(project))
    assert (plan.count("create"), plan.count("error")) == (5, 0)
    assert plan.warnings == []


def test_plan_reports_row_level_errors(project):
    text = (
        f"{HEADER}\n"
        "A-1,Good,Task,To Do,,1,01/Jan/26,,,,\n"
        ",No key,Task,To Do,,,,,,,\n"
        "A-3,,Task,To Do,,,,,,,\n"
        "A-4,Bad number,Task,To Do,,lots,,,,,\n"
        "A-5,Bad date,Task,To Do,,,not a date,,,,\n"
        "A-1,Duplicate,Task,To Do,,,,,,,\n"
    )
    plan = csv_import.plan_import(make_job(project, text))
    assert plan.count("create") == 1
    by_row = {r.row_number: r.errors for r in plan.errors}
    assert set(by_row) == {3, 4, 5, 6, 7}
    assert "Missing issue key" in by_row[3][0]
    assert "Missing title" in by_row[4][0]
    assert "not a number" in by_row[5][0]
    assert "recognisable date" in by_row[6][0]
    assert "first seen on row 2" in by_row[7][0]


def test_plan_warns_about_unknown_assignee_parent_and_status(project):
    text = f"{HEADER}\nA-1,One,Task,Awaiting QA,Zed,,,,,A-99,\n"
    warnings = " ".join(csv_import.plan_import(make_job(project, text)).warnings)
    assert "Zed" in warnings and "A-99" in warnings and "Awaiting QA" in warnings


def test_status_overrides_and_dayfirst(project):
    text = f"{HEADER}\nA-1,One,Task,Awaiting QA,,,03/04/2026,,,,\n"
    job = make_job(project, text, status_overrides={"awaiting qa": "in_progress"}, dayfirst=True)
    row = csv_import.plan_import(job).results[0].parsed
    assert row.status == S.IN_PROGRESS
    assert (row.created.month, row.created.day) == (4, 3)


def test_mapping_requires_key_and_title():
    assert len(csv_import.validate_mapping({})) == 2
    assert csv_import.validate_mapping({"external_id": 0, "title": 1}) == []


# ---------- applying ----------


def test_apply_creates_items_with_history(project, people):
    job = csv_import.apply_import(make_job(project))
    assert (job.rows_created, job.rows_failed, job.status) == (5, 0, "completed")
    items = {i.external_id: i for i in WorkItem.objects.filter(project=project)}

    card = items["PAY-2"]
    assert (card.current_status, card.type, card.estimate) == (S.DONE, "story", Decimal("5.00"))
    assert card.assignee.name == "Ann" and card.sprint.name == "Sprint 1"
    assert card.done_at.day == 10 and card.started_at.day == 2  # started falls back to created
    assert card.source == WorkItem.Source.CSV and card.source_status == "Done"
    assert [t.to_status for t in card.transitions.all()] == ["todo", "done"]
    assert card.transitions.last().changed_at == card.done_at

    bug = items["PAY-3"]
    assert bug.type == "bug" and bug.is_blocked and bug.current_status == S.IN_PROGRESS
    assert bug.blocked_since is not None
    assert items["PAY-5"].current_status == S.CANCELLED
    assert items["PAY-2"].parent == items["PAY-1"] == items["PAY-4"].parent
    assert Sprint.objects.filter(project=project).count() == 2


def test_apply_skips_bad_rows_and_stores_error_report(project):
    text = f"{HEADER}\nA-1,Good,Task,To Do,,,,,,,\nA-2,,Task,To Do,,,,,,,\n"
    job = csv_import.apply_import(make_job(project, text))
    assert (job.rows_created, job.rows_failed, job.rows_total) == (1, 1, 2)
    assert job.errors == [{"row": 3, "errors": ["Missing title."]}]
    report = csv_import.errors_as_csv(job)
    assert report.splitlines() == ["row,problem", "3,Missing title."]


def test_reimport_is_idempotent(project, people):
    csv_import.apply_import(make_job(project))
    items_before = WorkItem.objects.count()
    transitions_before = WorkItemTransition.objects.count()

    again = csv_import.apply_import(make_job(project))
    assert (again.rows_created, again.rows_updated, again.rows_unchanged) == (0, 0, 5)
    assert WorkItem.objects.count() == items_before
    assert WorkItemTransition.objects.count() == transitions_before


def test_reimport_updates_changed_rows_and_records_the_transition(project, people):
    csv_import.apply_import(make_job(project))
    changed = CSV.replace(
        "PAY-4,Receipts,Task,To Do,,3,", "PAY-4,Receipts v2,Task,Done,Bob,3,"
    ).replace(
        "PAY-3,Fix rounding,Bug,In Progress,Bob,2,05/Jan/26 9:00 AM,,Impediment",
        "PAY-3,Fix rounding,Bug,In Progress,Bob,2,05/Jan/26 9:00 AM,,",
    )
    job = csv_import.apply_import(make_job(project, changed))
    assert (job.rows_updated, job.rows_unchanged, job.rows_created) == (2, 3, 0)

    receipts = WorkItem.objects.get(external_id="PAY-4")
    assert receipts.title == "Receipts v2" and receipts.current_status == S.DONE
    assert receipts.assignee.name == "Bob"
    assert [t.to_status for t in receipts.transitions.all()] == ["todo", "done"]
    assert not WorkItem.objects.get(external_id="PAY-3").is_blocked


def test_import_never_touches_another_teams_items(project, team_b):
    other_project = Project.objects.create(team=team_b, name="Other", key="PAY")
    csv_import.apply_import(make_job(other_project))
    before = list(WorkItem.objects.filter(project=other_project).values_list("pk", "title"))
    csv_import.apply_import(make_job(project, CSV.replace("Card form", "Renamed")))
    assert list(WorkItem.objects.filter(project=other_project).values_list("pk", "title")) == before
    assert WorkItem.objects.filter(project=project).count() == 5


def test_manual_items_are_not_matched_by_csv_ids(project):
    from apps.work.services import status as svc

    svc.create_item(
        team=project.team, project=project, title="Manual", external_id="PAY-2", source="manual"
    )
    csv_import.apply_import(make_job(project))
    assert WorkItem.objects.filter(project=project, external_id="PAY-2").count() == 2


def test_import_backfills_a_burnup_history(project):
    csv_import.apply_import(make_job(project))
    rows = DailySnapshot.objects.filter(project=project).order_by("date")
    assert rows.exists() and all(r.reconstructed for r in rows)
    first = rows.first()
    assert first.date.isoformat() == "2026-01-01" and first.total_scope == 1
    jan10 = rows.get(date="2026-01-10")
    assert (jan10.total_scope, jan10.done) == (4, 1)  # PAY-5 is cancelled, so not in scope
    assert rows.last().date == timezone.localdate() - timedelta(days=1)


# ---------- the screens ----------


def upload(client, project, text=CSV, name="export.csv"):
    return client.post(
        reverse("work:import_start"),
        {"project": project.pk, "file": SimpleUploadedFile(name, text.encode(), "text/csv")},
    )


def test_full_import_flow_through_the_ui(login, owner_a, project, people):
    client = login(owner_a)
    response = upload(client, project)
    job = ImportJob.objects.get()
    assert response.status_code == 302 and response["Location"] == reverse(
        "work:import_map", args=[job.pk]
    )

    mapping_page = client.get(response["Location"])
    assert mapping_page.status_code == 200 and "Issue key" in mapping_page.content.decode()

    post = {name: idx for name, idx in job.mapping.items()}
    assert client.post(reverse("work:import_map", args=[job.pk]), post).status_code == 302

    preview = client.get(reverse("work:import_preview", args=[job.pk]))
    html = preview.content.decode()
    assert preview.status_code == 200 and "Nothing has been saved yet" in html
    assert WorkItem.objects.count() == 0  # previewing writes nothing

    confirm = client.post(reverse("work:import_confirm", args=[job.pk]))
    assert confirm.status_code == 302
    assert WorkItem.objects.count() == 5
    result = client.get(confirm["Location"]).content.decode()
    assert "5 created" in result

    # A finished job can't be re-run from the wizard.
    assert client.post(reverse("work:import_confirm", args=[job.pk])).status_code == 302
    assert WorkItem.objects.count() == 5
    assert client.get(reverse("work:import_map", args=[job.pk])).status_code == 302


def test_mapping_without_title_column_is_rejected(login, owner_a, project):
    client = login(owner_a)
    upload(client, project)
    job = ImportJob.objects.get()
    response = client.post(reverse("work:import_map", args=[job.pk]), {"external_id": 0})
    assert response.status_code == 422 and "Choose a column for" in response.content.decode()


def test_status_override_form_changes_the_preview(login, owner_a, project):
    client = login(owner_a)
    text = f"{HEADER}\nA-1,One,Task,Awaiting QA,,,,,,,\n"
    upload(client, project, text)
    job = ImportJob.objects.get()
    client.post(reverse("work:import_preview", args=[job.pk]), {"status::awaiting qa": "done"})
    job.refresh_from_db()
    assert job.options["status_overrides"] == {"awaiting qa": "done"}
    client.post(reverse("work:import_confirm", args=[job.pk]))
    assert WorkItem.objects.get().current_status == S.DONE


def test_error_report_download(login, owner_a, project):
    client = login(owner_a)
    upload(client, project, f"{HEADER}\nA-1,,Task,To Do,,,,,,,\nA-2,Ok,Task,To Do,,,,,,,\n")
    job = ImportJob.objects.get()
    client.post(reverse("work:import_confirm", args=[job.pk]))
    response = client.get(reverse("work:import_errors_csv", args=[job.pk]))
    assert response["Content-Type"].startswith("text/csv")
    assert "Missing title." in response.content.decode()


@pytest.mark.parametrize("name", ["x.csv"])
def test_bad_uploads_are_friendly_errors(login, owner_a, project, name):
    client = login(owner_a)
    assert upload(client, project, "", name).status_code == 422
    assert client.post(reverse("work:import_start"), {"project": project.pk}).status_code == 422
    assert client.post(reverse("work:import_start"), {}).status_code == 422
    assert not ImportJob.objects.exists()


def test_import_needs_lead_and_is_team_scoped(login, make_user, team_a, team_b, project):
    member = make_user("m@example.com", team_a, Role.MEMBER)
    assert login(member).get(reverse("work:import_start")).status_code == 403

    lead_b = make_user("lead-b@example.com", team_b, Role.LEAD)
    owner = make_user("o@example.com", team_a, Role.OWNER)
    login(owner)
    upload(login(owner), project)
    job = ImportJob.objects.get()
    foreign = login(lead_b)
    for name in ("import_map", "import_preview", "import_result", "import_errors_csv"):
        assert foreign.get(reverse(f"work:{name}", args=[job.pk])).status_code == 404
    assert foreign.post(reverse("work:import_confirm", args=[job.pk])).status_code == 404
