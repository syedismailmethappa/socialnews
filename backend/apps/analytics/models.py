from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.instagram.models import InstagramAccount
from apps.publishing.models import PublishedPost
from apps.workspaces.models import Workspace


class AnalyticsSnapshot(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="analytics_snapshots")
    instagram_account = models.ForeignKey(InstagramAccount, on_delete=models.CASCADE, null=True, blank=True)
    published_post = models.ForeignKey(PublishedPost, on_delete=models.CASCADE, null=True, blank=True)
    snapshot_date = models.DateField(db_index=True)
    reach = models.PositiveIntegerField(null=True, blank=True)
    views = models.PositiveIntegerField(null=True, blank=True)
    likes = models.PositiveIntegerField(null=True, blank=True)
    comments = models.PositiveIntegerField(null=True, blank=True)
    shares = models.PositiveIntegerField(null=True, blank=True)
    saves = models.PositiveIntegerField(null=True, blank=True)
    followers_count = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = "np_analytics_snapshots"


class AuditLog(UUIDTimeStampedModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="audit_logs", null=True, blank=True)
    actor = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=120)
    target_type = models.CharField(max_length=80, blank=True)
    target_id = models.CharField(max_length=100, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    details = models.JSONField(default=dict)

    class Meta:
        db_table = "np_audit_logs"
        indexes = [models.Index(fields=["workspace", "created_at"])]
