from django.db import migrations

STANDARD = [
    ("Design - development", "design"),
    ("Design - review", "design"),
    ("Design - completion", "design"),
    ("Build - backend", "build"),
    ("Build - UI", "build"),
    ("QA - test case prep", "uat"),
    ("QA - test case execution", "uat"),
    ("Performance test", "uat"),
    ("Release checklist prep", "release"),
    ("Pre-release migrations", "release"),
    ("Release migration", "release"),
]


def seed_and_link(apps, schema_editor):
    """Give every existing team the standard template, and link milestones that were already
    copied from it (matched by name) so older projects share the common ID too."""
    Team = apps.get_model("tenancy", "Team")
    Template = apps.get_model("projects", "MilestoneTemplate")
    Item = apps.get_model("projects", "TemplateMilestone")
    Milestone = apps.get_model("projects", "Milestone")
    for team in Team.objects.all():
        if Template.objects.filter(team=team).exists():
            continue
        template = Template.objects.create(
            team=team, key="standard", name="Standard delivery", is_default=True
        )
        for position, (name, phase) in enumerate(STANDARD, start=1):
            item = Item.objects.create(
                team=team, template=template, name=name, phase=phase, position=position
            )
            Milestone.objects.filter(team=team, name=name, template_item__isnull=True).update(
                template_item=item
            )


class Migration(migrations.Migration):
    dependencies = [
        ("projects", "0003_milestone_templates"),
        ("tenancy", "0002_team_lists"),
    ]

    operations = [migrations.RunPython(seed_and_link, migrations.RunPython.noop)]
