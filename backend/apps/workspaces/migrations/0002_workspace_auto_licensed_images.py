# Generated manually for Workspace licensed news image automation (additive, safe defaults)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("workspaces", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspace",
            name="auto_approve_verified_cc_images",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Explicit opt-in: automatically approve Wikimedia Commons images whose individual "
                    "license metadata is verified as CC0, public domain, or CC BY with full attribution. "
                    "Never auto-approves BBC, Reuters, AP, Google Images, or unverified publisher photos."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="auto_discover_licensed_images",
            field=models.BooleanField(
                default=True,
                help_text="Automatically search Wikimedia Commons for relevant openly licensed news photos.",
            ),
        ),
    ]
