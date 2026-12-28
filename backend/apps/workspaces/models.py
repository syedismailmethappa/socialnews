from django.conf import settings
from django.db import models
from apps.core.models import UUIDTimeStampedModel


def default_morning_reel_slots() -> list[str]:
    return ["07:30", "08:30", "09:30", "11:30", "13:30"]


def default_evening_reel_slots() -> list[str]:
    return ["19:30", "20:15", "21:00", "21:45", "22:30"]


class Workspace(UUIDTimeStampedModel):
    class AutomationMode(models.TextChoices):
        MANUAL = "manual", "Manual mode"
        APPROVAL = "approval", "Approval mode"
        AUTOMATIC = "automatic", "Fully automatic mode"

    class ScheduleMode(models.TextChoices):
        ROLLING_24_7 = "rolling_24_7", "Rolling 24/7 (12 Reels + 24 Images)"
        FIXED_BATCHES = "fixed_batches", "Fixed morning/evening Reel batches"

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
    schedule_mode = models.CharField(
        max_length=20,
        choices=ScheduleMode.choices,
        default=ScheduleMode.ROLLING_24_7,
    )
    cycle_interval_minutes = models.PositiveSmallIntegerField(
        default=120,
        help_text="Minutes between consecutive 24/7 publishing cycles (default 120 = every 2 hours).",
    )
    cycle_start_time_ist = models.CharField(
        max_length=5,
        default="00:00",
        help_text="First 24/7 cycle start time in HH:MM Asia/Kolkata format (default 00:00).",
    )
    image_post_offset_1_minutes = models.PositiveSmallIntegerField(
        default=5,
        help_text="Minutes after each Reel slot to publish Image post 1 (default 5).",
    )
    image_post_offset_2_minutes = models.PositiveSmallIntegerField(
        default=10,
        help_text="Minutes after each Reel slot to publish Image post 2 (default 10).",
    )
    daily_reel_target = models.PositiveSmallIntegerField(
        default=12,
        help_text="Target number of individual daily news Reels per IST day (max 12).",
    )
    daily_image_target = models.PositiveSmallIntegerField(
        default=24,
        help_text="Target number of individual daily news image posts per IST day (max 24).",
    )
    daily_batch_size = models.PositiveSmallIntegerField(
        default=5,
        help_text="Number of unique stories prepared per morning/evening batch (max 5).",
    )
    morning_reel_slots = models.JSONField(
        default=default_morning_reel_slots,
        help_text="Editable morning IST publishing times in HH:MM format (5 slots default).",
    )
    evening_reel_slots = models.JSONField(
        default=default_evening_reel_slots,
        help_text="Editable evening IST publishing times in HH:MM format (5 slots default).",
    )
    auto_reel_pipeline_enabled = models.BooleanField(
        default=False,
        help_text=(
            "Explicit Owner/Admin opt-in: automatically create daily IST slots and prepare "
            "scheduled Tamil Reels."
        ),
    )
    auto_24_7_enabled = models.BooleanField(
        default=False,
        help_text=(
            "Explicit Owner/Admin opt-in: enable fully automatic 24/7 rolling 2-hour publishing "
            "(12 Reels + 24 image posts = 36 posts/IST day)."
        ),
    )
    auto_approve_verified_content = models.BooleanField(
        default=False,
        help_text=(
            "Explicit Owner/Admin opt-in: auto-approve and schedule eligible Reels/images that pass "
            "verification, non-sensitive checks, and verified image-rights/text-only approval. "
            "Never bypasses editorial review for sensitive or unverified stories."
        ),
    )
    auto_prepare_ig_containers = models.BooleanField(
        default=True,
        help_text="Pre-create Instagram media containers shortly before scheduled slot time when live gates pass.",
    )
    max_missed_cycles_per_tick = models.PositiveSmallIntegerField(
        default=1,
        help_text="Maximum missed cycles allowed to catch up in one run (prevents burst publishing).",
    )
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
    enable_wikimedia_commons = models.BooleanField(
        default=True,
        help_text="Search Wikimedia Commons for verified CC0, public domain, and CC BY news photos.",
    )
    enable_pexels = models.BooleanField(
        default=False,
        help_text="Optional opt-in: search Pexels API (requires PEXELS_API_KEY on backend) with attribution.",
    )
    enable_unsplash = models.BooleanField(
        default=False,
        help_text=(
            "Optional opt-in: search Unsplash API (requires UNSPLASH_ACCESS_KEY on backend). "
            "Enforces hotlinking, download tracking, and UTM photographer attribution."
        ),
    )
    enable_nasa_media = models.BooleanField(
        default=False,
        help_text=(
            "Optional opt-in: search NASA Image and Video Library public-domain collections for "
            "space and astronomy news (excludes third-party copyrighted media and NASA logos)."
        ),
    )
    enable_stock_video_fallback = models.BooleanField(
        default=False,
        help_text="Optional opt-in: allow licensed portrait stock video footage fallback for Reels.",
    )
    enable_illustrative_photo_fallback = models.BooleanField(
        default=False,
        help_text=(
            "Optional opt-in: allow relevant licensed stock photos labeled as illustrative visuals "
            "in Tamil when no verified actual event photo is available."
        ),
    )
    enable_ai_illustration_fallback = models.BooleanField(
        default=False,
        help_text=(
            "Optional opt-in: generate original AI editorial illustrations labeled as AI illustrative "
            "visuals in Tamil when configured and no licensed photo/video is available."
        ),
    )
    enable_text_only_fallback = models.BooleanField(
        default=False,
        help_text=(
            "Explicit opt-in (default OFF): allow automatic selection to fall back to plain "
            "text-only branded graphics when no licensed visual is available."
        ),
    )
    default_automation_voice_id = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text=(
            "Per-workspace default TTS voice ID for future automated Reels "
            "(e.g., ta-IN-ValluvarNeural or ta-IN-PallaviNeural). "
            "Applies to future Reels only; manual per-video voice selections remain independent."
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
