# Generated manually for multi-source licensed visual fallback metadata (additive, preserves existing rows)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0005_newsarticle_licensed_image_metadata"),
    ]

    operations = [
        migrations.AddField(
            model_name="newsarticle",
            name="image_attribution_url",
            field=models.URLField(blank=True, max_length=700),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_download_tracking_url",
            field=models.URLField(blank=True, max_length=700),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_media_type",
            field=models.CharField(default="image", max_length=16),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_search_metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_visual_type",
            field=models.CharField(
                choices=[
                    ("actual", "Actual news photograph"),
                    ("illustrative", "Illustrative stock photograph"),
                    ("stock_video", "Illustrative stock video footage"),
                    ("ai_illustration", "AI-generated illustration"),
                    ("text_only", "Text-only graphic"),
                ],
                default="actual",
                max_length=24,
            ),
        ),
    ]
