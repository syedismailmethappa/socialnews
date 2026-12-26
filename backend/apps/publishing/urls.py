import hashlib
from django.conf import settings
from django.db import IntegrityError
from django.urls import include, path
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from apps.instagram.client import (
    InstagramAPIError,
    execute_scheduled_publish,
    is_live_publish_env_allowed,
    preflight_scheduled_publish,
    reconcile_scheduled_post,
    sanitize_meta_error,
)
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .models import ContentDraft, PublishedPost, ScheduledPost

_CONFLICT_ERROR_CLASSES = {
    "dry_run",
    "auth_gate",
    "paused",
    "already_published",
    "locked",
    "reconciliation_required",
    "expired_token",
}


class ConflictAPIError(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Request conflicts with the current publishing state."
    default_code = "conflict"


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
        read_only_fields = (
            "id",
            "idempotency_key",
            "ig_container_id",
            "container_status",
            "publish_started_at",
            "reconciliation_required",
            "locked_at",
            "locked_by",
            "retry_count",
            "created_at",
            "updated_at",
        )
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
        try:
            serializer.save(workspace=workspace, idempotency_key=idem_key)
        except IntegrityError as exc:
            raise ConflictAPIError("An active schedule already exists for this draft and Instagram account.") from exc

    def perform_update(self, serializer):
        serializer.save(workspace=serializer.instance.workspace)

    @action(detail=True, methods=["get"])
    def preflight(self, request, pk=None):
        """Read-only readiness check for one scheduled post (never calls Meta mutations or returns secrets)."""
        scheduled = self.get_object()
        raw_dry = request.query_params.get("dry_run")
        if raw_dry is None:
            payload_dry_run = None
        else:
            payload_dry_run = str(raw_dry).strip().lower() not in {"0", "false", "no", "off"}
        live_auth = str(request.query_params.get("live_publish_authorized", "")).strip().lower() in {"1", "true", "yes", "on"}
        report = preflight_scheduled_publish(
            scheduled,
            payload_dry_run=payload_dry_run,
            live_publish_authorized=live_auth,
            require_explicit_approval=True,
        )
        return Response(report)

    @action(detail=True, methods=["post"])
    def reconcile(self, request, pk=None):
        """Reconcile container and recent Meta media status without ever calling media_publish."""
        scheduled = self.get_object()
        try:
            result = reconcile_scheduled_post(scheduled)
            return Response(result)
        except InstagramAPIError as exc:
            http_status = status.HTTP_409_CONFLICT if exc.error_class in _CONFLICT_ERROR_CLASSES else status.HTTP_502_BAD_GATEWAY
            return Response(
                {"detail": sanitize_meta_error(exc), "error_class": exc.error_class or "reconcile_error"},
                status=http_status,
            )
        except Exception as exc:
            return Response({"detail": sanitize_meta_error(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        scheduled = self.get_object()
        req_dry_run = request.data.get("dry_run", None)
        env_dry_run = bool(getattr(settings, "DRY_RUN", True))

        if env_dry_run:
            if req_dry_run is False:
                return Response(
                    {
                        "detail": "Environment DRY_RUN is enabled and cannot be overridden by a request payload.",
                        "dry_run": True,
                        "error_class": "dry_run",
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            return Response(
                {
                    "dry_run": True,
                    "skipped_publish": True,
                    "scheduled_post_id": str(scheduled.id),
                    "reason": "Environment DRY_RUN is enabled; no live Instagram publish attempted.",
                }
            )

        if req_dry_run is True:
            return Response(
                {
                    "dry_run": True,
                    "skipped_publish": True,
                    "scheduled_post_id": str(scheduled.id),
                    "reason": "Request dry_run is true; no live Instagram publish attempted.",
                }
            )
        if req_dry_run is not False:
            return Response(
                {
                    "detail": "Live publishing requires explicit dry_run=false in the request body.",
                    "error_class": "dry_run",
                },
                status=status.HTTP_409_CONFLICT,
            )
        if not is_live_publish_env_allowed():
            return Response(
                {
                    "detail": "Live publishing requires ALLOW_LIVE_PUBLISHING=true and DRY_RUN=false in backend environment.",
                    "error_class": "auth_gate",
                },
                status=status.HTTP_409_CONFLICT,
            )
        if request.data.get("live_publish_authorized") is not True:
            return Response(
                {
                    "detail": "Live publishing requires explicit live_publish_authorized=true.",
                    "error_class": "auth_gate",
                },
                status=status.HTTP_409_CONFLICT,
            )
        if scheduled.workspace.automation_paused:
            return Response({"detail": "Automation is paused. Resume before publishing."}, status=status.HTTP_409_CONFLICT)

        try:
            published = execute_scheduled_publish(
                scheduled,
                worker_id=f"api:{request.user.id}",
                dry_run=False,
                live_publish_authorized=True,
                require_explicit_approval=True,
            )
            return Response(PublishedPostSerializer(published).data)
        except InstagramAPIError as exc:
            http_status = status.HTTP_409_CONFLICT if exc.error_class in _CONFLICT_ERROR_CLASSES else status.HTTP_502_BAD_GATEWAY
            return Response(
                {
                    "detail": sanitize_meta_error(exc),
                    "error_class": exc.error_class or "publish_error",
                    "recoverable": exc.recoverable,
                },
                status=http_status,
            )
        except Exception as exc:
            return Response({"detail": sanitize_meta_error(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        scheduled = self.get_object()
        if scheduled.reconciliation_required:
            return Response(
                {
                    "detail": "Previous publish attempt has uncertain status. Run reconcile before retrying to prevent duplicate posts.",
                    "error_class": "reconciliation_required",
                },
                status=status.HTTP_409_CONFLICT,
            )
        if PublishedPost.objects.filter(draft=scheduled.draft).exists():
            return Response(
                {
                    "detail": "Draft has already been published.",
                    "error_class": "already_published",
                },
                status=status.HTTP_409_CONFLICT,
            )
        if scheduled.status != "failed":
            return Response({"detail": "Only failed posts can be retried."}, status=status.HTTP_400_BAD_REQUEST)
        scheduled.status = "scheduled"
        scheduled.scheduled_for = timezone.now()
        scheduled.locked_at = None
        scheduled.locked_by = ""
        scheduled.save(update_fields=["status", "scheduled_for", "locked_at", "locked_by", "updated_at"])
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
