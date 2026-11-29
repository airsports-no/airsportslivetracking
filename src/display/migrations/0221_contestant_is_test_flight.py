from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("display", "0220_clear_prefilled_intended_task_types"),
    ]

    operations = [
        migrations.AddField(
            model_name="contestant",
            name="is_test_flight",
            field=models.BooleanField(
                default=False,
                help_text="A contestant made by the organiser's test flight tool: a generated flight that exercises the scoring of the task. It is scored like any contestant but does not count against the contest's pilot limit and never uses a token.",
            ),
        ),
    ]
