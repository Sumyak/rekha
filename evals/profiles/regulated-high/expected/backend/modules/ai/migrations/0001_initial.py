import django.db.models.deletion
import modules.core.clock
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AiSpend",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("day", models.DateField(unique=True)),
                (
                    "usd",
                    models.DecimalField(decimal_places=6, default=0, max_digits=12),
                ),
                ("requests", models.PositiveIntegerField(default=0)),
            ],
            options={
                "db_table": "ai_spend",
            },
        ),
        migrations.CreateModel(
            name="AiRun",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("job", models.CharField(max_length=64)),
                ("version", models.PositiveIntegerField()),
                ("fingerprint", models.CharField(max_length=64)),
                ("about", models.CharField(blank=True, default="", max_length=200)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("asking", "Asking"),
                            ("answered", "Answered"),
                            ("failed", "Failed"),
                        ],
                        default="asking",
                        max_length=20,
                    ),
                ),
                ("reason", models.CharField(blank=True, default="", max_length=40)),
                ("model", models.CharField(blank=True, default="", max_length=100)),
                ("asked", models.PositiveIntegerField(default=0)),
                ("tokens_in", models.PositiveBigIntegerField(default=0)),
                ("tokens_out", models.PositiveBigIntegerField(default=0)),
                (
                    "usd",
                    models.DecimalField(decimal_places=6, default=0, max_digits=12),
                ),
                ("answer", models.JSONField(blank=True, null=True)),
                ("started_at", models.DateTimeField(default=modules.core.clock.now)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                (
                    "organisation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organisation",
                    ),
                ),
            ],
            options={
                "db_table": "ai_run",
                "abstract": False,
                "base_manager_name": "objects",
                "default_manager_name": "objects",
                "indexes": [models.Index(fields=["fingerprint", "-started_at"], name="ai_run_fingerprint")],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("status", "asking")),
                        fields=("organisation", "fingerprint"),
                        name="ai_run_one_at_a_time",
                    )
                ],
            },
        ),
    ]
