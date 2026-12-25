from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.workspaces.models import Workspace


class AIUsageLog(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="ai_usage_logs")
    provider = models.CharField(max_length=32, default="gemini")
    model = models.CharField(max_length=80)
    agent_name = models.CharField(max_length=80)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    total_tokens = models.PositiveIntegerField(default=0)
    estimated_cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    succeeded = models.BooleanField(default=True)
    error_message = models.TextField(blank=True)

    class Meta:
        db_table = "np_ai_usage_logs"
        indexes = [models.Index(fields=["workspace", "created_at"])]
