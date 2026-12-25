from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.workspaces.models import Workspace


class AutomationWorkflow(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="workflows")
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    cron_expression_ist = models.CharField(max_length=64, default="0 6 * * *")
    enabled = models.BooleanField(default=False)
    nodes_json = models.JSONField(default=list)
    edges_json = models.JSONField(default=list)
    last_run_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "np_automation_workflows"


class AutomationExecution(UUIDTimeStampedModel):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="workflow_executions")
    workflow = models.ForeignKey(AutomationWorkflow, on_delete=models.CASCADE, related_name="executions")
    trigger_type = models.CharField(max_length=32, default="schedule")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)

    class Meta:
        db_table = "np_automation_executions"


class AutomationJob(UUIDTimeStampedModel):
    """PostgreSQL-backed job queue claimed by external GitHub Actions workers."""

    class JobType(models.TextChoices):
        COLLECT_NEWS = "collect_news", "Collect news"
        VERIFY_AND_RANK = "verify_and_rank", "Verify and rank"
        RENDER_IMAGE = "render_image", "Render image"
        RENDER_CAROUSEL = "render_carousel", "Render carousel"
        RENDER_VIDEO = "render_video", "Render video"
        PUBLISH_POST = "publish_post", "Publish post"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        LEASED = "leased", "Leased"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="jobs")
    job_type = models.CharField(max_length=24, choices=JobType.choices, db_index=True)
    payload = models.JSONField(default=dict)
    result = models.JSONField(default=dict)
    idempotency_key = models.CharField(max_length=128, unique=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True)
    priority = models.PositiveSmallIntegerField(default=5)
    run_after = models.DateTimeField(db_index=True)
    worker_id = models.CharField(max_length=120, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=3)
    timeout_seconds = models.PositiveIntegerField(default=600)
    last_error = models.TextField(blank=True)

    class Meta:
        db_table = "np_automation_jobs"
        indexes = [models.Index(fields=["status", "job_type", "run_after"])]


class AgentExecution(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="agent_executions")
    execution = models.ForeignKey(AutomationExecution, on_delete=models.CASCADE, null=True, blank=True, related_name="agent_logs")
    agent_name = models.CharField(max_length=80)
    node_id = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, default="completed")
    duration_ms = models.PositiveIntegerField(default=0)
    summary = models.TextField(blank=True)
    metadata = models.JSONField(default=dict)

    class Meta:
        db_table = "np_agent_executions"
