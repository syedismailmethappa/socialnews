# Generated manually for NewsArticle Image Rights Management (additive, preserves existing rows)

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0003_expand_article_urls"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="newsarticle",
            name="image_credit",
            field=models.CharField(blank=True, max_length=180),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_license_type",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_permission_evidence",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_rights_approved_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_rights_approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="approved_article_image_rights",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_rights_note",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_rights_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("missing", "Missing photo"),
                    ("rights_pending", "Rights pending review"),
                    ("approved", "Rights approved"),
                    ("text_only_approved", "Text-only approved"),
                    ("rejected", "Rights rejected"),
                ],
                db_index=True,
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_source",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="text_only_approved",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="text_only_approved_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="text_only_approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="approved_text_only_articles",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="text_only_reason",
            field=models.TextField(blank=True),
        ),
    ]
