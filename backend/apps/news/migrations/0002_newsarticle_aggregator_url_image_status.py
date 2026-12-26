# Generated manually for NewsArticle aggregator URL resolution and image diagnostics

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("news", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="newsarticle",
            name="aggregator_url",
            field=models.URLField(blank=True, max_length=600),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_error",
            field=models.CharField(blank=True, max_length=300),
        ),
        migrations.AddField(
            model_name="newsarticle",
            name="image_status",
            field=models.CharField(blank=True, db_index=True, max_length=32),
        ),
    ]
