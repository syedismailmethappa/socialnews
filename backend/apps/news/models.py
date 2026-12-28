from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace


class NewsArticle(UUIDTimeStampedModel):
    class VerificationStatus(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        SINGLE_SOURCE = "single_source", "Single source"
        MULTIPLE_SOURCES = "multiple_sources", "Multiple sources"
        CONFLICTING = "conflicting_reports", "Conflicting reports"
        NEEDS_REVIEW = "needs_human_review", "Needs human review"
        APPROVED = "approved", "Approved"

    class EditorialStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        FLAGGED = "flagged", "Flagged"

    class ImageRightsStatus(models.TextChoices):
        MISSING = "missing", "Missing photo"
        RIGHTS_PENDING = "rights_pending", "Rights pending review"
        APPROVED = "approved", "Rights approved"
        TEXT_ONLY_APPROVED = "text_only_approved", "Text-only approved"
        REJECTED = "rejected", "Rights rejected"

    class VisualType(models.TextChoices):
        ACTUAL = "actual", "Actual news photograph"
        ILLUSTRATIVE = "illustrative", "Illustrative stock photograph"
        STOCK_VIDEO = "stock_video", "Illustrative stock video footage"
        AI_ILLUSTRATION = "ai_illustration", "AI-generated illustration"
        TEXT_ONLY = "text_only", "Text-only graphic"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="articles")
    primary_source = models.ForeignKey(NewsSource, on_delete=models.SET_NULL, null=True, related_name="articles")
    title = models.CharField(max_length=320)
    canonical_url = models.URLField(max_length=2048)
    content_hash = models.CharField(max_length=64, db_index=True)
    publisher_name = models.CharField(max_length=160)
    excerpt = models.TextField(blank=True)
    category = models.CharField(max_length=64, db_index=True)
    region = models.CharField(max_length=64, default="India")
    language = models.CharField(max_length=8, default="en")
    published_at = models.DateTimeField(db_index=True)
    image_url = models.URLField(max_length=600, blank=True)
    image_license = models.CharField(max_length=160, blank=True)
    image_source = models.CharField(max_length=64, blank=True)
    image_credit = models.CharField(max_length=180, blank=True)
    image_license_type = models.CharField(max_length=64, blank=True)
    image_license_url = models.URLField(max_length=500, blank=True)
    image_source_page_url = models.URLField(max_length=700, blank=True)
    image_permission_evidence = models.TextField(blank=True)
    image_verification_evidence = models.JSONField(default=dict, blank=True)
    image_auto_approved = models.BooleanField(default=False)
    image_visual_type = models.CharField(
        max_length=24,
        choices=VisualType.choices,
        default=VisualType.ACTUAL,
    )
    image_media_type = models.CharField(max_length=16, default="image")
    image_download_tracking_url = models.URLField(max_length=700, blank=True)
    image_attribution_url = models.URLField(max_length=700, blank=True)
    image_search_metadata = models.JSONField(default=dict, blank=True)
    image_rights_status = models.CharField(
        max_length=24,
        choices=ImageRightsStatus.choices,
        blank=True,
        db_index=True,
    )
    image_rights_note = models.TextField(blank=True)
    image_rights_approved_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_article_image_rights",
    )
    image_rights_approved_at = models.DateTimeField(null=True, blank=True)
    text_only_approved = models.BooleanField(default=False)
    text_only_approved_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_text_only_articles",
    )
    text_only_approved_at = models.DateTimeField(null=True, blank=True)
    text_only_reason = models.TextField(blank=True)
    image_updated_at = models.DateTimeField(null=True, blank=True)
    aggregator_url = models.URLField(max_length=600, blank=True)
    image_status = models.CharField(max_length=32, blank=True, db_index=True)
    image_error = models.CharField(max_length=300, blank=True)
    is_duplicate = models.BooleanField(default=False)
    duplicate_of = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True)
    verification_status = models.CharField(
        max_length=24,
        choices=VerificationStatus.choices,
        default=VerificationStatus.UNVERIFIED,
        db_index=True,
    )
    editorial_status = models.CharField(
        max_length=16,
        choices=EditorialStatus.choices,
        default=EditorialStatus.PENDING,
        db_index=True,
    )
    is_sensitive = models.BooleanField(default=False)
    rank_score = models.FloatField(default=0.0)
    correction_note = models.TextField(blank=True)

    class Meta:
        db_table = "np_news_articles"
        indexes = [
            models.Index(fields=["workspace", "published_at"]),
            models.Index(fields=["workspace", "verification_status", "editorial_status"]),
        ]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "canonical_url"], name="uniq_workspace_article_url"),
        ]


class NewsArticleSource(UUIDTimeStampedModel):
    article = models.ForeignKey(NewsArticle, on_delete=models.CASCADE, related_name="corroborating_sources")
    source = models.ForeignKey(NewsSource, on_delete=models.SET_NULL, null=True, blank=True)
    url = models.URLField(max_length=2048)
    publisher_name = models.CharField(max_length=160)
    headline = models.CharField(max_length=320)
    published_at = models.DateTimeField()
    supports_primary_claim = models.BooleanField(default=True)

    class Meta:
        db_table = "np_news_article_sources"


class NewsVerification(UUIDTimeStampedModel):
    article = models.OneToOneField(NewsArticle, on_delete=models.CASCADE, related_name="verification")
    status = models.CharField(max_length=24, choices=NewsArticle.VerificationStatus.choices)
    independent_source_count = models.PositiveSmallIntegerField(default=1)
    conflicting_claims = models.JSONField(default=list)
    supporting_urls = models.JSONField(default=list)
    outdated_flag = models.BooleanField(default=False)
    misleading_headline_flag = models.BooleanField(default=False)
    sensitive_topic_reasons = models.JSONField(default=list)
    reviewer_note = models.TextField(blank=True)
    verified_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "np_news_verifications"


class NewsSummary(UUIDTimeStampedModel):
    article = models.ForeignKey(NewsArticle, on_delete=models.CASCADE, related_name="summaries")
    language = models.CharField(max_length=8, choices=[("en", "English"), ("ta", "Tamil"), ("hi", "Hindi")])
    headline = models.CharField(max_length=200)
    summary = models.TextField()
    instagram_description = models.TextField(blank=True)
    key_facts = models.JSONField(default=list)
    caption = models.TextField(blank=True)
    hashtags = models.JSONField(default=list)
    source_urls = models.JSONField(default=list)
    requires_review = models.BooleanField(default=False)
    ai_model = models.CharField(max_length=80, blank=True)

    class Meta:
        db_table = "np_news_summaries"
        constraints = [
            models.UniqueConstraint(fields=["article", "language"], name="uniq_article_summary_lang"),
        ]


class DailyNewsSelection(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="daily_selections")
    selection_date = models.DateField(db_index=True)
    article = models.ForeignKey(NewsArticle, on_delete=models.CASCADE)
    rank = models.PositiveSmallIntegerField()
    rationale = models.TextField(blank=True)

    class Meta:
        db_table = "np_daily_news_selections"
        ordering = ["rank"]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "selection_date", "rank"], name="uniq_daily_selection_rank"),
            models.UniqueConstraint(fields=["workspace", "selection_date", "article"], name="uniq_daily_selection_article"),
        ]
