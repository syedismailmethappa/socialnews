# Generated manually for DailyReelSlot 24/7 Reel + Image cycle support (additive)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("publishing", "0003_daily_reel_slots_and_delay"),
        ("workspaces", "0004_workspace_24_7_schedule"),
    ]

    operations = [
        migrations.AddField(
            model_name="dailyreelslot",
            name="cycle_index",
            field=models.PositiveSmallIntegerField(db_index=True, default=1),
        ),
        migrations.AddField(
            model_name="dailyreelslot",
            name="cycle_start_utc",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="dailyreelslot",
            name="post_type",
            field=models.CharField(
                choices=[
                    ("image", "Single Image"),
                    ("carousel", "Carousel"),
                    ("reel", "Reel"),
                    ("story", "Story"),
                ],
                db_index=True,
                default="reel",
                max_length=16,
            ),
        ),
        migrations.AlterField(
            model_name="dailyreelslot",
            name="batch",
            field=models.CharField(
                choices=[
                    ("morning", "Morning batch"),
                    ("evening", "Evening batch"),
                    ("rolling", "Rolling 24/7 cycle"),
                ],
                db_index=True,
                max_length=16,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="dailyreelslot",
            name="uniq_daily_reel_slot_time",
        ),
        migrations.AddConstraint(
            model_name="dailyreelslot",
            constraint=models.UniqueConstraint(
                fields=("workspace", "slot_date_ist", "slot_time_ist", "post_type"),
                name="uniq_daily_reel_slot_time",
            ),
        ),
        migrations.AddIndex(
            model_name="dailyreelslot",
            index=models.Index(
                fields=["workspace", "slot_date_ist", "cycle_index"],
                name="np_daily_re_workspa_cycle_idx",
            ),
        ),
    ]
