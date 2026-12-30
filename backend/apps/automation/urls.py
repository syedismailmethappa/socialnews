import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import include, path
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from rest_framework.views import APIView
from apps.ai_agents.services import (
    classify_image_rights,
    collect_news_for_source,
    is_direct_publisher_feed_url,
    rank_daily_headlines,
    verify_article,
)
from apps.instagram.client import (
    InstagramAPIError,
    execute_scheduled_publish,
    is_dry_run_enforced,
    is_live_publish_env_allowed,
    sanitize_meta_error,
)
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import DailyNewsSelection, NewsArticle, NewsSummary
from apps.news.rights import (
    check_article_rights_for_publishing,
    clear_video_rerender_flag,
    get_article_effective_rights_status,
    get_visual_label_ta,
    record_invalidated_media_asset,
)
from apps.publishing.daily_reels import get_ist_date
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.publishing.scheduler import (
    format_ist,
    inspect_publish_queue,
    is_scheduled_live_env_allowed,
    sync_due_scheduled_publish_jobs,
    to_utc_iso,
)
from apps.sources.models import NewsSource
from apps.templates.models import ContentTemplate
from apps.videos.broadcast_templates import (
    BROADCAST_TEMPLATE_MAP,
    pick_default_template_id,
    sanitize_design_settings,
)
from apps.videos.models import VideoProject, VideoScene, VoiceConfiguration
from apps.videos.tamil_narration import (
    detect_foreign_scripts,
    format_foreign_script_error,
    validate_tamil_video_bundle,
)
from apps.videos.urls import _project_is_published
from apps.workspaces.models import BrandKit, Workspace
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .models import AutomationExecution, AutomationJob, AutomationWorkflow
from .services import (
    claim_next_job,
    enqueue_daily_pipeline_for_workspace,
    get_queue_readiness,
    is_workspace_rolling_24_7,
    trigger_scheduled_daily_pipelines,
    validate_workflow_dag,
)


def _parse_uuid(value: object) -> uuid.UUID | None:
    """Return a uuid.UUID when value is a valid UUID representation, else None."""
    if value is None or value == "":
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return None


def _parse_uuid_list(values: object) -> list[uuid.UUID]:
    """Filter an iterable down to valid UUID instances without raising ValidationError."""
    if not isinstance(values, (list, tuple, set)):
        return []
    parsed: list[uuid.UUID] = []
    for item in values:
        uid = _parse_uuid(item)
        if uid is not None:
            parsed.append(uid)
    return parsed


def _normalize_broadcast_template_id(value: object) -> str | None:
    """Return the canonical broadcast template key if value matches one of the 6 presets."""
    if not isinstance(value, str):
        return None
    slug = value.strip().lower()
    return slug if slug in BROADCAST_TEMPLATE_MAP else None


class IsInternalWorker(permissions.BasePermission):
    """Constant-time bearer token auth exclusively for GitHub Actions workers."""

    def has_permission(self, request, view):
        expected = settings.WORKER_SERVICE_TOKEN
        if not expected:
            return False
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return False
        supplied = auth_header[7:].strip()
        return hmac.compare_digest(supplied, expected)


class AutomationWorkflowSerializer(serializers.ModelSerializer):
    class Meta:
        model = AutomationWorkflow
        fields = "__all__"
        extra_kwargs = {"workspace": {"required": False}}

    def validate(self, attrs):
        nodes = attrs.get("nodes_json", getattr(self.instance, "nodes_json", []))
        edges = attrs.get("edges_json", getattr(self.instance, "edges_json", []))
        ok, msg = validate_workflow_dag(nodes, edges)
        if not ok:
            raise serializers.ValidationError({"edges_json": msg})
        return attrs


class AutomationExecutionSerializer(serializers.ModelSerializer):
    class Meta:
        model = AutomationExecution
        fields = "__all__"


class AutomationWorkflowViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = AutomationWorkflowSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(AutomationWorkflow.objects.all()).order_by("-created_at")

    def perform_update(self, serializer):
        serializer.save(workspace=serializer.instance.workspace)

    @action(detail=True, methods=["post"])
    def run(self, request, pk=None):
        workflow = self.get_object()
        if workflow.workspace.automation_paused:
            return Response({"detail": "Automation is globally paused."}, status=status.HTTP_409_CONFLICT)
        execution = AutomationExecution.objects.create(
            workspace=workflow.workspace,
            workflow=workflow,
            trigger_type="manual",
            status=AutomationExecution.Status.QUEUED,
        )
        return Response(AutomationExecutionSerializer(execution).data, status=status.HTTP_202_ACCEPTED)


class AutomationExecutionViewSet(WorkspaceScopedQuerySetMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AutomationExecutionSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get_queryset(self):
        return self.filter_by_workspace(AutomationExecution.objects.all()).order_by("-created_at")


class AutomationPauseView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request):
        ws_id = _parse_uuid(request.headers.get("X-Workspace-Id") or request.data.get("workspace_id"))
        ws = Workspace.objects.filter(id=ws_id, members__user=request.user).first() if ws_id else None
        if not ws:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        ws.automation_paused = True
        ws.save(update_fields=["automation_paused", "updated_at"])
        return Response({"automation_paused": True})


class AutomationResumeView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request):
        ws_id = _parse_uuid(request.headers.get("X-Workspace-Id") or request.data.get("workspace_id"))
        ws = Workspace.objects.filter(id=ws_id, members__user=request.user).first() if ws_id else None
        if not ws:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        ws.automation_paused = False
        ws.save(update_fields=["automation_paused", "updated_at"])
        return Response({"automation_paused": False})



class DailyPipelineTriggerView(APIView):
    """Queue a full daily news -> verify/rank -> images -> carousel -> video cycle (supports dry_run)."""

    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request):
        ws_id = _parse_uuid(request.headers.get("X-Workspace-Id") or request.data.get("workspace_id"))
        ws = Workspace.objects.filter(id=ws_id, members__user=request.user).first() if ws_id else None
        if not ws:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        raw_dry_run = request.data.get("dry_run", True)
        requested_dry_run = raw_dry_run if isinstance(raw_dry_run, bool) else None
        if ws.automation_paused and requested_dry_run is False:
            return Response({"detail": "Automation is paused. Resume or use dry_run=true."}, status=status.HTTP_409_CONFLICT)
        language = request.data.get("language")
        job, created, effective_dry_run = enqueue_daily_pipeline_for_workspace(
            ws,
            requested_dry_run=requested_dry_run,
            language=language,
            trigger_source="manual",
        )
        return Response(
            {"job_id": str(job.id), "created": created, "dry_run": effective_dry_run, "status": job.status},
            status=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK,
        )


