# Generated manually for Workspace 24/7 rolling 36-post/day scheduling (additive)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("workspaces", "0003_workspace_daily_reel_schedule"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspace",
            name="auto_24_7_enabled",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Explicit Owner/Admin opt-in: enable fully automatic 24/7 rolling 2-hour publishing "
                    "(12 Reels + 24 image posts = 36 posts/IST day)."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="cycle_interval_minutes",
            field=models.PositiveSmallIntegerField(
                default=120,
                help_text="Minutes between consecutive 24/7 publishing cycles (default 120 = every 2 hours).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="cycle_start_time_ist",
            field=models.CharField(
                default="00:00",
                help_text="First 24/7 cycle start time in HH:MM Asia/Kolkata format (default 00:00).",
                max_length=5,
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="daily_image_target",
            field=models.PositiveSmallIntegerField(
                default=24,
                help_text="Target number of individual daily news image posts per IST day (max 24).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="image_post_offset_1_minutes",
            field=models.PositiveSmallIntegerField(
                default=5,
                help_text="Minutes after each Reel slot to publish Image post 1 (default 5).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="image_post_offset_2_minutes",
            field=models.PositiveSmallIntegerField(
                default=10,
                help_text="Minutes after each Reel slot to publish Image post 2 (default 10).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="max_missed_cycles_per_tick",
            field=models.PositiveSmallIntegerField(
                default=1,
                help_text="Maximum missed cycles allowed to catch up in one run (prevents burst publishing).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="schedule_mode",
            field=models.CharField(
                choices=[
                    ("rolling_24_7", "Rolling 24/7 (12 Reels + 24 Images)"),
                    ("fixed_batches", "Fixed morning/evening Reel batches"),
                ],
                default="rolling_24_7",
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="workspace",
            name="daily_reel_target",
            field=models.PositiveSmallIntegerField(
                default=12,
                help_text="Target number of individual daily news Reels per IST day (max 12).",
            ),
        ),
    ]
