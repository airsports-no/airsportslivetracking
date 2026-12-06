from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("display", "0221_contestant_is_test_flight"),
    ]

    operations = [
        migrations.AddField(
            model_name="person",
            name="traccar_devices_registered",
            field=models.BooleanField(
                db_index=True,
                default=True,
                editable=False,
                help_text="False while the person's app and simulator devices could not be registered in Traccar (it was unreachable or refused us when the person was created or renamed). Traccar drops positions from a device it does not know, so display.services.person_devices.ensure_person_devices registers them later (periodic task, when a flight is given to the person, when the app asks for its profile) and sets this to True.",
            ),
        ),
    ]
