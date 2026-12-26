# Generated manually to add exact NewsArticle linkage on VideoScene

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("news", "0001_initial"),
        ("videos", "0002_videoproject_design_settings"),
    ]

    operations = [
        migrations.AddField(
            model_name="videoscene",
            name="source_article",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="video_scenes",
                to="news.newsarticle",
            ),
        ),
    ]
