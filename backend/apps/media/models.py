from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.workspaces.models import Workspace


class MediaAsset(UUIDTimeStampedModel):
    class AssetType(models.TextChoices):
        IMAGE = "image", "Image"
        VIDEO = "video", "Video"
        AUDIO = "audio", "Audio"
        LOGO = "logo", "Logo"
        BACKGROUND = "background", "Background"
        CAROUSEL_SLIDE = "carousel_slide", "Carousel slide"

    class AssetRole(models.TextChoices):
        SOURCE_PHOTO = "source_photo", "Raw licensed source photo"
        SOURCE_VIDEO = "source_video", "Raw licensed source video"
        RENDERED_IMAGE = "rendered_image", "Rendered news graphic"
        RENDERED_VIDEO = "rendered_video", "Rendered Reel video"
        CAROUSEL_SLIDE = "carousel_slide", "Rendered carousel slide"
        THUMBNAIL = "thumbnail", "Generated thumbnail"
        TEMPLATE = "template", "Template graphic"
        AI_ILLUSTRATION = "ai_illustration", "AI-generated illustration"
        LOGO = "logo", "Brand logo"
        AUDIO = "audio", "Audio asset"
        UNKNOWN = "unknown", "Unclassified legacy asset"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="media_assets")
    title = models.CharField(max_length=180)
    asset_type = models.CharField(max_length=20, choices=AssetType.choices, db_index=True)
    asset_role = models.CharField(
        max_length=24,
        choices=AssetRole.choices,
        default=AssetRole.UNKNOWN,
        db_index=True,
    )
    is_generated_output = models.BooleanField(default=False, db_index=True)
    is_rights_verified = models.BooleanField(default=False, db_index=True)
    source_provider = models.CharField(max_length=64, blank=True)
    source_url = models.URLField(max_length=700, blank=True)
    source_page_url = models.URLField(max_length=700, blank=True)
    license_url = models.URLField(max_length=500, blank=True)
    url = models.URLField(max_length=700)
    storage_provider = models.CharField(max_length=32, default="cloudinary")
    storage_public_id = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=80, blank=True)
    file_size_bytes = models.BigIntegerField(default=0)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration_seconds = models.FloatField(null=True, blank=True)
    is_ai_generated = models.BooleanField(default=False)
    license_name = models.CharField(max_length=120, blank=True)
    attribution_text = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = "np_media_assets"
        indexes = [
            models.Index(
                fields=["workspace", "asset_type", "created_at"],
                name="np_media_as_workspa_d888d0_idx",
            ),
            models.Index(
                fields=["workspace", "asset_role", "is_generated_output", "is_rights_verified"],
                name="np_media_as_workspa_role_idx",
            ),
        ]
