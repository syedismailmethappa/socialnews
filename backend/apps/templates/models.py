from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.workspaces.models import Workspace


class ContentTemplate(UUIDTimeStampedModel):
    class Format(models.TextChoices):
        SQUARE = "1080x1080", "Instagram Square (1080x1080)"
        PORTRAIT = "1080x1350", "Instagram Portrait (1080x1350)"
        STORY_REEL = "1080x1920", "Story / Reel (1080x1920)"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="templates", null=True, blank=True)
    name = models.CharField(max_length=140)
    category = models.CharField(max_length=64, default="daily_headline")
    language = models.CharField(max_length=8, default="en")
    format = models.CharField(max_length=16, choices=Format.choices, default=Format.PORTRAIT)
    is_system_preset = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    canvas_json = models.JSONField(default=dict)
    thumbnail_url = models.URLField(max_length=500, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "np_content_templates"


class TemplateVersion(UUIDTimeStampedModel):
    template = models.ForeignKey(ContentTemplate, on_delete=models.CASCADE, related_name="versions")
    version_number = models.PositiveIntegerField()
    canvas_json = models.JSONField()
    change_note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = "np_template_versions"
        constraints = [
            models.UniqueConstraint(fields=["template", "version_number"], name="uniq_template_version"),
        ]
