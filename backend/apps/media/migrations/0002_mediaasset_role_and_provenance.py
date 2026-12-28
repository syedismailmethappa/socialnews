# Generated manually to separate raw licensed source media from rendered/generated outputs (additive, safe defaults)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("media", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="mediaasset",
            name="asset_role",
            field=models.CharField(
                choices=[
                    ("source_photo", "Raw licensed source photo"),
                    ("source_video", "Raw licensed source video"),
                    ("rendered_image", "Rendered news graphic"),
                    ("rendered_video", "Rendered Reel video"),
                    ("carousel_slide", "Rendered carousel slide"),
                    ("thumbnail", "Generated thumbnail"),
                    ("template", "Template graphic"),
                    ("ai_illustration", "AI-generated illustration"),
                    ("logo", "Brand logo"),
                    ("audio", "Audio asset"),
                    ("unknown", "Unclassified legacy asset"),
                ],
                db_index=True,
                default="unknown",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="mediaasset",
            name="is_generated_output",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="mediaasset",
            name="is_rights_verified",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="mediaasset",
            name="license_url",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name="mediaasset",
            name="source_page_url",
            field=models.URLField(blank=True, max_length=700),
        ),
        migrations.AddField(
            model_name="mediaasset",
            name="source_provider",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="mediaasset",
            name="source_url",
            field=models.URLField(blank=True, max_length=700),
        ),
        migrations.AddIndex(
            model_name="mediaasset",
            index=models.Index(
                fields=["workspace", "asset_role", "is_generated_output", "is_rights_verified"],
                name="np_media_as_workspa_role_idx",
            ),
        ),
    ]
