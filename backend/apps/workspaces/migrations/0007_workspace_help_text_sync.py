# Generated to sync rolling 24/7 help_text metadata only (no DDL change, default=False preserved)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("workspaces", "0006_workspace_default_automation_voice"),
    ]

    operations = [
        migrations.AlterField(
            model_name="workspace",
            name="auto_approve_verified_content",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Explicit Owner/Admin opt-in: auto-approve and schedule eligible Reels/images that pass "
                    "verification, non-sensitive checks, and verified image-rights/text-only approval. "
                    "Never bypasses editorial review for sensitive or unverified stories."
                ),
            ),
        ),
        migrations.AlterField(
            model_name="workspace",
            name="auto_reel_pipeline_enabled",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Explicit Owner/Admin opt-in: automatically create daily IST slots and prepare "
                    "scheduled Tamil Reels."
                ),
            ),
        ),
    ]
