from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.workspaces.models import Workspace


class VoiceConfiguration(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="voice_configs")
    name = models.CharField(max_length=100)
    provider = models.CharField(
        max_length=32,
        choices=[("edge_tts", "Edge TTS (dev/testing)"), ("google_cloud_tts", "Google Cloud TTS")],
        default="edge_tts",
    )
    language = models.CharField(max_length=8, choices=[("en", "English"), ("ta", "Tamil"), ("hi", "Hindi")], default="en")
    voice_id = models.CharField(max_length=120)
    gender = models.CharField(max_length=16, blank=True)
    speed = models.FloatField(default=1.0)
    pitch = models.CharField(max_length=16, default="+0Hz")
    pronunciation_map = models.JSONField(default=dict)

    class Meta:
        db_table = "np_voice_configurations"


class VideoProject(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        PREPARING = "preparing_assets", "Preparing assets"
        GENERATING_VOICE = "generating_voice", "Generating voice"
        GENERATING_SUBTITLES = "generating_subtitles", "Generating subtitles"
        RENDERING = "rendering", "Rendering"
        VALIDATING = "validating", "Validating"
        UPLOADING = "uploading", "Uploading"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="video_projects")
    title = models.CharField(max_length=200)
    video_type = models.CharField(
        max_length=32,
        choices=[
            ("single", "Single headline"),
            ("top_10_recap", "Top 10 daily recap"),
            ("morning_bulletin", "Morning bulletin"),
            ("evening_bulletin", "Evening bulletin"),
            ("breaking", "Breaking news"),
            ("custom", "Custom script"),
        ],
        default="single",
    )
    language = models.CharField(max_length=8, default="en")
    target_duration_seconds = models.PositiveSmallIntegerField(default=30)
    actual_duration_seconds = models.FloatField(null=True, blank=True)
    aspect_ratio = models.CharField(max_length=12, default="9:16")
    fps = models.PositiveSmallIntegerField(default=30)
    bitrate = models.CharField(max_length=16, default="5000k")
    template_id = models.CharField(max_length=64, default="modern_news")
    design_settings = models.JSONField(default=dict, blank=True)
    voice_config = models.ForeignKey(VoiceConfiguration, on_delete=models.SET_NULL, null=True, blank=True)
    source_articles = models.ManyToManyField(NewsArticle, blank=True, related_name="video_projects")
    opening_hook = models.TextField(blank=True)
    narration_script = models.TextField(blank=True)
    subtitles_srt = models.TextField(blank=True)
    output_media = models.ForeignKey(MediaAsset, on_delete=models.SET_NULL, null=True, blank=True, related_name="rendered_videos")
    status = models.CharField(max_length=28, choices=Status.choices, default=Status.QUEUED, db_index=True)
    progress_percent = models.PositiveSmallIntegerField(default=0)
    error_message = models.TextField(blank=True)
    ffprobe_report = models.JSONField(default=dict)

    class Meta:
        db_table = "np_video_projects"


class VideoScene(UUIDTimeStampedModel):
    project = models.ForeignKey(VideoProject, on_delete=models.CASCADE, related_name="scenes")
    source_article = models.ForeignKey(
        NewsArticle,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="video_scenes",
    )
    order_index = models.PositiveSmallIntegerField()
    headline = models.CharField(max_length=200)
    on_screen_text = models.TextField(blank=True)
    narration_text = models.TextField()
    visual_instruction = models.CharField(max_length=255, blank=True)
    media_asset = models.ForeignKey(MediaAsset, on_delete=models.SET_NULL, null=True, blank=True)
    duration_seconds = models.FloatField(default=5.0)
    transition = models.CharField(max_length=32, default="crossfade")
    source_credit = models.CharField(max_length=180, blank=True)

    class Meta:
        db_table = "np_video_scenes"
        ordering = ["order_index"]
