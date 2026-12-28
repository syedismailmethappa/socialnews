# Generated manually for Workspace multi-source media discovery provider settings (additive)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("workspaces", "0004_workspace_24_7_schedule"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspace",
            name="enable_wikimedia_commons",
            field=models.BooleanField(
                default=True,
                help_text="Search Wikimedia Commons for verified CC0, public domain, and CC BY news photos.",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="enable_pexels",
            field=models.BooleanField(
                default=False,
                help_text="Optional opt-in: search Pexels API (requires PEXELS_API_KEY on backend) with attribution.",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="enable_unsplash",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Optional opt-in: search Unsplash API (requires UNSPLASH_ACCESS_KEY on backend). "
                    "Enforces hotlinking, download tracking, and UTM photographer attribution."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="enable_nasa_media",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Optional opt-in: search NASA Image and Video Library public-domain collections for "
                    "space and astronomy news (excludes third-party copyrighted media and NASA logos)."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="enable_stock_video_fallback",
            field=models.BooleanField(
                default=False,
                help_text="Optional opt-in: allow licensed portrait stock video footage fallback for Reels.",
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="enable_illustrative_photo_fallback",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Optional opt-in: allow relevant licensed stock photos labeled as illustrative visuals "
                    "in Tamil when no verified actual event photo is available."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="enable_ai_illustration_fallback",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Optional opt-in: generate original AI editorial illustrations labeled as AI illustrative "
                    "visuals in Tamil when configured and no licensed photo/video is available."
                ),
            ),
        ),
        migrations.AddField(
            model_name="workspace",
            name="enable_text_only_fallback",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Explicit opt-in (default OFF): allow automatic selection to fall back to plain "
                    "text-only branded graphics when no licensed visual is available."
                ),
            ),
        ),
    ]
