from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.workspaces.models import Workspace


class ContentDraft(UUIDTimeStampedModel):
    class PostType(models.TextChoices):
        IMAGE = "image", "Single Image"
        CAROUSEL = "carousel", "Carousel"
        REEL = "reel", "Reel"
        STORY = "story", "Story"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AWAITING_REVIEW = "awaiting_review", "Awaiting review"
        APPROVED = "approved", "Approved"
        SCHEDULED = "scheduled", "Scheduled"
        PROCESSING = "processing", "Processing"
        PUBLISHED = "published", "Published"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="drafts")
    title = models.CharField(max_length=200)
    post_type = models.CharField(max_length=16, choices=PostType.choices, default=PostType.IMAGE)
    language = models.CharField(max_length=8, default="en")
    caption = models.TextField()
    hashtags = models.JSONField(default=list)
    source_attribution = models.CharField(max_length=255, blank=True)
    articles = models.ManyToManyField(NewsArticle, blank=True, related_name="drafts")
    media_assets = models.ManyToManyField(MediaAsset, blank=True, related_name="drafts")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT, db_index=True)
    approved_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "np_content_drafts"


class ScheduledPost(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="scheduled_posts")
    draft = models.ForeignKey(ContentDraft, on_delete=models.CASCADE, related_name="schedules")
    instagram_account = models.ForeignKey(InstagramAccount, on_delete=models.PROTECT, related_name="scheduled_posts")
    scheduled_for = models.DateTimeField(db_index=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    status = models.CharField(max_length=24, choices=ContentDraft.Status.choices, default=ContentDraft.Status.SCHEDULED)
    ig_container_id = models.CharField(max_length=100, blank=True, db_index=True)
    container_status = models.CharField(max_length=32, blank=True)
    publish_started_at = models.DateTimeField(null=True, blank=True)
    reconciliation_required = models.BooleanField(default=False, db_index=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.CharField(max_length=120, blank=True)
    retry_count = models.PositiveSmallIntegerField(default=0)
    max_retries = models.PositiveSmallIntegerField(default=3)
    last_error = models.TextField(blank=True)
    actual_published_at = models.DateTimeField(null=True, blank=True)
    publish_delay_seconds = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = "np_scheduled_posts"
        indexes = [models.Index(fields=["status", "scheduled_for"])]
        constraints = [
            models.UniqueConstraint(
                condition=models.Q(status__in=["scheduled", "processing", "published"]),
                fields=["workspace", "draft", "instagram_account"],
                name="uniq_active_schedule_per_draft_account",
            ),
        ]


class PublishedPost(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="published_posts")
    draft = models.ForeignKey(ContentDraft, on_delete=models.SET_NULL, null=True, related_name="published_records")
    instagram_account = models.ForeignKey(InstagramAccount, on_delete=models.PROTECT, related_name="published_posts")
    post_type = models.CharField(max_length=16, choices=ContentDraft.PostType.choices)
    ig_media_id = models.CharField(max_length=100, unique=True)
    ig_container_id = models.CharField(max_length=100, blank=True)
    permalink = models.URLField(max_length=500, blank=True)
    published_at = models.DateTimeField(db_index=True)
    reconciled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "np_published_posts"
        constraints = [
            models.UniqueConstraint(
                condition=models.Q(draft__isnull=False),
                fields=["draft"],
                name="uniq_published_post_per_draft",
            ),
            models.UniqueConstraint(
                condition=~models.Q(ig_container_id=""),
                fields=["instagram_account", "ig_container_id"],
                name="uniq_published_account_container",
            ),
        ]


class PublishingAttempt(UUIDTimeStampedModel):
    scheduled_post = models.ForeignKey(ScheduledPost, on_delete=models.CASCADE, related_name="attempts")
    attempt_number = models.PositiveSmallIntegerField()
    container_id = models.CharField(max_length=100, blank=True)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    error_class = models.CharField(max_length=64, blank=True)
    error_message = models.TextField(blank=True)
    succeeded = models.BooleanField(default=False)

    class Meta:
        db_table = "np_publishing_attempts"


class DailyReelSlot(UUIDTimeStampedModel):
    class Batch(models.TextChoices):
        MORNING = "morning", "Morning batch"
        EVENING = "evening", "Evening batch"
        ROLLING = "rolling", "Rolling 24/7 cycle"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PREPARING = "preparing", "Preparing"
        RENDERING = "rendering", "Rendering"
        AWAITING_REVIEW = "awaiting_review", "Awaiting review"
        READY = "ready", "Ready to publish"
        CONTAINER_READY = "container_ready", "IG container ready"
        PUBLISHING = "publishing", "Publishing"
        PUBLISHED = "published", "Published"
        SKIPPED = "skipped", "Skipped"
        FAILED = "failed", "Failed"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="daily_reel_slots")
    slot_date_ist = models.DateField(db_index=True)
    batch = models.CharField(max_length=16, choices=Batch.choices, db_index=True)
    post_type = models.CharField(
        max_length=16,
        choices=ContentDraft.PostType.choices,
        default=ContentDraft.PostType.REEL,
        db_index=True,
    )
    cycle_index = models.PositiveSmallIntegerField(default=1, db_index=True)
    cycle_start_utc = models.DateTimeField(null=True, blank=True, db_index=True)
    slot_index = models.PositiveSmallIntegerField()
    slot_time_ist = models.CharField(max_length=5)
    scheduled_for = models.DateTimeField(db_index=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING, db_index=True)
    article = models.ForeignKey(
        NewsArticle,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="daily_reel_slots",
    )
    video_project = models.ForeignKey(
        "videos.VideoProject",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="daily_reel_slots",
    )
    draft = models.ForeignKey(
        ContentDraft,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="daily_reel_slots",
    )
    scheduled_post = models.ForeignKey(
        ScheduledPost,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="daily_reel_slots",
    )
    skip_or_error_reason = models.TextField(blank=True)
    actual_published_at = models.DateTimeField(null=True, blank=True)
    publish_delay_seconds = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = "np_daily_reel_slots"
        ordering = ["slot_date_ist", "slot_index"]
        indexes = [
            models.Index(
                fields=["workspace", "slot_date_ist", "status"],
                name="np_daily_re_workspa_f2a8c3_idx",
            ),
            models.Index(
                fields=["status", "scheduled_for"],
                name="np_daily_re_status_4d9e1b_idx",
            ),
            models.Index(
                fields=["workspace", "slot_date_ist", "cycle_index"],
                name="np_daily_re_workspa_cycle_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "slot_date_ist", "slot_time_ist", "post_type"],
                name="uniq_daily_reel_slot_time",
            ),
            models.UniqueConstraint(
                condition=models.Q(article__isnull=False) & ~models.Q(status="skipped"),
                fields=["workspace", "slot_date_ist", "article"],
                name="uniq_daily_reel_slot_article",
            ),
        ]
