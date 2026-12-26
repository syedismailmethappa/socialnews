# Generated manually to match VideoProject.template_id and VideoProject.design_settings

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("videos", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="videoproject",
            name="template_id",
            field=models.CharField(default="modern_news", max_length=64),
        ),
        migrations.AddField(
            model_name="videoproject",
            name="design_settings",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
