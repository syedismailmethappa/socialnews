import hashlib
from django.urls import include, path
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from apps.instagram.client import execute_scheduled_publish
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .models import ContentDraft, PublishedPost, ScheduledPost


class ContentDraftSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContentDraft
        fields = "__all__"
        read_only_fields = ("id", "approved_by", "approved_at", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}


class ScheduledPostSerializer(serializers.ModelSerializer):
    draft_title = serializers.CharField(source="draft.title", read_only=True)
    post_type = serializers.CharField(source="draft.post_type", read_only=True)
    language = serializers.CharField(source="draft.language", read_only=True)
    caption = serializers.CharField(source="draft.caption", read_only=True)
    hashtags = serializers.JSONField(source="draft.hashtags", read_only=True)
    account_handle = serializers.CharField(source="instagram_account.username", read_only=True)

    class Meta:
        model = ScheduledPost
        fields = "__all__"
        read_only_fields = ("id", "idempotency_key", "locked_at", "locked_by", "retry_count", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}


class PublishedPostSerializer(serializers.ModelSerializer):
    class Meta:
        model = PublishedPost
        fields = "__all__"


class ContentDraftViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = ContentDraftSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(ContentDraft.objects.all()).order_by("-created_at")

    def perform_update(self, serializer):
        serializer.save(workspace=serializer.instance.workspace)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        draft = self.get_object()
        draft.status = ContentDraft.Status.APPROVED
        draft.approved_by = request.user
        draft.approved_at = timezone.now()
        draft.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
        return Response(ContentDraftSerializer(draft).data)


class ScheduledPostViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = ScheduledPostSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(ScheduledPost.objects.select_related("draft", "instagram_account")).order_by("scheduled_for")

    def perform_create(self, serializer):
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        draft = serializer.validated_data["draft"]
        account = serializer.validated_data["instagram_account"]
        if draft.workspace_id != workspace.id or account.workspace_id != workspace.id:
            raise serializers.ValidationError({"detail": "Draft and Instagram account must belong to the active workspace."})
        when = serializer.validated_data["scheduled_for"].isoformat()
        idem_key = hashlib.sha256(f"{draft.id}:{when}".encode("utf-8")).hexdigest()
        serializer.save(workspace=workspace, idempotency_key=idem_key)

    def perform_update(self, serializer):
        serializer.save(workspace=serializer.instance.workspace)


    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        scheduled = self.get_object()
        if scheduled.workspace.automation_paused:
            return Response({"detail": "Automation is paused. Resume before publishing."}, status=status.HTTP_409_CONFLICT)
        try:
            published = execute_scheduled_publish(scheduled)
            return Response(PublishedPostSerializer(published).data)
        except Exception as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        scheduled = self.get_object()
        if scheduled.status != "failed":
            return Response({"detail": "Only failed posts can be retried."}, status=status.HTTP_400_BAD_REQUEST)
        scheduled.status = "scheduled"
        scheduled.scheduled_for = timezone.now()
        scheduled.save(update_fields=["status", "scheduled_for", "updated_at"])
        return Response(ScheduledPostSerializer(scheduled).data)


class PublishedPostViewSet(WorkspaceScopedQuerySetMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = PublishedPostSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get_queryset(self):
        return self.filter_by_workspace(PublishedPost.objects.all()).order_by("-published_at")


router = DefaultRouter()
router.register(r"drafts", ContentDraftViewSet, basename="draft")
router.register(r"schedule", ScheduledPostViewSet, basename="scheduled-post")
router.register(r"history", PublishedPostViewSet, basename="published-post")
urlpatterns = [path("", include(router.urls))]
