# Generated manually for per-workspace default automation voice persistence (additive)

from django.db import migrations, models
from django.db.models import Q

ISMANEWS_TAMIL_MALE_VOICE_ID = "ta-IN-ValluvarNeural"


def set_ismanews_default_voice(apps, schema_editor):
    """
    Set Valluvar (ta-IN-ValluvarNeural) as the default automation voice for existing
    IsmaNEWS workspaces without altering existing VideoProject records or unrelated workspaces.
    """
    Workspace = apps.get_model("workspaces", "Workspace")
    ismanews_workspaces = (
        Workspace.objects.filter(default_automation_voice_id="")
        .filter(
            Q(name__icontains="ismanews")
            | Q(name__icontains="isma news")
            | Q(brand_kit__brand_name__icontains="ismanews")
            | Q(brand_kit__brand_name__icontains="isma news")
        )
        .distinct()
    )
    for ws in ismanews_workspaces:
        ws.default_automation_voice_id = ISMANEWS_TAMIL_MALE_VOICE_ID
        ws.save(update_fields=["default_automation_voice_id"])


class Migration(migrations.Migration):

    dependencies = [
        ("workspaces", "0005_workspace_media_discovery_providers"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspace",
            name="default_automation_voice_id",
            field=models.CharField(
                blank=True,
                default="",
                help_text=(
                    "Per-workspace default TTS voice ID for future automated Reels "
                    "(e.g., ta-IN-ValluvarNeural or ta-IN-PallaviNeural). "
                    "Applies to future Reels only; manual per-video voice selections remain independent."
                ),
                max_length=120,
            ),
        ),
        migrations.RunPython(set_ismanews_default_voice, migrations.RunPython.noop),
    ]
