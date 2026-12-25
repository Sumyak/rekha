from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("pretixbase", "0311_fix_unshredded_invoices"),
    ]

    operations = [
        migrations.AddField(
            model_name="item",
            name="door_hint",
            field=models.CharField(blank=True, default="", max_length=190),
        ),
    ]
