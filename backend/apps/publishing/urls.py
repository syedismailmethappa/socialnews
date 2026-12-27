import hashlib
import uuid
from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import include, path
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from rest_framework.views import APIView
from apps.automation.models import AutomationJob
from apps.instagram.client import (
    InstagramAPIError,
    execute_scheduled_publish,
    is_live_publish_env_allowed,
    preflight_scheduled_publish,
    reconcile_scheduled_post,
    sanitize_meta_error,
)
from apps.instagram.models import InstagramAccount
from apps.news.rights import get_article_effective_rights_status, get_article_rights_label
from apps.workspaces.models import Workspace, WorkspaceMember
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .daily_reels import get_daily_reel_dashboard, prepare_daily_batch_reels, sync_slot_after_cancel
from .models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from .scheduler import ensure_publish_job_for_scheduled_post

_CONFLICT_ERROR_CLASSES = {
    "dry_run",
    "auth_gate",
    "paused",
    "already_published",
    "locked",
    "reconciliation_required",
    "expired_token",
}

_ACTIVE_SCHEDULE_STATUSES = {
    ContentDraft.Status.SCHEDULED,
    ContentDraft.Status.PROCESSING,
}


class ConflictAPIError(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Request conflicts with the current publishing state."
    default_code = "conflict"


def _serialize_media_items(draft: ContentDraft) -> list[dict]:
    items = []
    for asset in draft.media_assets.all():
        items.append(
            {
                "id": str(asset.id),
                "title": asset.title,
                "asset_type": asset.asset_type,
                "url": asset.url,
                "mime_type": asset.mime_type,
                "width": asset.width,
                "height": asset.height,
                "duration_seconds": asset.duration_seconds,
                "license_name": asset.license_name,
                "attribution_text": asset.attribution_text,
            }
        )
    return items


def _serialize_article_items(draft: ContentDraft) -> list[dict]:
    items = []
    for article in draft.articles.all():
        items.append(
            {
                "id": str(article.id),
                "title": article.title,
                "publisher_name": article.publisher_name,
                "category": article.category,
                "verification_status": article.verification_status,
                "is_sensitive": bool(article.is_sensitive),
                "image_rights_status": get_article_effective_rights_status(article),
                "image_rights_label": get_article_rights_label(article),
                "image_credit": getattr(article, "image_credit", "") or "",
                "text_only_approved": bool(getattr(article, "text_only_approved", False)),
            }
        )
    return items


def _find_duplicate_article_warnings(draft: ContentDraft) -> list[dict]:
    """Identify other active or published drafts in the same workspace that reuse the same article."""
    article_map = {a.id: a for a in draft.articles.all()}
    if not article_map:
        return []
    overlapping = (
        ContentDraft.objects.filter(
            workspace_id=draft.workspace_id,
            articles__id__in=list(article_map.keys()),
            status__in=[
                ContentDraft.Status.APPROVED,
                ContentDraft.Status.SCHEDULED,
                ContentDraft.Status.PROCESSING,
                ContentDraft.Status.PUBLISHED,
            ],
        )
        .exclude(id=draft.id)
        .prefetch_related("articles", "published_records")
        .distinct()
    )
    warnings: list[dict] = []
    for other in overlapping:
        other_pub = next(iter(other.published_records.all()), None)
        for art in other.articles.all():
            if art.id in article_map:
                warnings.append(
                    {
                        "article_id": str(art.id),
                        "title": art.title,
                        "other_draft_id": str(other.id),
                        "other_draft_title": other.title,
                        "other_status": other.status,
                        "permalink": other_pub.permalink if other_pub else "",
                    }
                )
    return warnings


def _serialize_published_record(draft: ContentDraft) -> dict | None:
    records = list(draft.published_records.all())
    if not records:
        return None
    records.sort(key=lambda r: r.published_at, reverse=True)
    pub = records[0]
    account_handle = ""
    try:
        account_handle = f"@{pub.instagram_account.username.lstrip('@')}" if pub.instagram_account_id else ""
    except Exception:
        account_handle = ""
    return {
        "id": str(pub.id),
        "ig_media_id": pub.ig_media_id,
        "ig_container_id": pub.ig_container_id,
        "permalink": pub.permalink,
        "published_at": pub.published_at.isoformat() if pub.published_at else None,
        "reconciled_at": pub.reconciled_at.isoformat() if pub.reconciled_at else None,
        "account_handle": account_handle,
    }


def _restore_draft_status_after_cancel(draft: ContentDraft) -> None:
    if PublishedPost.objects.filter(draft=draft).exists():
        return
    if draft.status != ContentDraft.Status.SCHEDULED:
        return
    has_other_active = ScheduledPost.objects.filter(
        draft=draft,
        status__in=list(_ACTIVE_SCHEDULE_STATUSES),
    ).exists()
    if has_other_active:
        return
    if draft.approved_at is not None:
        draft.status = ContentDraft.Status.APPROVED
    else:
        draft.status = ContentDraft.Status.AWAITING_REVIEW
    draft.save(update_fields=["status", "updated_at"])


def _parse_optional_bool(raw: object) -> bool | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        return raw
    val = str(raw).strip().lower()
    if val in {"0", "false", "no", "off"}:
        return False
    if val in {"1", "true", "yes", "on"}:
        return True
    return None


class ContentDraftSerializer(serializers.ModelSerializer):
    approved_by_email = serializers.SerializerMethodField()
    media_items = serializers.SerializerMethodField()
    article_items = serializers.SerializerMethodField()
    active_schedule = serializers.SerializerMethodField()
    published_record = serializers.SerializerMethodField()
    duplicate_article_warnings = serializers.SerializerMethodField()

    class Meta:
        model = ContentDraft
        fields = "__all__"
        read_only_fields = ("id", "approved_by", "approved_at", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}

    def get_approved_by_email(self, obj: ContentDraft) -> str:
        return obj.approved_by.email if obj.approved_by_id and obj.approved_by else ""

    def get_media_items(self, obj: ContentDraft) -> list[dict]:
        return _serialize_media_items(obj)

    def get_article_items(self, obj: ContentDraft) -> list[dict]:
        return _serialize_article_items(obj)

    def get_active_schedule(self, obj: ContentDraft) -> dict | None:
        schedules = list(obj.schedules.all())
        if not schedules:
            return None
        priority = {
            ContentDraft.Status.PROCESSING: 0,
            ContentDraft.Status.SCHEDULED: 1,
            ContentDraft.Status.PUBLISHED: 2,
            ContentDraft.Status.FAILED: 3,
            ContentDraft.Status.CANCELLED: 4,
        }
        schedules.sort(key=lambda s: (priority.get(s.status, 9), -(s.created_at.timestamp() if s.created_at else 0)))
        top = schedules[0]
        return {
            "id": str(top.id),
            "status": top.status,
            "scheduled_for": top.scheduled_for.isoformat() if top.scheduled_for else None,
            "instagram_account": str(top.instagram_account_id),
            "account_handle": f"@{top.instagram_account.username.lstrip('@')}" if top.instagram_account_id else "",
            "last_error": top.last_error or "",
            "reconciliation_required": bool(top.reconciliation_required),
            "ig_container_id": top.ig_container_id or "",
            "container_status": top.container_status or "",
        }

    def get_published_record(self, obj: ContentDraft) -> dict | None:
        return _serialize_published_record(obj)

    def get_duplicate_article_warnings(self, obj: ContentDraft) -> list[dict]:
        return _find_duplicate_article_warnings(obj)


class ScheduledPostSerializer(serializers.ModelSerializer):
    draft_title = serializers.CharField(source="draft.title", read_only=True)
    draft_status = serializers.CharField(source="draft.status", read_only=True)
    post_type = serializers.CharField(source="draft.post_type", read_only=True)
    language = serializers.CharField(source="draft.language", read_only=True)
    caption = serializers.CharField(source="draft.caption", read_only=True)
    hashtags = serializers.JSONField(source="draft.hashtags", read_only=True)
    source_attribution = serializers.CharField(source="draft.source_attribution", read_only=True)
    approved_at = serializers.DateTimeField(source="draft.approved_at", read_only=True)
    account_handle = serializers.CharField(source="instagram_account.username", read_only=True)
    media_items = serializers.SerializerMethodField()
    media_thumbnail_url = serializers.SerializerMethodField()
    media_type = serializers.SerializerMethodField()
    published_record = serializers.SerializerMethodField()
    permalink = serializers.SerializerMethodField()
    ig_media_id = serializers.SerializerMethodField()
    published_at = serializers.SerializerMethodField()
    duplicate_article_warnings = serializers.SerializerMethodField()

    class Meta:
        model = ScheduledPost
        fields = "__all__"
        # Disable DRF's auto-generated UniqueTogetherValidator for the conditional
        # partial UniqueConstraint (uniq_active_schedule_per_draft_account), which
        # otherwise rejects payloads omitting server-derived `workspace` with HTTP 400
        # and turns duplicate active schedule conflicts into 400 instead of 409.
        # Uniqueness is enforced explicitly in perform_create (HTTP 409) and at the
        # database layer via IntegrityError -> HTTP 409.
        validators = []
        read_only_fields = (
            "id",
            "workspace",
            "idempotency_key",
            "status",
            "ig_container_id",
            "container_status",
            "publish_started_at",
            "reconciliation_required",
            "locked_at",
            "locked_by",
            "retry_count",
            "actual_published_at",
            "publish_delay_seconds",
            "created_at",
            "updated_at",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user and getattr(user, "is_authenticated", False):
            ws_ids = WorkspaceMember.objects.filter(user=user).values_list("workspace_id", flat=True)
            draft_field = self.fields.get("draft")
            if draft_field is not None and getattr(draft_field, "queryset", None) is not None:
                draft_field.queryset = ContentDraft.objects.filter(workspace_id__in=ws_ids)
            account_field = self.fields.get("instagram_account")
            if account_field is not None and getattr(account_field, "queryset", None) is not None:
                account_field.queryset = InstagramAccount.objects.filter(workspace_id__in=ws_ids)

    def get_media_items(self, obj: ScheduledPost) -> list[dict]:
        return _serialize_media_items(obj.draft)

    def get_media_thumbnail_url(self, obj: ScheduledPost) -> str:
        assets = list(obj.draft.media_assets.all())
        return assets[0].url if assets else ""

    def get_media_type(self, obj: ScheduledPost) -> str:
        assets = list(obj.draft.media_assets.all())
        return assets[0].asset_type if assets else ""

    def get_published_record(self, obj: ScheduledPost) -> dict | None:
        return _serialize_published_record(obj.draft)

    def get_permalink(self, obj: ScheduledPost) -> str:
        pub = _serialize_published_record(obj.draft)
        return pub["permalink"] if pub else ""

    def get_ig_media_id(self, obj: ScheduledPost) -> str:
        pub = _serialize_published_record(obj.draft)
        return pub["ig_media_id"] if pub else ""

    def get_published_at(self, obj: ScheduledPost) -> str | None:
        pub = _serialize_published_record(obj.draft)
        return pub["published_at"] if pub else None

    def get_duplicate_article_warnings(self, obj: ScheduledPost) -> list[dict]:
        return _find_duplicate_article_warnings(obj.draft)


class PublishedPostSerializer(serializers.ModelSerializer):
    class Meta:
        model = PublishedPost
        fields = "__all__"


class ContentDraftViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = ContentDraftSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(
            ContentDraft.objects.select_related("approved_by").prefetch_related(
                "media_assets",
                "articles",
                "schedules__instagram_account",
                "published_records__instagram_account",
            )
        ).order_by("-created_at")

    def perform_update(self, serializer):
        instance = serializer.instance
        if instance.status == ContentDraft.Status.PUBLISHED or PublishedPost.objects.filter(draft=instance).exists():
            raise ConflictAPIError("Published drafts cannot be modified.")
        serializer.save(workspace=instance.workspace)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        draft = self.get_object()
        if draft.status == ContentDraft.Status.PUBLISHED or PublishedPost.objects.filter(draft=draft).exists():
            return Response({"detail": "Published drafts cannot be re-approved."}, status=status.HTTP_409_CONFLICT)
        draft.status = ContentDraft.Status.APPROVED
        draft.approved_by = request.user
        draft.approved_at = timezone.now()
        draft.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
        return Response(ContentDraftSerializer(draft).data)

    @action(detail=True, methods=["get"])
    def preflight(self, request, pk=None):
        """Read-only publish readiness check for an approved draft before creating or running a schedule."""
        draft = self.get_object()
        account_id = (request.query_params.get("instagram_account_id") or "").strip()
        account = None
        if account_id:
            account = InstagramAccount.objects.filter(id=account_id, workspace=draft.workspace).first()
            if not account:
                return Response(
                    {"detail": "Instagram account not found in the active workspace."},
                    status=status.HTTP_404_NOT_FOUND,
                )
        existing_sched = (
            ScheduledPost.objects.filter(draft=draft, workspace=draft.workspace)
            .select_related("instagram_account")
            .order_by("-created_at")
            .first()
        )
        if not account:
            if existing_sched:
                account = existing_sched.instagram_account
            else:
                account = (
                    InstagramAccount.objects.filter(workspace=draft.workspace, status=InstagramAccount.Status.CONNECTED)
                    .order_by("-can_publish", "username")
                    .first()
                    or InstagramAccount.objects.filter(workspace=draft.workspace).first()
                )
        if not account:
            return Response(
                {
                    "draft_id": str(draft.id),
                    "ready_for_live_publish": False,
                    "env_dry_run": bool(getattr(settings, "DRY_RUN", True)),
                    "allow_live_publishing_env": bool(getattr(settings, "ALLOW_LIVE_PUBLISHING", False)),
                    "live_publish_authorized": False,
                    "workspace_paused": bool(draft.workspace.automation_paused),
                    "automation_mode": draft.workspace.automation_mode,
                    "explicitly_approved": bool(draft.approved_by_id and draft.approved_at),
                    "account_username": "",
                    "account_login_mode": "",
                    "account_status": "missing",
                    "can_publish": False,
                    "granted_scopes": [],
                    "token_expires_at": None,
                    "post_type": draft.post_type,
                    "media_url_valid": False,
                    "ig_container_id": "",
                    "container_status": "",
                    "reconciliation_required": False,
                    "duplicate_article_warnings": _find_duplicate_article_warnings(draft),
                    "blockers": ["No Instagram account is connected to this workspace."],
                }
            )

        probe = (
            existing_sched
            if existing_sched and existing_sched.instagram_account_id == account.id
            else ScheduledPost(
                workspace=draft.workspace,
                draft=draft,
                instagram_account=account,
                scheduled_for=timezone.now(),
                idempotency_key="preflight-probe",
                status=ContentDraft.Status.SCHEDULED,
            )
        )
        payload_dry_run = _parse_optional_bool(request.query_params.get("dry_run"))
        live_auth = bool(_parse_optional_bool(request.query_params.get("live_publish_authorized")))
        report = preflight_scheduled_publish(
            probe,
            payload_dry_run=payload_dry_run,
            live_publish_authorized=live_auth,
            require_explicit_approval=True,
        )
        report["draft_id"] = str(draft.id)
        if not existing_sched or existing_sched.instagram_account_id != account.id:
            report["scheduled_post_id"] = None
        report["duplicate_article_warnings"] = _find_duplicate_article_warnings(draft)
        return Response(report)


class ScheduledPostViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = ScheduledPostSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(
            ScheduledPost.objects.select_related("draft", "instagram_account").prefetch_related(
                "draft__media_assets",
                "draft__articles",
                "draft__published_records__instagram_account",
            )
        ).order_by("scheduled_for")

    def perform_create(self, serializer):
        workspace = self.resolve_workspace(explicit_workspace=None, require_write_role=True)
        draft = serializer.validated_data["draft"]
        account = serializer.validated_data["instagram_account"]
        if draft.workspace_id != workspace.id or account.workspace_id != workspace.id:
            raise serializers.ValidationError({"detail": "Draft and Instagram account must belong to the active workspace."})
        if PublishedPost.objects.filter(draft=draft).exists() or draft.status == ContentDraft.Status.PUBLISHED:
            raise ConflictAPIError("This draft has already been published and cannot be scheduled again.")
        if draft.status == ContentDraft.Status.CANCELLED:
            raise ConflictAPIError("Cancelled drafts cannot be scheduled.")
        if draft.status in {ContentDraft.Status.DRAFT, ContentDraft.Status.AWAITING_REVIEW} and not draft.approved_at:
            raise ConflictAPIError("Approve this draft before scheduling it for publishing.")
        if ScheduledPost.objects.filter(
            workspace=workspace,
            draft=draft,
            reconciliation_required=True,
        ).exists():
            raise ConflictAPIError("Previous publish attempt has uncertain status. Run reconcile before scheduling again.")
        active_dup = ScheduledPost.objects.filter(
            workspace=workspace,
            draft=draft,
            status__in=list(_ACTIVE_SCHEDULE_STATUSES),
        ).first()
        if active_dup:
            raise ConflictAPIError("This draft already has an active scheduled post. Reschedule or cancel it first.")

        when = serializer.validated_data["scheduled_for"].isoformat()
        idem_key = hashlib.sha256(f"{draft.id}:{account.id}:{when}".encode("utf-8")).hexdigest()
        if ScheduledPost.objects.filter(idempotency_key=idem_key).exists():
            idem_key = hashlib.sha256(f"{draft.id}:{account.id}:{when}:{uuid.uuid4().hex}".encode("utf-8")).hexdigest()
        try:
            with transaction.atomic():
                scheduled = serializer.save(workspace=workspace, idempotency_key=idem_key, status=ContentDraft.Status.SCHEDULED)
                if draft.status != ContentDraft.Status.SCHEDULED:
                    draft.status = ContentDraft.Status.SCHEDULED
                    draft.save(update_fields=["status", "updated_at"])
                ensure_publish_job_for_scheduled_post(scheduled, sync_existing=True)
        except IntegrityError as exc:
            raise ConflictAPIError("An active schedule already exists for this draft and Instagram account.") from exc

    def perform_update(self, serializer):
        instance = serializer.instance
        if instance.status in {ContentDraft.Status.PUBLISHED, ContentDraft.Status.PROCESSING}:
            raise ConflictAPIError(f"Cannot modify a post while its status is '{instance.status}'.")
        if instance.status == ContentDraft.Status.CANCELLED:
            raise ConflictAPIError("Cancelled schedules cannot be modified. Create a new schedule instead.")
        if instance.reconciliation_required:
            raise ConflictAPIError("Reconcile this post before modifying it to avoid losing track of an uncertain publish.")
        new_draft = serializer.validated_data.get("draft", instance.draft)
        if new_draft.id != instance.draft_id or new_draft.workspace_id != instance.workspace_id:
            raise serializers.ValidationError({"draft": "Cannot reassign an existing schedule to a different draft."})
        new_account = serializer.validated_data.get("instagram_account", instance.instagram_account)
        if new_account.workspace_id != instance.workspace_id:
            raise serializers.ValidationError({"detail": "Instagram account must belong to the active workspace."})
        try:
            with transaction.atomic():
                scheduled = serializer.save(workspace=instance.workspace)
                ensure_publish_job_for_scheduled_post(scheduled, sync_existing=True)
        except IntegrityError as exc:
            raise ConflictAPIError("An active schedule already exists for this draft and Instagram account.") from exc

    def perform_destroy(self, instance):
        if instance.status in {ContentDraft.Status.PUBLISHED, ContentDraft.Status.PROCESSING}:
            raise ConflictAPIError(f"Cannot delete a post while its status is '{instance.status}'.")
        if instance.reconciliation_required:
            raise ConflictAPIError("Reconcile this post before removing it to avoid losing track of an uncertain publish.")
        draft = instance.draft
        sync_slot_after_cancel(instance, reason="Scheduled post was deleted.")
        super().perform_destroy(instance)
        _restore_draft_status_after_cancel(draft)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Cancel a scheduled/failed post without deleting audit history, restoring the draft to approved."""
        scheduled = self.get_object()
        if scheduled.status == ContentDraft.Status.PUBLISHED or PublishedPost.objects.filter(draft=scheduled.draft).exists():
            return Response({"detail": "Published posts cannot be cancelled."}, status=status.HTTP_409_CONFLICT)
        if scheduled.status == ContentDraft.Status.PROCESSING:
            return Response({"detail": "Cannot cancel a post that is currently processing."}, status=status.HTTP_409_CONFLICT)
        if scheduled.reconciliation_required:
            return Response(
                {
                    "detail": "Previous publish attempt has uncertain status. Run reconcile before cancelling.",
                    "error_class": "reconciliation_required",
                },
                status=status.HTTP_409_CONFLICT,
            )
        if scheduled.status != ContentDraft.Status.CANCELLED:
            scheduled.status = ContentDraft.Status.CANCELLED
            scheduled.locked_at = None
            scheduled.locked_by = ""
            scheduled.save(update_fields=["status", "locked_at", "locked_by", "updated_at"])
        for job in AutomationJob.objects.filter(
            workspace=scheduled.workspace,
            job_type=AutomationJob.JobType.PUBLISH_POST,
            status=AutomationJob.Status.QUEUED,
        ):
            if str((job.payload or {}).get("scheduled_post_id") or "") == str(scheduled.id):
                job.status = AutomationJob.Status.CANCELLED
                job.save(update_fields=["status", "updated_at"])
        sync_slot_after_cancel(scheduled, reason="Scheduled post was cancelled.")
        _restore_draft_status_after_cancel(scheduled.draft)
        return Response(ScheduledPostSerializer(scheduled).data)

    @action(detail=True, methods=["get"])
    def preflight(self, request, pk=None):
        """Read-only readiness check for one scheduled post (never calls Meta mutations or returns secrets)."""
        scheduled = self.get_object()
        payload_dry_run = _parse_optional_bool(request.query_params.get("dry_run"))
        live_auth = bool(_parse_optional_bool(request.query_params.get("live_publish_authorized")))
        report = preflight_scheduled_publish(
            scheduled,
            payload_dry_run=payload_dry_run,
            live_publish_authorized=live_auth,
            require_explicit_approval=True,
        )
        report["duplicate_article_warnings"] = _find_duplicate_article_warnings(scheduled.draft)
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
                check_schedule_time=False,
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
        if scheduled.draft.status != ContentDraft.Status.SCHEDULED:
            scheduled.draft.status = ContentDraft.Status.SCHEDULED
            scheduled.draft.save(update_fields=["status", "updated_at"])
        ensure_publish_job_for_scheduled_post(scheduled, sync_existing=True)
        existing_job = AutomationJob.objects.filter(idempotency_key=f"pub:{scheduled.id}").first()
        if existing_job and existing_job.status in {AutomationJob.Status.FAILED, AutomationJob.Status.CANCELLED}:
            existing_job.status = AutomationJob.Status.QUEUED
            existing_job.attempts = 0
            existing_job.run_after = scheduled.scheduled_for
            existing_job.last_error = ""
            existing_job.save(update_fields=["status", "attempts", "run_after", "last_error", "updated_at"])
        return Response(ScheduledPostSerializer(scheduled).data)


class PublishedPostViewSet(WorkspaceScopedQuerySetMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = PublishedPostSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get_queryset(self):
        return self.filter_by_workspace(PublishedPost.objects.all()).order_by("-published_at")


class DailyReelDashboardView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get(self, request):
        ws_id = (request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id") or "").strip()
        try:
            ws_uuid = uuid.UUID(ws_id)
        except (TypeError, ValueError):
            return Response({"detail": "Valid X-Workspace-Id header is required."}, status=status.HTTP_400_BAD_REQUEST)
        ws = Workspace.objects.filter(id=ws_uuid, members__user=request.user).first()
        if not ws:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(get_daily_reel_dashboard(ws))


class DailyReelPrepareView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request):
        ws_id = (request.headers.get("X-Workspace-Id") or request.data.get("workspace_id") or "").strip()
        try:
            ws_uuid = uuid.UUID(ws_id)
        except (TypeError, ValueError):
            return Response({"detail": "Valid X-Workspace-Id header is required."}, status=status.HTTP_400_BAD_REQUEST)
        ws = Workspace.objects.filter(id=ws_uuid, members__user=request.user).first()
        if not ws:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        batch = str(request.data.get("batch") or "").strip().lower() or None
        if batch and batch not in {DailyReelSlot.Batch.MORNING, DailyReelSlot.Batch.EVENING, DailyReelSlot.Batch.ROLLING}:
            return Response({"detail": "batch must be 'morning', 'evening', or 'rolling'."}, status=status.HTTP_400_BAD_REQUEST)
        raw_cycle = request.data.get("cycle_index")
        cycle_idx = None
        if raw_cycle not in (None, ""):
            try:
                cycle_idx = max(1, min(12, int(raw_cycle)))
            except (TypeError, ValueError):
                return Response({"detail": "cycle_index must be an integer between 1 and 12."}, status=status.HTTP_400_BAD_REQUEST)
        raw_dry_run = request.data.get("dry_run", True)
        dry_run = raw_dry_run if isinstance(raw_dry_run, bool) else True
        if cycle_idx is not None:
            from .daily_reels import prepare_cycle_content

            summary = prepare_cycle_content(ws, cycle_index=cycle_idx, dry_run=dry_run)
        else:
            summary = prepare_daily_batch_reels(ws, batch=batch, dry_run=dry_run)
        return Response(summary, status=status.HTTP_202_ACCEPTED if summary["prepared_count"] > 0 else status.HTTP_200_OK)


router = DefaultRouter()
router.register(r"drafts", ContentDraftViewSet, basename="draft")
router.register(r"schedule", ScheduledPostViewSet, basename="scheduled-post")
router.register(r"history", PublishedPostViewSet, basename="published-post")
urlpatterns = [
    path("daily-dashboard/", DailyReelDashboardView.as_view(), name="daily-reel-dashboard"),
    path("daily-dashboard/prepare/", DailyReelPrepareView.as_view(), name="daily-reel-prepare"),
    path("", include(router.urls)),
]
