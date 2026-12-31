from django.db import migrations, models

import modules.core.clock
from modules.core.append_only import AppendOnly


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Seen",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("at", models.DateTimeField(default=modules.core.clock.now)),
                ("user", models.CharField(blank=True, max_length=64)),
                ("table", models.CharField(max_length=120)),
                ("record", models.CharField(blank=True, max_length=255)),
                ("why", models.CharField(blank=True, max_length=200)),
                ("route", models.CharField(max_length=300)),
                ("status", models.PositiveSmallIntegerField()),
            ],
            options={
                "db_table": "core_seen",
                "indexes": [
                    models.Index(fields=["table", "record", "at"], name="core_seen_record"),
                    models.Index(fields=["user", "at"], name="core_seen_user"),
                ],
            },
        ),
        AppendOnly("core_seen.Seen"),
    ]
