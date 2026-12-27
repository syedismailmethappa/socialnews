from django.conf import settings
from django.db import models
from apps.core.models import UUIDTimeStampedModel


class Workspace(UUIDTimeStampedModel):
    class AutomationMode(models.TextChoices):
        MANUAL = "manual", "Manual mode"
        APPROVAL = "approval", "Approval mode"
        AUTOMATIC = "automatic", "Fully automatic mode"

    name = models.CharField(max_length=120)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_workspaces")
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    automation_mode = models.CharField(
        max_length=20,
        choices=AutomationMode.choices,
        default=AutomationMode.APPROVAL,
    )
    automation_paused = models.BooleanField(default=False)
    daily_news_limit = models.PositiveSmallIntegerField(default=10)
    preferred_languages = models.JSONField(default=list)
    preferred_categories = models.JSONField(default=list)
    default_region = models.CharField(max_length=64, default="India / Tamil Nadu")
    auto_discover_licensed_images = models.BooleanField(
        default=True,
        help_text="Automatically search Wikimedia Commons for relevant openly licensed news photos.",
    )
    auto_approve_verified_cc_images = models.BooleanField(
        default=False,
        help_text=(
            "Explicit opt-in: automatically approve Wikimedia Commons images whose individual "
            "license metadata is verified as CC0, public domain, or CC BY with full attribution. "
            "Never auto-approves BBC, Reuters, AP, Google Images, or unverified publisher photos."
        ),
    )

    class Meta:
        db_table = "np_workspaces"

    def __str__(self) -> str:
        return self.name


class WorkspaceMember(UUIDTimeStampedModel):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Administrator"
        EDITOR = "editor", "Editor"
        VIEWER = "viewer", "Viewer"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="workspace_memberships")
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.EDITOR)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_invitations",
    )

    class Meta:
        db_table = "np_workspace_members"
        constraints = [
            models.UniqueConstraint(fields=["workspace", "user"], name="uniq_workspace_member"),
        ]


class BrandKit(UUIDTimeStampedModel):
    workspace = models.OneToOneField(Workspace, on_delete=models.CASCADE, related_name="brand_kit")
    brand_name = models.CharField(max_length=120)
    instagram_username = models.CharField(max_length=80, blank=True)
    logo_url = models.URLField(blank=True)
    watermark_url = models.URLField(blank=True)
    primary_color = models.CharField(max_length=16, default="#090D16")
    secondary_color = models.CharField(max_length=16, default="#151E30")
    accent_color = models.CharField(max_length=16, default="#3B82F6")
    background_color = models.CharField(max_length=16, default="#0F1624")
    headline_font = models.CharField(max_length=80, default="Plus Jakarta Sans")
    body_font = models.CharField(max_length=80, default="DM Sans")
    default_hashtags = models.JSONField(default=list)
    intro_animation = models.CharField(max_length=40, default="slide_up")
    outro_animation = models.CharField(max_length=40, default="fade_brand")
    default_image_template_id = models.UUIDField(null=True, blank=True)
    default_carousel_template_id = models.UUIDField(null=True, blank=True)
    default_video_template_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "np_brand_kits"