class WorkerDailyPipelineTriggerView(APIView):
    """Internal worker endpoint to idempotently trigger scheduled 6 AM / 6 PM IST daily news pipelines."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request):
        raw_dry_run = request.data.get("dry_run", True)
        requested_dry_run = raw_dry_run if isinstance(raw_dry_run, bool) else None
        trigger_source = str(request.data.get("trigger_source") or "schedule").strip().lower()
        if trigger_source not in {"schedule", "workflow_dispatch"}:
            return Response(
                {"detail": "trigger_source must be 'schedule' or 'workflow_dispatch'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_ws_ids = request.data.get("workspace_ids")
        workspace_ids: list[str] | None = None
        if raw_ws_ids is not None:
            if not isinstance(raw_ws_ids, list):
                return Response(
                    {"detail": "workspace_ids must be a list of workspace UUID strings."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            workspace_ids = [str(w).strip() for w in raw_ws_ids if str(w).strip()]

        scheduled_for_dt = None
        raw_scheduled_for = request.data.get("scheduled_for")
        if raw_scheduled_for not in (None, ""):
            from django.utils.dateparse import parse_datetime
            from datetime import timezone as dt_timezone

            parsed_dt = parse_datetime(str(raw_scheduled_for).strip())
            if parsed_dt is None:
                return Response(
                    {"detail": "Invalid scheduled_for ISO timestamp."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not timezone.is_aware(parsed_dt):
                parsed_dt = timezone.make_aware(parsed_dt, dt_timezone.utc)
            if parsed_dt > timezone.now() + timedelta(minutes=15):
                return Response(
                    {"detail": "scheduled_for cannot be more than 15 minutes in the future."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            scheduled_for_dt = parsed_dt

        language = str(request.data.get("language") or "").strip().lower() or None
        try:
            summary = trigger_scheduled_daily_pipelines(
                requested_dry_run=requested_dry_run,
                trigger_source=trigger_source,
                workspace_ids=workspace_ids,
                language=language,
                scheduled_for=scheduled_for_dt,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        http_status = status.HTTP_202_ACCEPTED if summary["created_count"] > 0 else status.HTTP_200_OK
        return Response(summary, status=http_status)


class WorkerClaimJobView(APIView):
    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request):
        worker_id = request.data.get("worker_id", "github-actions")
        job_types = request.data.get("job_types")
        raw_sched_id = request.data.get("scheduled_post_id")
        sched_uuid = None
        if raw_sched_id not in (None, ""):
            sched_uuid = _parse_uuid(raw_sched_id)
            if sched_uuid is None:
                return Response({"detail": "Invalid scheduled_post_id UUID."}, status=status.HTTP_400_BAD_REQUEST)

        # Materialize due ScheduledPost rows into publish_post AutomationJobs safely before claiming
        if not job_types or AutomationJob.JobType.PUBLISH_POST in job_types:
            sync_due_scheduled_publish_jobs(only_scheduled_id=str(sched_uuid) if sched_uuid else None)

        job = claim_next_job(
            worker_id=worker_id,
            job_types=job_types,
            scheduled_post_id=str(sched_uuid) if sched_uuid else None,
        )
        if not job:
            return Response({"job": None}, status=status.HTTP_200_OK)

        payload_out = dict(job.payload or {})
        scheduled_meta: dict = {}
        if job.job_type == AutomationJob.JobType.PUBLISH_POST:
            s_uuid = _parse_uuid(payload_out.get("scheduled_post_id"))
            sched_obj = ScheduledPost.objects.filter(id=s_uuid, workspace_id=job.workspace_id).first() if s_uuid else None
            if sched_obj and sched_obj.scheduled_for:
                scheduled_meta = {
                    "scheduled_for": to_utc_iso(sched_obj.scheduled_for),
                    "scheduled_for_ist": format_ist(sched_obj.scheduled_for),
                }
        ws = job.workspace
        rolling_24_7 = is_workspace_rolling_24_7(ws)
        return Response({
            "job": {
                "id": str(job.id),
                "workspace_id": str(job.workspace_id),
                "job_type": job.job_type,
                "payload": payload_out,
                "attempts": job.attempts,
                "rolling_24_7": rolling_24_7,
                "workspace_auto_24_7_enabled": bool(getattr(ws, "auto_24_7_enabled", False)),
                "workspace_schedule_mode": str(getattr(ws, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7)),
                **scheduled_meta,
            }
        })


class WorkerQueueReadinessView(APIView):
    """
    Strictly read-only queue readiness check for external schedulers (e.g. Cloudflare Worker).
    Never creates, claims, leases, mutates, or completes jobs. Never leaks secrets or tokens.
    """

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def get(self, request):
        raw_ws_ids = str(request.query_params.get("workspace_ids") or "").strip()
        workspace_ids: list[str] | None = None
        if raw_ws_ids:
            workspace_ids = [part.strip() for part in raw_ws_ids.split(",") if part.strip()]
        try:
            readiness = get_queue_readiness(workspace_ids=workspace_ids)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(readiness, status=status.HTTP_200_OK)


class WorkerInspectPublishQueueView(APIView):
    """Strictly read-only queue inspection for dry-run executions (never claims or completes jobs)."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def get(self, request):
        raw_sched_id = str(request.query_params.get("scheduled_post_id") or "").strip()
        sched_uuid = None
        if raw_sched_id:
            sched_uuid = _parse_uuid(raw_sched_id)
            if sched_uuid is None:
                return Response({"detail": "Invalid scheduled_post_id UUID."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            limit = max(1, min(100, int(request.query_params.get("limit") or 50)))
        except (TypeError, ValueError):
            limit = 50
        report = inspect_publish_queue(
            limit=limit,
            only_scheduled_id=str(sched_uuid) if sched_uuid else None,
        )
        return Response(report, status=status.HTTP_200_OK)


class WorkerJobContextView(APIView):
    """Provide workspace brand kit, template metadata, eligible articles, and video scene data to workers."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def get(self, request, job_id):
        job = AutomationJob.objects.select_related("workspace").filter(id=job_id).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        ws = job.workspace
        payload = job.payload or {}
        rolling_24_7 = is_workspace_rolling_24_7(ws)
        default_lang = "ta" if rolling_24_7 else str((ws.preferred_languages or ["en"])[0] or "en")
        language = str(payload.get("language") or default_lang or "en").lower()
        if rolling_24_7 and not payload.get("target_draft_id"):
            language = "ta"

        brand = BrandKit.objects.filter(workspace=ws).first()
        brand_data = (
            {
                "brand_name": brand.brand_name,
                "instagram_username": brand.instagram_username,
                "logo_url": brand.logo_url,
                "watermark_url": brand.watermark_url,
                "primary_color": brand.primary_color,
                "secondary_color": brand.secondary_color,
                "accent_color": brand.accent_color,
                "background_color": brand.background_color,
                "default_hashtags": brand.default_hashtags,
            }
            if brand
            else {}
        )

        # Fetch linked VideoProject first so language, template_id, and source_articles inform resolution.
        vp_uuid = _parse_uuid(payload.get("video_project_id"))
        vp_obj = (
            VideoProject.objects.select_related("voice_config")
            .prefetch_related("source_articles")
            .filter(id=vp_uuid, workspace=ws)
            .first()
            if vp_uuid
            else None
        )
        if vp_obj and vp_obj.language:
            language = str(vp_obj.language).lower()

        limit = min(int(payload.get("limit") or ws.daily_news_limit or 10), 10)
        raw_article_ids = payload.get("article_ids") or []
        article_uuids = _parse_uuid_list(raw_article_ids)
        if raw_article_ids and article_uuids:
            articles_qs = NewsArticle.objects.filter(workspace=ws, id__in=article_uuids).exclude(
                editorial_status=NewsArticle.EditorialStatus.REJECTED
            )[:limit]
            articles = list(articles_qs)
        elif vp_obj and vp_obj.source_articles.exists():
            articles = list(
                vp_obj.source_articles.exclude(editorial_status=NewsArticle.EditorialStatus.REJECTED)[:limit]
            )
        else:
            today = get_ist_date()
            selections = (
                DailyNewsSelection.objects.select_related("article")
                .filter(workspace=ws, selection_date=today)
                .order_by("rank")[:limit]
            )
            articles = [s.article for s in selections]
            if not articles:
                articles = list(
                    NewsArticle.objects.filter(workspace=ws, is_duplicate=False)
                    .exclude(editorial_status=NewsArticle.EditorialStatus.REJECTED)
                    .order_by("-rank_score", "-published_at")[:limit]
                )

        # Keep broadcast string template IDs completely separate from database ContentTemplate UUIDs.
        raw_tpl_id = payload.get("template_id")
        broadcast_tpl_id = _normalize_broadcast_template_id(raw_tpl_id)
        db_tpl_candidate = raw_tpl_id if (raw_tpl_id not in (None, "") and broadcast_tpl_id is None) else None

        if db_tpl_candidate is None and broadcast_tpl_id is None and brand:
            if job.job_type == AutomationJob.JobType.RENDER_CAROUSEL:
                db_tpl_candidate = brand.default_carousel_template_id
            elif job.job_type == AutomationJob.JobType.RENDER_VIDEO:
                db_tpl_candidate = brand.default_video_template_id
            else:
                db_tpl_candidate = brand.default_image_template_id

        db_tpl_uuid = _parse_uuid(db_tpl_candidate)
        tpl = (
            ContentTemplate.objects.filter(
                Q(id=db_tpl_uuid) & (Q(workspace=ws) | Q(is_system_preset=True))
            ).first()
            if db_tpl_uuid is not None
            else None
        )
        template_data = (
            {
                "id": str(tpl.id),
                "name": tpl.name,
                "format": tpl.format,
                "canvas_json": tpl.canvas_json,
            }
            if tpl
            else {}
        )

        # Resolve broadcast video template configuration safely without ever querying ContentTemplate.
        broadcast_tpl_data: dict = {}
        if job.job_type == AutomationJob.JobType.RENDER_VIDEO or broadcast_tpl_id is not None:
            resolved_broadcast_id = (
                broadcast_tpl_id
                or (_normalize_broadcast_template_id(vp_obj.template_id) if vp_obj else None)
                or pick_default_template_id(
                    language,
                    video_type=vp_obj.video_type if vp_obj else "single",
                    category=articles[0].category if articles else "",
                )
            )
            matched_broadcast = BROADCAST_TEMPLATE_MAP.get(resolved_broadcast_id) or BROADCAST_TEMPLATE_MAP["modern_news"]
            broadcast_tpl_data = dict(matched_broadcast)

        all_articles_text_only = bool(articles) and all(
            bool(getattr(art, "text_only_approved", False)) for art in articles
        )
        vp_ds_pre = sanitize_design_settings(vp_obj.design_settings) if (vp_obj and isinstance(vp_obj.design_settings, dict)) else {}
        context_text_only = bool(vp_ds_pre.get("text_only_approved", False)) or all_articles_text_only

        summaries = {
            s.article_id: s
            for s in NewsSummary.objects.filter(article_id__in=[a.id for a in articles], language=language)
        }
        articles_data = []
        for art in articles:
            s = summaries.get(art.id)
            art_text_only = bool(getattr(art, "text_only_approved", False)) or context_text_only
            art_img_url = (art.image_url or "").strip()
            art_rights = "text_only_approved" if art_text_only else get_article_effective_rights_status(art)
            articles_data.append(
                {
                    "id": str(art.id),
                    "title": art.title,
                    "headline": s.headline if s else art.title,
                    "summary": s.summary if s else art.excerpt,
                    "excerpt": art.excerpt,
                    "caption": s.caption if s else "",
                    "hashtags": s.hashtags if s else [],
                    "category": art.category,
                    "language": language if s else art.language,
                    "publisher_name": art.publisher_name,
                    "canonical_url": art.canonical_url,
                    "aggregator_url": getattr(art, "aggregator_url", "") or "",
                    "image_url": "" if art_text_only else art_img_url,
                    "image_source": "text_only_graphic" if art_text_only else (getattr(art, "image_source", "") or ""),
                    "image_credit": "" if art_text_only else (getattr(art, "image_credit", "") or ""),
                    "image_license": "" if art_text_only else art.image_license,
                    "image_license_type": "" if art_text_only else (getattr(art, "image_license_type", "") or ""),
                    "image_license_url": "" if art_text_only else (getattr(art, "image_license_url", "") or ""),
                    "image_source_page_url": "" if art_text_only else (getattr(art, "image_source_page_url", "") or ""),
                    "image_auto_approved": False if art_text_only else bool(getattr(art, "image_auto_approved", False)),
                    "image_visual_type": "text_only" if art_text_only else (getattr(art, "image_visual_type", "actual") or "actual"),
                    "image_media_type": "image" if art_text_only else (getattr(art, "image_media_type", "image") or "image"),
                    "image_attribution_url": "" if art_text_only else (getattr(art, "image_attribution_url", "") or ""),
                    "image_download_tracking_url": "" if art_text_only else (getattr(art, "image_download_tracking_url", "") or ""),
                    "visual_label_ta": "" if art_text_only else get_visual_label_ta(getattr(art, "image_visual_type", "actual")),
                    "image_rights_status": art_rights,
                    "image_status": "text_only_approved" if art_text_only else (getattr(art, "image_status", "") or ""),
                    "text_only_approved": art_text_only,
                    "text_only_reason": (getattr(art, "text_only_reason", "") or "") if art_text_only else "",
                    "verification_status": art.verification_status,
                    "is_sensitive": art.is_sensitive,
                }
            )

        video_project_data = {}
        scenes_data = []
        voice_data = {}
        if vp_obj:
            vp = vp_obj
            default_category = articles[0].category if articles else "Daily Recap"
            ds = vp_ds_pre
            scene_overrides = ds.get("scene_image_overrides") if isinstance(ds.get("scene_image_overrides"), dict) else {}
            default_bg_url = str(ds.get("background_image_url") or "").strip()
            resolved_vp_tpl_id = (
                broadcast_tpl_data.get("id")
                or _normalize_broadcast_template_id(vp.template_id)
                or pick_default_template_id(language, video_type=vp.video_type, category=default_category)
            )
            text_only_approved = context_text_only
            if text_only_approved:
                ds = dict(ds)
                ds["text_only_approved"] = True
                ds["background_image_url"] = ""
                ds["scene_image_overrides"] = {}
            video_project_data = {
                "id": str(vp.id),
                "title": vp.title,
                "language": vp.language,
                "template_id": resolved_vp_tpl_id,
                "broadcast_template": broadcast_tpl_data,
                "design_settings": ds,
                "text_only_approved": text_only_approved,
                "opening_hook": vp.opening_hook,
                "narration_script": vp.narration_script,
                "subtitles_srt": vp.subtitles_srt,
                "is_published": _project_is_published(vp),
                "target_duration_seconds": vp.target_duration_seconds,
                "aspect_ratio": vp.aspect_ratio,
                "fps": vp.fps,
                "bitrate": vp.bitrate,
                "source_article_ids": [str(a.id) for a in articles],
            }
            scenes_data = []
            for sc in vp.scenes.select_related("media_asset", "source_article").all().order_by("order_index"):
                sc_id = str(sc.id)
                # Strict exact article mapping: never rotate or pull unrelated article photos.
                if sc.source_article_id and sc.source_article and sc.source_article.workspace_id == ws.id:
                    sc_article = sc.source_article
                elif len(articles) == 1:
                    sc_article = articles[0]
                else:
                    sc_article = None

                sc_text_only = bool(
                    text_only_approved or (sc_article and getattr(sc_article, "text_only_approved", False))
                )
                override_url = "" if sc_text_only else str(scene_overrides.get(sc_id) or "").strip()
                asset_url = "" if sc_text_only else (sc.media_asset.url if (sc.media_asset and sc.media_asset.url) else "")
                sc_art_img = "" if sc_text_only else ((sc_article.image_url or "").strip() if sc_article else "")

                if sc_text_only:
                    sc_img = ""
                    sc_origin = "text_only_graphic"
                    sc_lic = ""
                    sc_rights = "text_only_approved"
                elif override_url:
                    sc_img = override_url
                    sc_origin = "scene_override"
                    sc_lic = sc.source_credit or ""
                    sc_rights = classify_image_rights(sc_lic) if sc_lic else "rights_pending"
                elif asset_url:
                    sc_img = asset_url
                    sc_origin = "media_asset"
                    sc_lic = (sc.media_asset.license_name or sc.media_asset.attribution_text) if sc.media_asset else ""
                    sc_rights = classify_image_rights(sc_lic) if sc_lic else "rights_pending"
                elif sc_art_img:
                    sc_img = sc_art_img
                    sc_origin = "article_image"
                    sc_lic = (sc_article.image_license or "") if sc_article else ""
                    sc_rights = get_article_effective_rights_status(sc_article) if sc_article else "missing"
                elif sc_article is None and default_bg_url:
                    sc_img = default_bg_url
                    sc_origin = "background_default"
                    sc_lic = ""
                    sc_rights = "rights_pending"
                else:
                    sc_img = ""
                    sc_origin = "unmapped_scene" if sc_article is None else "none"
                    sc_lic = ""
                    sc_rights = "missing"

                sc_category = (sc_article.category if sc_article else default_category) or ""
                if sc_category.strip().lower() in {"", "general", "news", "world", "india", "daily_recap"}:
                    from apps.news.classifier import classify_article
                    ref_title = (sc_article.title if sc_article else "") or sc.headline or ""
                    ref_excerpt = (sc_article.excerpt if sc_article else "") or sc.on_screen_text or ""
                    ref_url = (sc_article.canonical_url if sc_article else "") or ""
                    reclassified = classify_article(
                        title=ref_title,
                        excerpt=ref_excerpt,
                        canonical_url=ref_url,
                        source_category=sc_category,
                    )
                    if reclassified["category"] == "sports":
                        sc_category = "sports"
                scenes_data.append(
                    {
                        "id": sc_id,
                        "order_index": sc.order_index,
                        "source_article_id": str(sc_article.id) if sc_article else "",
                        "headline": sc.headline,
                        "on_screen_text": sc.on_screen_text,
                        "narration_text": sc.narration_text,
                        "visual_instruction": sc.visual_instruction,
                        "source_credit": sc.source_credit or (sc_article.publisher_name if sc_article else ""),
                        "duration_seconds": sc.duration_seconds,
                        "transition": sc.transition,
                        "category": sc_category,
                        "image_url": sc_img,
                        "image_origin": sc_origin,
                        "image_license": sc_lic,
                        "image_source": "text_only_graphic" if sc_text_only else ((getattr(sc_article, "image_source", "") or "") if sc_article else ""),
                        "image_source_page_url": "" if sc_text_only else ((getattr(sc_article, "image_source_page_url", "") or "") if sc_article else ""),
                        "image_credit": "" if sc_text_only else ((getattr(sc_article, "image_credit", "") or "") if sc_article else ""),
                        "image_license_type": "" if sc_text_only else ((getattr(sc_article, "image_license_type", "") or "") if sc_article else ""),
                        "image_license_url": "" if sc_text_only else ((getattr(sc_article, "image_license_url", "") or "") if sc_article else ""),
                        "image_auto_approved": False if sc_text_only else bool(getattr(sc_article, "image_auto_approved", False) if sc_article else False),
                        "image_visual_type": "text_only" if sc_text_only else ((getattr(sc_article, "image_visual_type", "actual") or "actual") if sc_article else "actual"),
                        "image_media_type": "image" if sc_text_only else ((getattr(sc_article, "image_media_type", "image") or "image") if sc_article else "image"),
                        "image_attribution_url": "" if sc_text_only else ((getattr(sc_article, "image_attribution_url", "") or "") if sc_article else ""),
                        "image_download_tracking_url": "" if sc_text_only else ((getattr(sc_article, "image_download_tracking_url", "") or "") if sc_article else ""),
                        "visual_label_ta": "" if sc_text_only else get_visual_label_ta(getattr(sc_article, "image_visual_type", "actual") if sc_article else "actual"),
                        "image_rights_status": sc_rights,
                        "text_only_approved": sc_text_only,
                        "article_image_url": sc_art_img,
                        "article_url": "" if sc_text_only else (sc_article.canonical_url if sc_article else ""),
                        "article_publisher": (sc_article.publisher_name if sc_article else ""),
                    }
                )
            if vp.voice_config:
                vc = vp.voice_config
                voice_data = {
                    "provider": vc.provider,
                    "language": vc.language,
                    "voice_id": vc.voice_id,
                    "speed": vc.speed,
                    "pitch": vc.pitch,
                }

        if not voice_data:
            from apps.videos.voice_defaults import (
                ALLOWED_AUTOMATION_VOICES_BY_ID,
                pick_workspace_default_voice_config,
            )

            payload_voice_id = str(payload.get("voice_id") or "").strip()
            vc = None
            if payload_voice_id:
                vc = VoiceConfiguration.objects.filter(
                    workspace=ws,
                    language=language,
                    voice_id=payload_voice_id,
                ).first()
                if not vc:
                    preset = ALLOWED_AUTOMATION_VOICES_BY_ID.get(payload_voice_id)
                    if preset and preset["language"] == language:
                        voice_data = {
                            "provider": "edge_tts",
                            "language": preset["language"],
                            "voice_id": preset["voice_id"],
                            "speed": 1.0,
                            "pitch": "+0Hz",
                        }
            if not voice_data:
                if not vc:
                    vc = pick_workspace_default_voice_config(ws, language)
                if vc:
                    voice_data = {
                        "provider": vc.provider,
                        "language": vc.language,
                        "voice_id": vc.voice_id,
                        "speed": vc.speed,
                        "pitch": vc.pitch,
                    }
                else:
                    from apps.videos.voice_defaults import resolve_workspace_default_voice_id

                    fallback_voice_id = resolve_workspace_default_voice_id(ws, language)
                    if fallback_voice_id:
                        voice_data = {
                            "provider": "edge_tts",
                            "language": language,
                            "voice_id": fallback_voice_id,
                            "speed": 1.0,
                            "pitch": "+0Hz",
                        }

        return Response(
            {
                "workspace": {
                    "id": str(ws.id),
                    "name": ws.name,
                    "automation_mode": ws.automation_mode,
                    "automation_paused": ws.automation_paused,
                    "auto_24_7_enabled": bool(getattr(ws, "auto_24_7_enabled", False)),
                    "schedule_mode": str(getattr(ws, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7)),
                    "rolling_24_7": rolling_24_7,
                    "preferred_languages": ws.preferred_languages,
                    "daily_news_limit": ws.daily_news_limit,
                    "default_automation_voice_id": str(getattr(ws, "default_automation_voice_id", "") or ""),
                },
                "brand_kit": brand_data,
                "template": template_data,
                "broadcast_template": broadcast_tpl_data,
                "articles": articles_data,
                "video_project": video_project_data,
                "scenes": scenes_data,
                "voice_config": voice_data,
            }
        )


class WorkerRegisterMediaView(APIView):
    """Persist a real uploaded Cloudinary MediaAsset created by an external worker."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request, job_id):
        job = AutomationJob.objects.select_related("workspace").filter(id=job_id).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        url = str(request.data.get("url") or "").strip()
        if not url.startswith("https://"):
            return Response({"detail": "Media asset URL must use HTTPS."}, status=status.HTTP_400_BAD_REQUEST)
        raw_asset_type = str(request.data.get("asset_type") or MediaAsset.AssetType.IMAGE)
        public_id = str(request.data.get("storage_public_id") or "")[:255]
        title = str(request.data.get("title") or "Generated asset")[:180]
        license_name = str(request.data.get("license_name") or "")[:120]
        attribution_text = str(request.data.get("attribution_text") or "")[:255]
        requested_role = str(request.data.get("asset_role") or "").strip().lower()
        from apps.news.media_providers import is_generated_or_rendered_asset_url

        is_render_job = job.job_type in {"render_image", "render_carousel", "render_video"}
        looks_generated = is_render_job or is_generated_or_rendered_asset_url(
            url,
            storage_public_id=public_id,
            title=title,
            license_name=license_name,
            attribution_text=attribution_text,
        )
        if looks_generated:
            if raw_asset_type == MediaAsset.AssetType.VIDEO or job.job_type == "render_video":
                asset_role = MediaAsset.AssetRole.RENDERED_VIDEO
            elif raw_asset_type == MediaAsset.AssetType.CAROUSEL_SLIDE or job.job_type == "render_carousel":
                asset_role = MediaAsset.AssetRole.CAROUSEL_SLIDE
            elif requested_role in {
                MediaAsset.AssetRole.THUMBNAIL,
                MediaAsset.AssetRole.TEMPLATE,
                MediaAsset.AssetRole.AI_ILLUSTRATION,
                MediaAsset.AssetRole.CAROUSEL_SLIDE,
                MediaAsset.AssetRole.RENDERED_VIDEO,
            }:
                asset_role = requested_role
            else:
                asset_role = MediaAsset.AssetRole.RENDERED_IMAGE
            is_generated_output = True
            is_rights_verified = False
        else:
            valid_roles = set(MediaAsset.AssetRole.values)
            asset_role = requested_role if requested_role in valid_roles else MediaAsset.AssetRole.UNKNOWN
            is_generated_output = bool(request.data.get("is_generated_output", False))
            is_rights_verified = False if is_generated_output else bool(request.data.get("is_rights_verified", False))

        asset = MediaAsset.objects.create(
            workspace=job.workspace,
            title=title,
            asset_type=raw_asset_type,
            asset_role=asset_role,
            is_generated_output=is_generated_output,
            is_rights_verified=is_rights_verified,
            source_provider=str(request.data.get("source_provider") or ("worker_render" if is_generated_output else ""))[:64],
            source_url=str(request.data.get("source_url") or "")[:700],
            source_page_url=str(request.data.get("source_page_url") or "")[:700],
            license_url=str(request.data.get("license_url") or "")[:500],
            url=url,
            storage_provider=str(request.data.get("storage_provider") or "cloudinary")[:32],
            storage_public_id=public_id,
            mime_type=str(request.data.get("mime_type") or "")[:80],
            file_size_bytes=int(request.data.get("file_size_bytes") or 0),
            width=request.data.get("width"),
            height=request.data.get("height"),
            duration_seconds=request.data.get("duration_seconds"),
            is_ai_generated=bool(request.data.get("is_ai_generated", False)),
            license_name=license_name,
            attribution_text=attribution_text,
        )
        vp_uuid = _parse_uuid((job.payload or {}).get("video_project_id"))
        if vp_uuid and asset.asset_type == MediaAsset.AssetType.VIDEO:
            vp = VideoProject.objects.filter(id=vp_uuid, workspace=job.workspace).first()
            if vp:
                prev_media_id = str(vp.output_media_id) if vp.output_media_id else ""
                ds = dict(vp.design_settings) if isinstance(vp.design_settings, dict) else {}
                if prev_media_id and prev_media_id != str(asset.id):
                    ds["previous_output_media_id"] = prev_media_id
                    if ds.get("requires_rerender"):
                        record_invalidated_media_asset(ds, prev_media_id)
                vp.output_media = asset
                vp.design_settings = ds
                vp.save(update_fields=["output_media", "design_settings", "updated_at"])
        return Response({"id": str(asset.id), "url": asset.url}, status=status.HTTP_201_CREATED)


class WorkerCreateDraftView(APIView):
    """Create ContentDraft and optionally schedule when authorized and not in dry-run mode."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request, job_id):
        job = AutomationJob.objects.select_related("workspace").filter(id=job_id).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        ws = job.workspace
        raw_dry_run = request.data.get("dry_run", (job.payload or {}).get("dry_run", True))
        dry_run = is_dry_run_enforced(raw_dry_run if isinstance(raw_dry_run, bool) else None)
        want_schedule = bool(request.data.get("schedule", False)) and not dry_run

        article_uuids = _parse_uuid_list(request.data.get("article_ids") or [])
        media_asset_uuids = _parse_uuid_list(request.data.get("media_asset_ids") or [])
        vp_uuid = _parse_uuid((job.payload or {}).get("video_project_id"))
        articles = list(NewsArticle.objects.filter(workspace=ws, id__in=article_uuids)) if article_uuids else []
        vp_for_links = VideoProject.objects.filter(id=vp_uuid, workspace=ws).first() if vp_uuid else None
        if not articles and vp_for_links:
            articles = list(vp_for_links.source_articles.all())
        assets = list(MediaAsset.objects.filter(workspace=ws, id__in=media_asset_uuids)) if media_asset_uuids else []

        has_sensitive_or_unverified = any(
            a.is_sensitive or a.verification_status in {"unverified", "conflicting_reports", "needs_human_review"}
            for a in articles
        )

        # Block automatic scheduling/publishing when required news photos are missing,
        # unauthorized photos were actually rendered into the MP4, or rights are pending.
        auto_publish_blocked_reason = ""
        incoming_report = request.data.get("ffprobe_report")
        effective_report = incoming_report if isinstance(incoming_report, dict) else (
            vp_for_links.ffprobe_report if (vp_for_links and isinstance(vp_for_links.ffprobe_report, dict)) else {}
        )
        vp_ds = dict(vp_for_links.design_settings) if (vp_for_links and isinstance(vp_for_links.design_settings, dict)) else {}
        all_articles_text_only = bool(articles) and all(
            bool(getattr(a, "text_only_approved", False)) for a in articles
        )
        text_only_approved = bool(vp_ds.get("text_only_approved", False)) or all_articles_text_only
        diags = effective_report.get("image_diagnostics") if isinstance(effective_report.get("image_diagnostics"), list) else []
        rendered_unauthorized_photo = any(
            isinstance(d, dict)
            and bool(d.get("rendered"))
            and str(d.get("rights_status") or "").strip().lower() in {"rights_pending", "rejected"}
            for d in diags
        )
        if rendered_unauthorized_photo:
            auto_publish_blocked_reason = (
                "Automatic publishing blocked: rendered MP4 still contains a photograph with unresolved or rejected rights. "
                "Re-render in text-only mode or approve image rights first."
            )
        elif vp_for_links and not text_only_approved:
            authorized_rendered_article_ids = {
                str(d.get("source_article_id") or "").strip()
                for d in diags
                if isinstance(d, dict)
                and bool(d.get("rendered"))
                and str(d.get("rights_status") or "").strip().lower() == "authorized"
                and str(d.get("source_article_id") or "").strip()
            }

            def _diag_satisfied(d: dict) -> bool:
                if d.get("rendered") or d.get("status") in ("rendered", "downloaded"):
                    return True
                if d.get("text_only_approved") or d.get("status") == "text_only_approved":
                    return True
                if str(d.get("rights_status") or "").strip().lower() in {"rights_pending", "rejected"}:
                    return False
                d_status = str(d.get("status") or "").strip().lower()
                d_reason = str(d.get("reason") or "").strip().lower()
                d_aid = str(d.get("source_article_id") or "").strip()
                return bool(
                    (d_status == "duplicate_photo_skipped" or "duplicate photo url skipped" in d_reason)
                    and d_aid
                    and d_aid in authorized_rendered_article_ids
                )

            satisfied_count = sum(1 for d in diags if isinstance(d, dict) and _diag_satisfied(d))
            missing_scene_count = sum(1 for d in diags if isinstance(d, dict) and not _diag_satisfied(d))
            article_rights_errors = []
            for a in articles:
                ok_rights, err_rights = check_article_rights_for_publishing(a)
                if not ok_rights:
                    article_rights_errors.append(err_rights)
            pending_rights = any(
                isinstance(d, dict) and d.get("rights_status") == "rights_pending"
                for d in diags
            ) or any(
                bool((a.image_url or "").strip()) and get_article_effective_rights_status(a) in {"rights_pending", "rejected"}
                for a in articles
            )
            if diags and satisfied_count == 0:
                auto_publish_blocked_reason = (
                    "Automatic publishing blocked: no verified news photo was rendered. "
                    "Upload a licensed photo or explicitly enable text-only approval in Video Studio."
                )
            elif diags and missing_scene_count > 0:
                auto_publish_blocked_reason = (
                    f"Automatic publishing blocked: {missing_scene_count} scene(s) are missing their exact article photo. "
                    "Upload licensed photos or explicitly enable text-only approval in Video Studio."
                )
            elif not diags and article_rights_errors:
                auto_publish_blocked_reason = f"Automatic publishing blocked: {article_rights_errors[0]}"
            elif pending_rights:
                auto_publish_blocked_reason = (
                    "Automatic publishing blocked: one or more images have pending or rejected licensing rights. "
                    "Verify license attribution and record permission before auto-publishing."
                )
            elif article_rights_errors and any(
                (getattr(a, "image_status", "") or "") in {
                    "unresolved_publisher_url",
                    "extraction_failed",
                    "manual_required",
                    "rights_pending",
                }
                for a in articles
            ):
                auto_publish_blocked_reason = (
                    "Automatic publishing blocked: one or more linked articles have unresolved photos or pending image rights."
                )

        rolling_mode = (
            bool(getattr(ws, "auto_24_7_enabled", False))
            and getattr(ws, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7) != Workspace.ScheduleMode.FIXED_BATCHES
        )
        has_explicit_slot_key = "daily_reel_slot_id" in request.data
        raw_req_slot_id = str(request.data.get("daily_reel_slot_id") or "").strip() if has_explicit_slot_key else ""
        raw_job_slot_id = str((job.payload or {}).get("daily_reel_slot_id") or "").strip()

        valid_slot = None
        if has_explicit_slot_key:
            slot_uuid = _parse_uuid(raw_req_slot_id)
            valid_slot = DailyReelSlot.objects.filter(id=slot_uuid, workspace=ws).first() if slot_uuid else None
        elif raw_job_slot_id:
            slot_uuid = _parse_uuid(raw_job_slot_id)
            if slot_uuid:
                candidate_slot = DailyReelSlot.objects.filter(id=slot_uuid, workspace=ws).first()
                if candidate_slot is not None:
                    # In rolling 24/7 mode, never let an unlinked request inherit a slot from
                    # job.payload (which would bypass the non-slot safeguard and overwrite the slot).
                    # Allow fallback only for legacy video worker calls linked to the slot's VideoProject.
                    if not rolling_mode or (
                        vp_for_links is not None and candidate_slot.video_project_id == vp_for_links.id
                    ):
                        valid_slot = candidate_slot
        is_slot_linked = valid_slot is not None
        default_draft_lang = "ta" if rolling_mode else "en"
        target_draft_uuid = _parse_uuid(
            request.data.get("target_draft_id") or (job.payload or {}).get("target_draft_id")
        )
        incoming_post_type = str(
            request.data.get("post_type")
            or (valid_slot.post_type if valid_slot else ContentDraft.PostType.IMAGE)
        ).strip().lower()
        incoming_language = str(request.data.get("language") or default_draft_lang).strip().lower()[:8] or default_draft_lang

        if incoming_language == "ta":
            incoming_title = str(request.data.get("title") or "")
            incoming_caption = str(request.data.get("caption") or "")
            incoming_srt = str(request.data.get("subtitles_srt") or "")
            title_foreign = detect_foreign_scripts(incoming_title, expected_lang="ta")
            if title_foreign:
                return Response(
                    {"detail": f"Tamil draft title failed script validation: {format_foreign_script_error(title_foreign)}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if incoming_post_type == ContentDraft.PostType.REEL:
                draft_bundle = validate_tamil_video_bundle(
                    subtitles_srt=incoming_srt,
                    caption=incoming_caption,
                    require_narration_script=False,
                )
                if not draft_bundle["is_valid"]:
                    return Response(
                        {
                            "detail": "Tamil Reel draft validation failed: " + " ".join(draft_bundle["errors"])[:280],
                            "field_errors": draft_bundle["field_errors"],
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            else:
                cap_foreign = detect_foreign_scripts(incoming_caption, expected_lang="ta")
                if cap_foreign:
                    return Response(
                        {"detail": f"Tamil draft caption failed script validation: {format_foreign_script_error(cap_foreign)}"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        repaired_content = request.data.get("repaired_content")
        if (
            isinstance(repaired_content, dict)
            and vp_for_links is not None
            and incoming_language == "ta"
            and not _project_is_published(vp_for_links)
        ):
            rep_scenes = repaired_content.get("scenes") if isinstance(repaired_content.get("scenes"), list) else []
            rep_bundle = validate_tamil_video_bundle(
                scenes=rep_scenes,
                narration_script=str(repaired_content.get("narration_script") or ""),
                opening_hook=str(repaired_content.get("opening_hook") or ""),
                ticker=str(repaired_content.get("ticker") or ""),
                subtitles_srt=str(request.data.get("subtitles_srt") or ""),
                require_narration_script=bool(repaired_content.get("narration_script")),
            )
            if not rep_bundle["is_valid"]:
                return Response(
                    {
                        "detail": "Repaired Tamil scene content failed validation: " + " ".join(rep_bundle["errors"])[:280],
                        "field_errors": rep_bundle["field_errors"],
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            with transaction.atomic():
                art_lookup = {str(a.id): a for a in articles}
                vp_for_links.scenes.all().delete()
                for s_idx, rs in enumerate(rep_scenes, start=1):
                    src_aid = str(rs.get("source_article_id") or "").strip()
                    matched_art = art_lookup.get(src_aid) or (articles[0] if articles else None)
                    VideoScene.objects.create(
                        project=vp_for_links,
                        source_article=matched_art,
                        order_index=int(rs.get("order_index") or s_idx),
                        headline=str(rs.get("headline") or "")[:200],
                        on_screen_text=str(rs.get("on_screen_text") or ""),
                        narration_text=str(rs.get("narration_text") or ""),
                        visual_instruction=str(rs.get("visual_instruction") or "")[:255],
                        duration_seconds=float(rs.get("duration_seconds") or 6.0),
                        source_credit=str(rs.get("source_credit") or "")[:180],
                    )
                vp_updates: dict = {}
                if repaired_content.get("narration_script"):
                    vp_updates["narration_script"] = str(repaired_content["narration_script"])
                if repaired_content.get("opening_hook"):
                    vp_updates["opening_hook"] = str(repaired_content["opening_hook"])[:240]
                if repaired_content.get("title"):
                    vp_updates["title"] = str(repaired_content["title"])[:200]
                if vp_updates:
                    VideoProject.objects.filter(id=vp_for_links.id, workspace=ws).update(**vp_updates)
                    vp_for_links.refresh_from_db()

        rolling_validation_blocked = False
        if rolling_mode and want_schedule and not auto_publish_blocked_reason:
            if not is_slot_linked:
                rolling_validation_blocked = True
                if has_explicit_slot_key and raw_req_slot_id:
                    auto_publish_blocked_reason = (
                        f"Automatic scheduling blocked: daily_reel_slot_id '{raw_req_slot_id}' does not match "
                        "an existing cycle slot in this workspace."
                    )
                else:
                    auto_publish_blocked_reason = (
                        "Automatic non-slot scheduling is disabled while rolling 24/7 mode (auto_24_7_enabled=True) is active. "
                        "Route automatic content exclusively through designated daily cycle slots."
                    )
            elif incoming_post_type not in {ContentDraft.PostType.REEL, ContentDraft.PostType.IMAGE}:
                rolling_validation_blocked = True
                auto_publish_blocked_reason = (
                    f"Rolling 24/7 automatic publishing only allows REEL or IMAGE posts (got '{incoming_post_type}')."
                )
            elif incoming_post_type != valid_slot.post_type:
                rolling_validation_blocked = True
                auto_publish_blocked_reason = (
                    f"Draft post_type '{incoming_post_type}' does not match slot post_type '{valid_slot.post_type}'."
                )
            elif incoming_language != "ta":
                rolling_validation_blocked = True
                auto_publish_blocked_reason = (
                    f"Rolling 24/7 automatic cycle publishing is Tamil-only (got language='{incoming_language}')."
                )
            elif articles:
                art_ids = [a.id for a in articles]
                art_hashes = [a.content_hash for a in articles if a.content_hash]
                dup_q = Q(draft__articles__id__in=art_ids)
                if art_hashes:
                    dup_q |= Q(draft__articles__content_hash__in=art_hashes)
                pub_qs = PublishedPost.objects.filter(workspace=ws, draft__isnull=False)
                sched_qs = ScheduledPost.objects.filter(
                    workspace=ws,
                    status__in=[ContentDraft.Status.SCHEDULED, ContentDraft.Status.PROCESSING],
                )
                if target_draft_uuid:
                    pub_qs = pub_qs.exclude(draft_id=target_draft_uuid)
                    sched_qs = sched_qs.exclude(draft_id=target_draft_uuid)
                if valid_slot.scheduled_post_id:
                    sched_qs = sched_qs.exclude(id=valid_slot.scheduled_post_id)
                if pub_qs.filter(dup_q).exists() or sched_qs.filter(dup_q).exists():
                    rolling_validation_blocked = True
                    auto_publish_blocked_reason = (
                        "Duplicate story blocked: this article is already scheduled or published in another post."
                    )

        auto_eligible = (
            want_schedule
            and not ws.automation_paused
            and ws.automation_mode == Workspace.AutomationMode.AUTOMATIC
            and not has_sensitive_or_unverified
            and not auto_publish_blocked_reason
        )

        initial_status = (
            ContentDraft.Status.DRAFT
            if dry_run
            else (ContentDraft.Status.SCHEDULED if auto_eligible else ContentDraft.Status.AWAITING_REVIEW)
        )
        # Attach fresh MP4 directly to the target non-published draft (explicit ID or draft holding the replaced render)
        prev_media_uuid = _parse_uuid(vp_ds.get("previous_output_media_id"))
        draft = None
        if target_draft_uuid:
            draft = (
                ContentDraft.objects.filter(workspace=ws, id=target_draft_uuid)
                .exclude(status__in=[ContentDraft.Status.PUBLISHED, ContentDraft.Status.PROCESSING])
                .first()
            )
        if draft is None and prev_media_uuid:
            draft = (
                ContentDraft.objects.filter(workspace=ws, media_assets__id=prev_media_uuid)
                .exclude(status__in=[ContentDraft.Status.PUBLISHED, ContentDraft.Status.PROCESSING])
                .order_by("-updated_at")
                .first()
            )

        if draft is not None:
            draft.title = str(request.data.get("title") or draft.title or "Generated News Draft")[:200]
            draft.post_type = str(request.data.get("post_type") or draft.post_type or ContentDraft.PostType.IMAGE)
            draft.language = str(request.data.get("language") or draft.language or default_draft_lang)[:8]
            if request.data.get("caption"):
                draft.caption = str(request.data["caption"])
            if request.data.get("hashtags"):
                draft.hashtags = list(request.data["hashtags"])[:15]
            if request.data.get("source_attribution"):
                draft.source_attribution = str(request.data["source_attribution"])[:255]
            draft.save()
        else:
            draft = ContentDraft.objects.create(
                workspace=ws,
                title=str(request.data.get("title") or "Generated News Draft")[:200],
                post_type=str(request.data.get("post_type") or ContentDraft.PostType.IMAGE),
                language=str(request.data.get("language") or default_draft_lang)[:8],
                caption=str(request.data.get("caption") or ""),
                hashtags=list(request.data.get("hashtags") or [])[:15],
                source_attribution=str(request.data.get("source_attribution") or "")[:255],
                status=initial_status,
            )
        if articles:
            draft.articles.set(articles)
        if assets:
            draft.media_assets.set(assets)

        if vp_uuid:
            update_fields: dict = {
                "status": VideoProject.Status.COMPLETED,
                "progress_percent": 100,
                "error_message": "",
            }
            if request.data.get("subtitles_srt"):
                update_fields["subtitles_srt"] = str(request.data["subtitles_srt"])
            if request.data.get("actual_duration_seconds") is not None:
                update_fields["actual_duration_seconds"] = float(request.data["actual_duration_seconds"])
            if request.data.get("ffprobe_report"):
                update_fields["ffprobe_report"] = request.data["ffprobe_report"]
            VideoProject.objects.filter(id=vp_uuid, workspace=ws).update(**update_fields)
            if vp_for_links and not rendered_unauthorized_photo:
                vp_for_links.refresh_from_db()
                clear_video_rerender_flag(vp_for_links)

        scheduled_id = None
        if auto_eligible and not is_slot_linked and not rolling_mode:
            ig_account = InstagramAccount.objects.filter(
                workspace=ws, status=InstagramAccount.Status.CONNECTED, can_publish=True
            ).first()
            if ig_account:
                scheduled_for = timezone.now() + timedelta(minutes=15)
                sched_key = hashlib.sha256(f"sched:{draft.id}".encode("utf-8")).hexdigest()[:48]
                try:
                    scheduled, _ = ScheduledPost.objects.get_or_create(
                        idempotency_key=sched_key,
                        defaults={
                            "workspace": ws,
                            "draft": draft,
                            "instagram_account": ig_account,
                            "scheduled_for": scheduled_for,
                            "status": ContentDraft.Status.SCHEDULED,
                        },
                    )
                except IntegrityError:
                    scheduled = ScheduledPost.objects.filter(
                        workspace=ws,
                        draft=draft,
                        instagram_account=ig_account,
                    ).order_by("-created_at").first()
                if scheduled:
                    scheduled_id = str(scheduled.id)
                    sched_live_ok = is_scheduled_live_env_allowed()
                    AutomationJob.objects.get_or_create(
                        idempotency_key=f"pub:{scheduled.id}",
                        defaults={
                            "workspace": ws,
                            "job_type": AutomationJob.JobType.PUBLISH_POST,
                            "payload": {
                                "scheduled_post_id": str(scheduled.id),
                                "dry_run": not sched_live_ok,
                                "live_publish_authorized": bool(auto_eligible and sched_live_ok),
                                "scheduled_for": to_utc_iso(scheduled_for),
                            },
                            "status": AutomationJob.Status.QUEUED,
                            "priority": 4,
                            "run_after": scheduled_for,
                        },
                    )
            else:
                draft.status = ContentDraft.Status.AWAITING_REVIEW
                draft.save(update_fields=["status", "updated_at"])

        if (vp_for_links or is_slot_linked) and not rolling_validation_blocked:
            from apps.publishing.daily_reels import sync_slot_after_render

            synced_slot = sync_slot_after_render(
                vp_for_links,
                draft,
                slot_id=str(valid_slot.id) if valid_slot else None,
                rendered_unauthorized_photo=rendered_unauthorized_photo,
                blocked_reason=auto_publish_blocked_reason,
                dry_run=dry_run,
            )
            if synced_slot and synced_slot.scheduled_post_id and not scheduled_id:
                scheduled_id = str(synced_slot.scheduled_post_id)

        return Response(
            {
                "draft_id": str(draft.id),
                "status": draft.status,
                "scheduled_post_id": scheduled_id,
                "dry_run": dry_run,
                "auto_publish_blocked_reason": auto_publish_blocked_reason,
            },
            status=status.HTTP_201_CREATED,
        )


class WorkerEnqueueNextView(APIView):
    """Idempotently enqueue a downstream dependency job in the daily automation pipeline."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request, job_id):
        parent = AutomationJob.objects.select_related("workspace").filter(id=job_id).first()
        if not parent:
            return Response({"detail": "Parent job not found."}, status=status.HTTP_404_NOT_FOUND)
        job_type = str(request.data.get("job_type") or "").strip()
        if job_type not in dict(AutomationJob.JobType.choices):
            return Response({"detail": f"Invalid job_type '{job_type}'."}, status=status.HTTP_400_BAD_REQUEST)
        payload = dict(request.data.get("payload") or {})
        raw_dry_run = request.data.get("dry_run", payload.get("dry_run", True))
        dry_run = is_dry_run_enforced(raw_dry_run if isinstance(raw_dry_run, bool) else None)
        payload["dry_run"] = dry_run
        rolling_mode = (
            bool(getattr(parent.workspace, "auto_24_7_enabled", False))
            and getattr(parent.workspace, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7)
            != Workspace.ScheduleMode.FIXED_BATCHES
        )
        if rolling_mode:
            if job_type == AutomationJob.JobType.RENDER_CAROUSEL:
                return Response(
                    {
                        "job_id": None,
                        "created": False,
                        "skipped": True,
                        "job_type": job_type,
                        "dry_run": dry_run,
                        "reason": "Legacy carousel auto-generation is disabled in rolling 24/7 mode.",
                    }
                )
            if job_type == AutomationJob.JobType.VERIFY_AND_RANK:
                payload["language"] = "ta"
                payload["rolling_24_7"] = True
                payload["chain_legacy_media"] = False
            elif job_type in {AutomationJob.JobType.RENDER_IMAGE, AutomationJob.JobType.RENDER_VIDEO}:
                has_manual_target = bool(_parse_uuid(payload.get("target_draft_id")))
                slot_uuid = _parse_uuid(payload.get("daily_reel_slot_id"))
                has_valid_slot = bool(
                    slot_uuid and DailyReelSlot.objects.filter(id=slot_uuid, workspace=parent.workspace).exists()
                )
                if not has_manual_target:
                    if not has_valid_slot:
                        return Response(
                            {
                                "job_id": None,
                                "created": False,
                                "skipped": True,
                                "job_type": job_type,
                                "dry_run": dry_run,
                                "reason": "Legacy non-slot media auto-generation is disabled in rolling 24/7 mode.",
                            }
                        )
                    req_lang = str(payload.get("language") or "ta").strip().lower()
                    if req_lang != "ta":
                        return Response(
                            {
                                "job_id": None,
                                "created": False,
                                "skipped": True,
                                "job_type": job_type,
                                "dry_run": dry_run,
                                "reason": f"Rolling 24/7 automatic media generation is Tamil-only (got language='{req_lang}').",
                            }
                        )
                    payload["language"] = "ta"
                payload["rolling_24_7"] = True
                payload["chain_carousel"] = False
                payload["chain_video"] = False
        if job_type == AutomationJob.JobType.PUBLISH_POST and dry_run:
            payload["live_publish_authorized"] = False
            payload["explicit_dry_run"] = True
            payload["deferred_until_due"] = False
        idem_key = hashlib.sha256(f"chain:{parent.id}:{job_type}".encode("utf-8")).hexdigest()[:64]
        nxt, created = AutomationJob.objects.get_or_create(
            idempotency_key=idem_key,
            defaults={
                "workspace": parent.workspace,
                "job_type": job_type,
                "payload": payload,
                "status": AutomationJob.Status.QUEUED,
                "priority": parent.priority,
                "run_after": timezone.now(),
            },
        )
        return Response({"job_id": str(nxt.id), "created": created, "job_type": nxt.job_type, "dry_run": dry_run})


class WorkerExecuteJobView(APIView):
    """Executes real Django backend logic for leased news, verification, and publish jobs."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request, job_id):
        job = AutomationJob.objects.select_related("workspace").filter(id=job_id).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        if job.workspace.automation_paused and job.job_type == AutomationJob.JobType.PUBLISH_POST:
            return Response({"succeeded": False, "error": "Workspace automation paused."}, status=status.HTTP_409_CONFLICT)

        if job.job_type == AutomationJob.JobType.COLLECT_NEWS:
            totals = {
                "collected": 0,
                "duplicates": 0,
                "skipped_outdated": 0,
                "quota_limited": 0,
                "images_backfilled": 0,
                "licensed_images_checked": 0,
                "licensed_images_found": 0,
                "licensed_images_auto_approved": 0,
                "rate_limited": 0,
                "not_modified": 0,
                "errors": 0,
            }
            epoch_utc = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
            sources = sorted(
                NewsSource.objects.filter(workspace=job.workspace, enabled=True),
                key=lambda s: (
                    0 if is_direct_publisher_feed_url(s.url) else 1,
                    s.last_fetched_at or epoch_utc,
                    s.reliability_tier,
                    s.name.lower(),
                ),
            )
            for src in sources:
                try:
                    stats = collect_news_for_source(src)
                    for k, v in stats.items():
                        totals[k] = totals.get(k, 0) + int(v or 0)
                except Exception as exc:
                    src.last_error = sanitize_meta_error(exc, max_length=500)
                    src.save(update_fields=["last_error", "updated_at"])
                    totals["errors"] += 1
            return Response({"succeeded": True, "result": totals})

        if job.job_type == AutomationJob.JobType.VERIFY_AND_RANK:
            articles = NewsArticle.objects.filter(workspace=job.workspace, is_duplicate=False).order_by("-published_at")[:60]
            for art in articles:
                verify_article(art)
            raw_limit = (job.payload or {}).get("limit") or job.workspace.daily_news_limit or settings.DAILY_NEWS_LIMIT
            rank_limit = max(
                1,
                min(
                    int(raw_limit),
                    int(getattr(settings, "DAILY_NEWS_LIMIT", 10) or 10),
                    int(getattr(settings, "MAX_IMAGES_DAILY", 24) or 24),
                ),
            )
            selected = rank_daily_headlines(job.workspace, limit=rank_limit)
            today = get_ist_date()
            DailyNewsSelection.objects.filter(workspace=job.workspace, selection_date=today).delete()
            for idx, art in enumerate(selected, start=1):
                DailyNewsSelection.objects.create(workspace=job.workspace, selection_date=today, article=art, rank=idx)
            return Response({"succeeded": True, "result": {"selected_count": len(selected)}})

        if job.job_type == AutomationJob.JobType.PUBLISH_POST:
            payload = job.payload or {}
            env_dry_run = bool(getattr(settings, "DRY_RUN", True))
            req_dry_run = payload.get("dry_run")
            if is_dry_run_enforced(req_dry_run if isinstance(req_dry_run, bool) else None):
                return Response(
                    {
                        "succeeded": True,
                        "result": {
                            "dry_run": True,
                            "skipped_publish": True,
                            "reason": (
                                "Environment DRY_RUN is enabled; no live Instagram publish attempted."
                                if env_dry_run
                                else "Job dry_run is not explicitly false; live publish skipped."
                            ),
                        },
                    }
                )
            if not is_live_publish_env_allowed():
                return Response(
                    {
                        "succeeded": False,
                        "error": "Live publishing blocked: ALLOW_LIVE_PUBLISHING=true and DRY_RUN=false are required in backend environment.",
                        "error_class": "auth_gate",
                        "recoverable": False,
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            if payload.get("live_publish_authorized") is not True:
                return Response(
                    {
                        "succeeded": False,
                        "error": "Live publishing blocked: job payload is missing live_publish_authorized=true.",
                        "error_class": "auth_gate",
                        "recoverable": False,
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            scheduled_uuid = _parse_uuid(payload.get("scheduled_post_id"))
            scheduled = (
                ScheduledPost.objects.select_related("workspace", "draft", "instagram_account")
                .filter(id=scheduled_uuid, workspace=job.workspace)
                .first()
                if scheduled_uuid
                else None
            )
            if not scheduled:
                return Response(
                    {"succeeded": False, "error": "Scheduled post not found in workspace.", "error_class": "auth_gate"},
                    status=status.HTTP_404_NOT_FOUND,
                )
            try:
                published = execute_scheduled_publish(
                    scheduled,
                    worker_id=job.worker_id or "worker",
                    dry_run=False,
                    live_publish_authorized=True,
                    require_explicit_approval=bool(payload.get("manual_single_publish", False)),
                    check_schedule_time=not bool(payload.get("manual_single_publish", False)),
                )
                scheduled.refresh_from_db(fields=["actual_published_at", "publish_delay_seconds"])
                return Response(
                    {
                        "succeeded": True,
                        "result": {
                            "scheduled_post_id": str(scheduled.id),
                            "scheduled_for": to_utc_iso(scheduled.scheduled_for),
                            "scheduled_for_ist": format_ist(scheduled.scheduled_for),
                            "published_at": to_utc_iso(published.published_at),
                            "published_at_ist": format_ist(published.published_at),
                            "actual_published_at": to_utc_iso(scheduled.actual_published_at or published.published_at),
                            "publish_delay_seconds": scheduled.publish_delay_seconds,
                            "ig_media_id": published.ig_media_id,
                            "permalink": published.permalink,
                            "ig_container_id": published.ig_container_id,
                            "reconciled": published.reconciled_at is not None,
                        },
                    }
                )
            except InstagramAPIError as exc:
                conflict_classes = {
                    "dry_run",
                    "auth_gate",
                    "paused",
                    "already_published",
                    "locked",
                    "reconciliation_required",
                    "expired_token",
                    "not_due",
                    "media_validation",
                    "rolling_legacy_blocked",
                }
                http_status = status.HTTP_409_CONFLICT if exc.error_class in conflict_classes else status.HTTP_502_BAD_GATEWAY
                return Response(
                    {
                        "succeeded": False,
                        "error": sanitize_meta_error(exc),
                        "error_class": exc.error_class or "publish_error",
                        "recoverable": exc.recoverable,
                        "scheduled_for": to_utc_iso(scheduled.scheduled_for),
                        "scheduled_for_ist": format_ist(scheduled.scheduled_for),
                    },
                    status=http_status,
                )
            except Exception as exc:
                return Response(
                    {
                        "succeeded": False,
                        "error": sanitize_meta_error(exc),
                        "error_class": "unexpected_error",
                        "recoverable": False,
                    },
                    status=status.HTTP_502_BAD_GATEWAY,
                )

        return Response({"succeeded": False, "error": f"Job type {job.job_type} runs in dedicated media worker."})


class WorkerHeartbeatView(APIView):
    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request, job_id):
        now = timezone.now()
        job = AutomationJob.objects.filter(id=job_id, status=AutomationJob.Status.LEASED).first()
        if not job:
            return Response({"ok": False})
        job.heartbeat_at = now
        job.lease_expires_at = now + timedelta(seconds=300)
        job.save(update_fields=["heartbeat_at", "lease_expires_at", "updated_at"])

        vp_uuid = _parse_uuid((job.payload or {}).get("video_project_id"))
        progress = request.data.get("progress_percent")
        status_label = request.data.get("status_label")
        if vp_uuid and (progress is not None or status_label):
            updates: dict = {}
            if progress is not None:
                updates["progress_percent"] = max(0, min(100, int(progress)))
            if status_label in dict(VideoProject.Status.choices):
                updates["status"] = status_label
            if updates:
                VideoProject.objects.filter(id=vp_uuid, workspace_id=job.workspace_id).update(**updates)
        return Response({"ok": True})


class WorkerCompleteJobView(APIView):
    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request, job_id):
        job = AutomationJob.objects.filter(id=job_id).first()
        if not job:
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        succeeded = bool(request.data.get("succeeded", False))
        job.result = request.data.get("result", {})
        vp_uuid = _parse_uuid((job.payload or {}).get("video_project_id"))
        if succeeded:
            job.status = AutomationJob.Status.COMPLETED
            job.last_error = ""
            if vp_uuid:
                VideoProject.objects.filter(id=vp_uuid, workspace_id=job.workspace_id).update(
                    status=VideoProject.Status.COMPLETED,
                    progress_percent=100,
                    error_message="",
                )
        else:
            job.last_error = sanitize_meta_error(request.data.get("error", "Worker reported failure"), max_length=1000)
            result_dict = job.result if isinstance(job.result, dict) else {}
            no_retry = bool(result_dict.get("no_retry")) or (
                job.job_type == AutomationJob.JobType.PUBLISH_POST
                and result_dict.get("error_class")
                in {
                    "reconciliation_required",
                    "auth_gate",
                    "expired_token",
                    "container_error",
                    "dry_run",
                    "target_mismatch",
                    "rolling_legacy_blocked",
                }
            )
            job.status = (
                AutomationJob.Status.FAILED
                if (no_retry or job.attempts >= job.max_attempts)
                else AutomationJob.Status.QUEUED
            )
            update_fields = ["status", "result", "last_error", "updated_at"]
            if job.status == AutomationJob.Status.QUEUED:
                backoff_seconds = min(600, 30 * (2 ** max(0, int(job.attempts or 1) - 1)))
                job.run_after = timezone.now() + timedelta(seconds=backoff_seconds)
                update_fields.append("run_after")
            if vp_uuid:
                if job.status == AutomationJob.Status.FAILED:
                    VideoProject.objects.filter(id=vp_uuid, workspace_id=job.workspace_id).update(
                        status=VideoProject.Status.FAILED,
                        error_message=job.last_error,
                    )
                else:
                    VideoProject.objects.filter(id=vp_uuid, workspace_id=job.workspace_id).update(
                        status=VideoProject.Status.QUEUED,
                        error_message=f"Attempt {job.attempts}/{job.max_attempts} failed (retrying): {job.last_error}"[:1000],
                    )
            slot_uuid = _parse_uuid((job.payload or {}).get("daily_reel_slot_id"))
            recovered = False
            recovery: dict | None = None
            if (
                slot_uuid
                and job.status == AutomationJob.Status.FAILED
                and job.job_type in {AutomationJob.JobType.RENDER_VIDEO, AutomationJob.JobType.RENDER_IMAGE}
            ):
                if (
                    job.job_type == AutomationJob.JobType.RENDER_VIDEO
                    and (
                        result_dict.get("error_class") == "tamil_validation_failed"
                        or "TAMIL_" in job.last_error
                    )
                ):
                    from apps.publishing.daily_reels import recover_slot_with_alternate_article

                    payload_dict = job.payload or {}
                    failed_aids = list(result_dict.get("failed_article_ids") or [])
                    if not failed_aids:
                        failed_aids = list(payload_dict.get("article_ids") or [])
                    for eid in payload_dict.get("excluded_article_ids") or []:
                        if eid and eid not in failed_aids:
                            failed_aids.append(eid)
                    recovery = recover_slot_with_alternate_article(
                        slot_uuid,
                        failed_article_ids=failed_aids,
                        reason=job.last_error,
                        replacement_attempt=int(payload_dict.get("replacement_attempt") or 0),
                    )
                    recovered = bool(recovery.get("recovered"))
                    if recovered and isinstance(job.result, dict):
                        job.result = {**job.result, "slot_recovery": recovery}
                        if "result" not in update_fields:
                            update_fields.append("result")

                if not recovered:
                    DailyReelSlot.objects.filter(
                        id=slot_uuid,
                        workspace_id=job.workspace_id,
                    ).exclude(
                        status__in=[DailyReelSlot.Status.PUBLISHED, DailyReelSlot.Status.SKIPPED]
                    ).update(
                        status=DailyReelSlot.Status.FAILED,
                        skip_or_error_reason=job.last_error[:500],
                    )
        if succeeded:
            job.save(update_fields=["status", "result", "last_error", "updated_at"])
            return Response({"status": job.status})
        job.save(update_fields=update_fields)
        resp_data = {"status": job.status, "slot_recovered": recovered}
        if recovery is not None:
            resp_data["slot_recovery"] = recovery
        return Response(resp_data)


class WorkerPrepareDailyReelsView(APIView):
    """Internal worker endpoint: materialize 36 daily IST slots and prepare upcoming 2-hour cycle (1 Reel + 2 Images) or legacy batch."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request):
        from apps.publishing.daily_reels import prepare_cycle_content, prepare_daily_batch_reels
        from apps.publishing.models import DailyReelSlot

        raw_dry_run = request.data.get("dry_run", True)
        requested_dry_run = raw_dry_run if isinstance(raw_dry_run, bool) else True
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

        ws_qs = Workspace.objects.filter(automation_paused=False).filter(
            Q(auto_reel_pipeline_enabled=True) | Q(auto_24_7_enabled=True)
        )
        raw_ws_ids = request.data.get("workspace_ids")
        if raw_ws_ids is not None:
            if not isinstance(raw_ws_ids, list):
                return Response({"detail": "workspace_ids must be a list of UUIDs."}, status=status.HTTP_400_BAD_REQUEST)
            parsed_ids = _parse_uuid_list(raw_ws_ids)
            ws_qs = ws_qs.filter(id__in=parsed_ids)

        configured_raw = getattr(settings, "AUTOMATION_WORKSPACE_IDS", None) or []
        cfg_uuids = _parse_uuid_list(list(configured_raw))
        if cfg_uuids:
            ws_qs = ws_qs.filter(id__in=cfg_uuids)

        total_prepared = 0
        summaries = []
        for ws in ws_qs:
            if is_workspace_rolling_24_7(ws) or (
                getattr(ws, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7) == Workspace.ScheduleMode.ROLLING_24_7
                and bool(getattr(ws, "auto_24_7_enabled", False))
            ):
                res = prepare_cycle_content(ws, cycle_index=cycle_idx, dry_run=requested_dry_run)
            else:
                res = prepare_daily_batch_reels(ws, batch=batch, dry_run=requested_dry_run)
            total_prepared += int(res.get("prepared_count") or 0)
            summaries.append(res)

            # Best-effort, DB-throttled (hourly) Instagram analytics refresh so snapshots stay current
            # without impacting minute-level publishing latency or requiring extra worker workflows.
            try:
                from apps.analytics.services import auto_sync_due_instagram_insights

                res["analytics_sync"] = auto_sync_due_instagram_insights(ws)
            except Exception as sync_exc:
                res["analytics_sync"] = {
                    "synced": False,
                    "status": "error",
                    "reason": str(sync_exc)[:180],
                }

        return Response(
            {
                "workspaces_checked": len(summaries),
                "total_prepared": total_prepared,
                "dry_run": is_dry_run_enforced(requested_dry_run),
                "summaries": summaries,
            },
            status=status.HTTP_202_ACCEPTED if total_prepared > 0 else status.HTTP_200_OK,
        )


class WorkerSyncAnalyticsView(APIView):
    """Internal authenticated endpoint for scheduled DB-throttled Instagram analytics snapshot refreshes."""

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request):
        from apps.analytics.services import auto_sync_due_instagram_insights, sync_instagram_insights

        raw_force = request.data.get("force", False)
        force = raw_force if isinstance(raw_force, bool) else False
        try:
            days = max(1, min(90, int(request.data.get("days") or 7)))
        except (TypeError, ValueError):
            days = 7
        try:
            limit = max(1, min(100, int(request.data.get("limit") or 25)))
        except (TypeError, ValueError):
            limit = 25

        ws_qs = Workspace.objects.filter(automation_paused=False)
        raw_ws_ids = request.data.get("workspace_ids")
        if raw_ws_ids is not None:
            if not isinstance(raw_ws_ids, list):
                return Response({"detail": "workspace_ids must be a list of UUIDs."}, status=status.HTTP_400_BAD_REQUEST)
            ws_qs = ws_qs.filter(id__in=_parse_uuid_list(raw_ws_ids))

        configured_raw = getattr(settings, "AUTOMATION_WORKSPACE_IDS", None) or []
        cfg_uuids = _parse_uuid_list(list(configured_raw))
        if cfg_uuids:
            ws_qs = ws_qs.filter(id__in=cfg_uuids)

        results = []
        synced_count = 0
        for ws in ws_qs:
            if force:
                sync_res = sync_instagram_insights(ws, days=days, limit=limit, force=True)
            else:
                sync_res = auto_sync_due_instagram_insights(ws, days=days, limit=limit)
            if sync_res.get("synced"):
                synced_count += 1
            results.append({"workspace_id": str(ws.id), **sync_res})

        return Response(
            {
                "workspaces_checked": len(results),
                "synced_count": synced_count,
                "results": results,
            },
            status=status.HTTP_200_OK,
        )


class WorkerExecuteDuePublishView(APIView):
    """
    Internal authenticated endpoint invoked every minute by Cloudflare scheduler to:
    1) Pre-create Instagram media containers shortly before scheduled slot times.
    2) Execute strictly due, eligible scheduled posts through shared DB locking,
       idempotency, reconciliation, preflight checks, and the 10-Reels/IST-day cap.
    """

    permission_classes = [IsInternalWorker]
    authentication_classes = []

    def post(self, request):
        from apps.publishing.daily_reels import execute_due_scheduled_publishes

        if not is_scheduled_live_env_allowed():
            return Response(
                {
                    "scheduled_live_ready": False,
                    "published_count": 0,
                    "containers_prepared": 0,
                    "skipped_count": 0,
                    "failed_count": 0,
                    "uncertain_count": 0,
                    "results": [],
                    "reason": "Scheduled live publishing environment gates are disabled.",
                },
                status=status.HTTP_200_OK,
            )

        if request.data.get("dry_run") is not False or request.data.get("live_publish_authorized") is not True:
            return Response(
                {
                    "detail": "Direct live execution requires explicit dry_run=false and live_publish_authorized=true.",
                    "error_class": "auth_gate",
                },
                status=status.HTTP_409_CONFLICT,
            )

        try:
            max_publish = max(1, min(5, int(request.data.get("max_publish") or getattr(settings, "MAX_PUBLISH_PER_RUN", 2))))
        except (TypeError, ValueError):
            max_publish = 2
        prepare_containers = bool(request.data.get("prepare_containers", True))
        worker_id = str(request.data.get("worker_id") or "cloudflare-direct")[:80]

        report = execute_due_scheduled_publishes(
            worker_id=worker_id,
            max_publish=max_publish,
            prepare_containers=prepare_containers,
        )
        return Response(report, status=status.HTTP_200_OK)


router = DefaultRouter()
router.register(r"workflows", AutomationWorkflowViewSet, basename="workflow")
router.register(r"executions", AutomationExecutionViewSet, basename="execution")

urlpatterns = [
    path("pause/", AutomationPauseView.as_view(), name="automation-pause"),
    path("resume/", AutomationResumeView.as_view(), name="automation-resume"),
    path("daily-cycle/", DailyPipelineTriggerView.as_view(), name="automation-daily-cycle"),
    path("internal/daily-cycle/", WorkerDailyPipelineTriggerView.as_view(), name="worker-daily-cycle"),
    path("internal/prepare-daily-reels/", WorkerPrepareDailyReelsView.as_view(), name="worker-prepare-daily-reels"),
    path("internal/sync-analytics/", WorkerSyncAnalyticsView.as_view(), name="worker-sync-analytics"),
    path("internal/execute-due-publish/", WorkerExecuteDuePublishView.as_view(), name="worker-execute-due-publish"),
    path("internal/claim/", WorkerClaimJobView.as_view(), name="worker-claim"),
    path("internal/queue-readiness/", WorkerQueueReadinessView.as_view(), name="worker-queue-readiness"),
    path("internal/publish-queue/", WorkerInspectPublishQueueView.as_view(), name="worker-publish-queue"),
    path("internal/jobs/<uuid:job_id>/context/", WorkerJobContextView.as_view(), name="worker-context"),
    path("internal/jobs/<uuid:job_id>/register-media/", WorkerRegisterMediaView.as_view(), name="worker-register-media"),
    path("internal/jobs/<uuid:job_id>/create-draft/", WorkerCreateDraftView.as_view(), name="worker-create-draft"),
    path("internal/jobs/<uuid:job_id>/enqueue-next/", WorkerEnqueueNextView.as_view(), name="worker-enqueue-next"),
    path("internal/jobs/<uuid:job_id>/execute/", WorkerExecuteJobView.as_view(), name="worker-execute"),
    path("internal/jobs/<uuid:job_id>/heartbeat/", WorkerHeartbeatView.as_view(), name="worker-heartbeat"),
    path("internal/jobs/<uuid:job_id>/complete/", WorkerCompleteJobView.as_view(), name="worker-complete"),
    path("", include(router.urls)),
]
