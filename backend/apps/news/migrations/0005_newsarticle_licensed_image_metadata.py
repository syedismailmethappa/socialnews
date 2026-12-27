# Generated manually for automatic licensed news image discovery metadata (additive, preserves existing rows)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0004_newsarticle_image_rights"),
    ]

    operations = [
        migrations.AddField(
            model_name="newsarticle",
            name="image_auto_approved",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_license_url",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_source_page_url",
            field=models.URLField(blank=True, max_length=700),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_verification_evidence",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
