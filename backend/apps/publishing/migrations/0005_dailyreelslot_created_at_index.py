# Generated to align DailyReelSlot.created_at db_index=True with UUIDTimeStampedModel (additive)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("publishing", "0004_dailyreelslot_post_type_cycle"),
    ]

    operations = [
        migrations.AlterField(
            model_name="dailyreelslot",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, db_index=True),
        ),
    ]
