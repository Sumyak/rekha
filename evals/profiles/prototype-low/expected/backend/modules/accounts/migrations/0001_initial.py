import modules.accounts.models
import modules.core.clock
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="User",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("password", models.CharField(max_length=128, verbose_name="password")),
                ("last_login", models.DateTimeField(blank=True, null=True, verbose_name="last login")),
                ("email", models.EmailField(max_length=254, unique=True)),
                ("role", models.CharField(max_length=40)),
                ("is_active", models.BooleanField(default=True)),
                ("date_joined", models.DateTimeField(default=modules.core.clock.now)),
            ],
            options={
                "abstract": False,
            },
            managers=[
                ("objects", modules.accounts.models.UserManager()),
            ],
        ),
    ]
