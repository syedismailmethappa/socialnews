from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.workspaces.models import Workspace


class Notification(UUIDTimeStampedModel):
    class Severity(models.TextChoices):
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"
        SUCCESS = "success", "Success"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="notifications")
    event_type = models.CharField(max_length=64, db_index=True)
    title = models.CharField(max_length=180)
    message = models.TextField()
    severity = models.CharField(max_length=16, choices=Severity.choices, default=Severity.INFO)
    is_read = models.BooleanField(default=False)
    action_url = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "np_notifications"
        ordering = ["-created_at"]
