from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("display", "0222_person_traccar_devices_registered"),
    ]

    operations = [
        migrations.AddField(
            model_name="playingcard",
            name="time",
            field=models.DateTimeField(
                blank=True,
                help_text="When the card was dealt: the time the gate was crossed, or when the card was dealt by hand. The map's replay shows the hand as it was at the replay's time. Empty for cards dealt before this was recorded.",
                null=True,
            ),
        ),
    ]
