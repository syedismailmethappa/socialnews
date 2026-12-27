# Generated manually for Workspace daily 10-Reel schedule and explicit opt-in automation

import apps.workspaces.models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("workspaces", "0002_workspace_auto_licensed_images"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspace",
            name="auto_approve_verified_content",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Explicit Owner/Admin opt-in: auto-approve and schedule eligible Reels that pass "
                    "verification, non-sensitive checks, and verified image-rights/text-only approval. "
                    "Never bypasses editorial review for sensitive or unverified stories."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="auto_prepare_ig_containers",
            field=models.BooleanField(
                default=True,
                help_text="Pre-create Instagram media containers shortly before scheduled slot time when live gates pass.",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="auto_reel_pipeline_enabled",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Explicit Owner/Admin opt-in: automatically create 10 daily IST slots and prepare "
                    "5 individual Tamil Reels per 06:00/18:00 IST batch."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="daily_batch_size",
            field=models.PositiveSmallIntegerField(
                default=5,
                help_text="Number of unique stories prepared per morning/evening batch (max 5).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="daily_reel_target",
            field=models.PositiveSmallIntegerField(
                default=10,
                help_text="Target number of individual daily news Reels per IST day (max 10).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="evening_reel_slots",
            field=models.JSONField(
                default=apps.workspaces.models.default_evening_reel_slots,
                help_text="Editable evening IST publishing times in HH:MM format (5 slots default).",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="morning_reel_slots",
            field=models.JSONField(
                default=apps.workspaces.models.default_morning_reel_slots,
                help_text="Editable morning IST publishing times in HH:MM format (5 slots default).",
            ),
        ),
    ]
