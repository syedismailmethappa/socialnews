from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.workspaces.models import Workspace


class NewsSource(UUIDTimeStampedModel):
    class SourceType(models.TextChoices):
        RSS = "rss", "RSS Feed"
        NEWS_API = "news_api", "NewsAPI"
        GNEWS = "gnews", "GNews API"
        OFFICIAL = "official", "Official Release Feed"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="news_sources")
    name = models.CharField(max_length=140)
    source_type = models.CharField(max_length=20, choices=SourceType.choices, default=SourceType.RSS)
    url = models.URLField(max_length=500)
    category = models.CharField(max_length=64, default="india")
    region = models.CharField(max_length=64, default="India")
    language = models.CharField(max_length=8, default="en")
    reliability_tier = models.PositiveSmallIntegerField(default=2, help_text="1=Highest official/tier-1, 3=General")
    enabled = models.BooleanField(default=True)
    license_note = models.CharField(max_length=255, blank=True)
    last_fetched_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    total_articles_collected = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "np_news_sources"
        indexes = [models.Index(fields=["workspace", "enabled", "category"])]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "url"], name="uniq_workspace_source_url"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.language})"
