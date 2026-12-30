import uuid
from pathlib import Path
import cloudinary.uploader
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.urls import include, path
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from rest_framework.views import APIView
from apps.ai_agents.services import (
    classify_image_rights,
    generate_video_script,
    is_aggregator_article_url,
    resolve_article_image,
)
from apps.automation.models import AutomationJob
from apps.media.models import MediaAsset
from apps.media.urls import _configure_cloudinary
from apps.news.models import NewsArticle, NewsSummary
from apps.news.rights import (
    apply_image_change_invalidation,
    get_article_effective_rights_status,
    get_article_rights_label,
    record_image_audit,
    record_invalidated_media_asset,
    sync_article_to_video_projects,
)
from apps.workspaces.models import BrandKit
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .broadcast_templates import (
    BROADCAST_TEMPLATES,
    BROADCAST_TEMPLATE_MAP,
    DEFAULT_BRAND_NAME,
    pick_default_template_id,
    sanitize_design_settings,
)
from .models import VideoProject, VideoScene, VoiceConfiguration
from .tamil_narration import (
    detect_foreign_scripts,
    format_foreign_script_error,
    localize_tamil_category,
    normalize_tamil_narration,
    validate_tamil_video_bundle,
    validate_tamil_visual_text,
)


class TamilReelValidationError(ValueError):
    """Raised when Tamil Reel visual, subtitle, or audio fields fail strict script validation."""


def _project_is_published(project: VideoProject) -> bool:
    from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost

    if DailyReelSlot.objects.filter(
        workspace_id=project.workspace_id,
        video_project=project,
        status=DailyReelSlot.Status.PUBLISHED,
    ).exists():
        return True
    slot_draft_published = PublishedPost.objects.filter(
        workspace_id=project.workspace_id,
        draft__isnull=False,
        draft_id=OuterRef("draft_id"),
    )
    scheduled_post_published = PublishedPost.objects.filter(
        workspace_id=project.workspace_id,
        draft__isnull=False,
        draft_id=OuterRef("scheduled_post__draft_id"),
        instagram_account_id=OuterRef("scheduled_post__instagram_account_id"),
    )
    if (
        DailyReelSlot.objects.filter(
            workspace_id=project.workspace_id,
            video_project=project,
        )
        .filter(
            Q(draft__status=ContentDraft.Status.PUBLISHED)
            | Q(scheduled_post__status=ContentDraft.Status.PUBLISHED)
            | (Q(draft_id__isnull=False) & Exists(slot_draft_published))
            | (Q(scheduled_post_id__isnull=False) & Q(scheduled_post__draft_id__isnull=False) & Exists(scheduled_post_published))
        )
        .exists()
    ):
        return True
    if project.output_media_id:
        if ContentDraft.objects.filter(
            workspace_id=project.workspace_id,
            media_assets__id=project.output_media_id,
            status=ContentDraft.Status.PUBLISHED,
        ).exists():
            return True
        if PublishedPost.objects.filter(
            workspace_id=project.workspace_id,
            draft__media_assets__id=project.output_media_id,
        ).exists():
            return True
    return False


def _validate_existing_tamil_project(
    project: VideoProject,
    scenes: list[VideoScene],
    *,
    require_narration_script: bool = False,
) -> dict:
    proj_ds = project.design_settings if isinstance(project.design_settings, dict) else {}
    scene_dicts = [
        {
            "headline": s.headline or "",
            "on_screen_text": s.on_screen_text or "",
            "narration_text": s.narration_text or "",
            "source_credit": s.source_credit or "",
        }
        for s in scenes
    ]
    bundle = validate_tamil_video_bundle(
        scenes=scene_dicts,
        narration_script=project.narration_script or "",
        opening_hook=project.opening_hook or "",
        ticker=str(proj_ds.get("ticker_text") or ""),
        subtitles_srt=project.subtitles_srt or "",
        require_opening_hook=False,
        require_narration_script=require_narration_script,
    )
    title_foreign = detect_foreign_scripts(project.title or "", expected_lang="ta")
    if title_foreign:
        msg = f"title: {format_foreign_script_error(title_foreign)}"
        bundle["field_errors"].setdefault("title", []).append(msg)
        if msg not in bundle["errors"]:
            bundle["errors"].append(msg)
        for h in title_foreign:
            if h not in bundle["foreign_script_hits"]:
                bundle["foreign_script_hits"].append(h)
        bundle["is_valid"] = False
    return bundle

ALLOWED_VIDEO_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_VIDEO_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp"}
MAX_VIDEO_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_UPLOAD_IMAGE_PIXELS = 40_000_000


def _build_article_image_status(project: VideoProject) -> list[dict]:
    report = project.ffprobe_report if isinstance(project.ffprobe_report, dict) else {}
    diags = report.get("image_diagnostics") if isinstance(report.get("image_diagnostics"), list) else []
    diag_by_article: dict[str, dict] = {}
    diag_by_url: dict[str, dict] = {}
    any_download_failed = False
    for d in diags:
        if isinstance(d, dict):
            a_id = str(d.get("source_article_id") or d.get("article_id") or "").strip()
            s_url = str(d.get("source_url") or "").strip()
            if a_id:
                diag_by_article[a_id] = d
            if s_url:
                diag_by_url[s_url] = d
            if str(d.get("status") or "").startswith("fallback_") or d.get("status") == "download_failed":
                if s_url or a_id:
                    any_download_failed = True

    items: list[dict] = []
    for art in project.source_articles.all():
        url = (art.image_url or "").strip()
        lic = (art.image_license or "").strip()
        art_source = (getattr(art, "image_source", "") or "").strip()
        art_credit = (getattr(art, "image_credit", "") or "").strip()
        art_lic_type = (getattr(art, "image_license_type", "") or "").strip()
        art_text_only = bool(getattr(art, "text_only_approved", False))
        eff_rights = get_article_effective_rights_status(art)
        rights_label = get_article_rights_label(art)
        matched_diag = diag_by_article.get(str(art.id)) or (diag_by_url.get(url) if url else None)
        rendered = bool(matched_diag and (matched_diag.get("rendered") or matched_diag.get("status") in ("rendered", "downloaded")))

        if art_text_only and (not url or eff_rights == "text_only_approved"):
            img_status = "text_only_approved"
            diag_status = "text_only_approved"
            rights_status = "text_only_approved"
            reason = getattr(art, "text_only_reason", "") or "Text-only news coverage explicitly approved."
        elif eff_rights == "rejected":
            img_status = "rights_rejected"
            diag_status = "rights_rejected"
            rights_status = "rejected"
            reason = "Image rights were rejected; replace the photo or approve text-only coverage."
        elif not url:
            if is_aggregator_article_url(art.canonical_url):
                img_status = "restricted"
                diag_status = "restricted"
                rights_status = "missing"
                reason = "Aggregator wrapper URL (e.g. Google News) hides direct publisher photo metadata; upload a licensed photo manually."
            else:
                img_status = "missing"
                diag_status = "missing"
                rights_status = "missing"
                reason = "No image URL was extracted from the RSS feed or article record."
        elif not url.startswith("https://"):
            img_status = "insecure_url"
            diag_status = "download_failed"
            rights_status = "missing"
            reason = "Image URL is not HTTPS and is blocked by the worker for security."
        else:
            rights_status = eff_rights
            img_status = "available"
            if rendered:
                diag_status = "rendered"
                reason = ""
            elif matched_diag and matched_diag.get("status") in ("download_failed", "fallback_timeout", "fallback_download_failed", "fallback_invalid_format", "fallback_ineligible_url", "fallback_og_failed"):
                diag_status = "download_failed"
                reason = str(matched_diag.get("reason") or "Worker failed to download or decode the image.")
            elif matched_diag and str(matched_diag.get("status") or "").startswith("fallback_http_"):
                diag_status = "download_failed"
                reason = str(matched_diag.get("reason") or "Image server rejected the worker download request.")
            elif rights_status == "rights_pending":
                diag_status = "rights_pending"
                reason = "Image URL found, but editorial/licensing rights are pending verification before automatic publishing."
            else:
                diag_status = "found"
                reason = ""

        items.append({
            "article_id": str(art.id),
            "title": art.title[:120],
            "publisher": art.publisher_name,
            "has_image": img_status == "available",
            "image_url": url if url.startswith("https://") else "",
            "image_source": art_source,
            "image_credit": art_credit,
            "image_license": lic,
            "image_license_type": art_lic_type,
            "rights_status": rights_status,
            "rights_label": rights_label,
            "text_only_approved": art_text_only,
            "status": img_status,
            "diagnostic_status": diag_status,
            "rendered": rendered,
            "any_download_failed": any_download_failed,
            "reason": reason,
        })
    return items

from .voice_defaults import (
    ALLOWED_LANGUAGES,
    DEFAULT_EDGE_VOICE_PRESETS,
    DEFAULT_VOICE_IDS_BY_LANG,
    ensure_workspace_default_voices,
    pick_workspace_default_voice_config,
)


def _pick_default_voice_config(workspace, language: str) -> VoiceConfiguration | None:
    """Deterministically select the workspace's preferred default voice for a language."""
    return pick_workspace_default_voice_config(workspace, language)


def _ensure_workspace_default_voices(workspace) -> None:
    """Idempotently seed standard Edge TTS voice presets for a workspace."""
    ensure_workspace_default_voices(workspace)


def _find_latest_render_job(project: VideoProject) -> AutomationJob | None:
    """SQLite- and PostgreSQL-safe lookup for the latest render_video job targeting this project."""
    pid = str(project.id)
    jobs = (
        AutomationJob.objects.filter(
            workspace_id=project.workspace_id,
            job_type=AutomationJob.JobType.RENDER_VIDEO,
        )
        .order_by("-created_at")[:50]
    )
    for job in jobs:
        if str((job.payload or {}).get("video_project_id") or "") == pid:
            return job
    return None


def _find_active_render_job(project: VideoProject) -> AutomationJob | None:
    """Return an active queued/leased render_video job for this project if one exists."""
    pid = str(project.id)
    jobs = (
        AutomationJob.objects.filter(
            workspace_id=project.workspace_id,
            job_type=AutomationJob.JobType.RENDER_VIDEO,
            status__in=[AutomationJob.Status.QUEUED, AutomationJob.Status.LEASED],
        )
        .order_by("-created_at")[:50]
    )
    for job in jobs:
        if str((job.payload or {}).get("video_project_id") or "") == pid:
            return job
    return None


def _serialize_job(job: AutomationJob | None) -> dict | None:
    if not job:
        return None
    return {
        "id": str(job.id),
        "status": job.status,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "last_error": job.last_error,
        "dry_run": bool((job.payload or {}).get("dry_run", True)),
        "schedule": bool((job.payload or {}).get("schedule", False)),
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


def _validate_articles_for_reel(articles: list[NewsArticle]) -> str | None:
    """Enforce editorial approval and sensitive-story safety checks before Reel creation or render."""
    for art in articles:
        if art.editorial_status == NewsArticle.EditorialStatus.REJECTED:
            return f"Article '{art.title[:80]}' is rejected and cannot be used to generate a Reel."
        if art.is_sensitive and art.editorial_status != NewsArticle.EditorialStatus.APPROVED:
            return (
                f"Sensitive article '{art.title[:80]}' requires explicit editorial approval "
                "before generating or rendering a Reel."
            )
        if art.editorial_status != NewsArticle.EditorialStatus.APPROVED:
            return (
                f"Article '{art.title[:80]}' is not approved yet. "
                "Approve it in Editorial Newsroom before generating a Reel."
            )
    return None


def _build_deterministic_scenes(articles: list[NewsArticle], language: str, target_seconds: int) -> dict:
    """
    Build a strictly factual Reel script directly from saved article headlines,
    summaries, key facts, and publisher attribution without inventing claims.
    Used only when GEMINI_API_KEY is absent or Gemini fails/is rate-limited.
    """
    lang = language if language in ALLOWED_LANGUAGES else "en"
    summaries = {
        s.article_id: s
        for s in NewsSummary.objects.filter(article_id__in=[a.id for a in articles], language=lang)
    }
    labels = {
        "en": {"hook": "Verified News Update", "facts": "Key Facts", "closing": "Verified via"},
        "ta": {"hook": "சரிபார்க்கப்பட்ட செய்தி", "facts": "முக்கிய விவரங்கள்", "closing": "ஆதாரம்"},
        "hi": {"hook": "सत्यापित समाचार अपडेट", "facts": "मुख्य बिंदु", "closing": "स्रोत"},
    }[lang]

    scenes: list[dict] = []
    narration_parts: list[str] = []
    primary = articles[0]
    primary_summary = summaries.get(primary.id)
    primary_headline = (primary_summary.headline if primary_summary and primary_summary.headline else primary.title).strip()
    opening_hook = primary_headline[:180]

    for art in articles[:6]:
        s = summaries.get(art.id)
        headline = (s.headline if s and s.headline else art.title).strip()[:200]
        summary_text = (s.summary if s and s.summary else art.excerpt or art.title).strip()
        key_facts = [str(f).strip() for f in (s.key_facts if s and isinstance(s.key_facts, list) else []) if str(f).strip()]
        credit = (art.publisher_name or "Verified Source")[:180]

        if len(articles) == 1:
            # Split single article into crisp 3-scene vertical Reel: Headline -> Summary/Facts -> Attribution
            hook_narr = f"{headline}."
            if lang == "ta":
                cat_label = localize_tamil_category(art.category)
                credit_ta = normalize_tamil_narration(credit)
                credit_ok, _, _ = validate_tamil_visual_text(
                    credit_ta, field_name="source_credit", min_tamil_chars=1, allow_empty=False
                )
                hook_on_screen = f"{labels['hook']} · {cat_label}"
                closing_headline = f"{labels['closing']} {credit_ta}" if credit_ok else labels["closing"]
                closing_on_screen = f"{cat_label} · {credit_ta}" if credit_ok else f"{cat_label} · {labels['closing']}"
                closing_credit_spoken = credit_ta if credit_ok else ""
            else:
                hook_on_screen = f"{labels['hook']} · {art.category.replace('_', ' ').title()}"
                closing_headline = f"{labels['closing']} {credit}"
                closing_on_screen = f"{art.category.replace('_', ' ').title()} · {credit}"
                closing_credit_spoken = credit
            scenes.append({
                "source_article_id": str(art.id),
                "headline": headline,
                "on_screen_text": hook_on_screen,
                "narration_text": hook_narr,
                "visual_instruction": "Vertical headline plate with category accent and subtle slow zoom",
                "duration_seconds": max(4.0, round(target_seconds * 0.28, 1)),
                "source_credit": credit,
            })
            narration_parts.append(hook_narr)

            detail_text = summary_text[:360] if summary_text else headline
            if key_facts:
                on_screen_detail = " • ".join(key_facts[:2])[:260]
            else:
                on_screen_detail = summary_text[:220]
            scenes.append({
                "source_article_id": str(art.id),
                "headline": labels["facts"],
                "on_screen_text": on_screen_detail,
                "narration_text": detail_text,
                "visual_instruction": "Vertical editorial summary plate with crisp wrapped Unicode text",
                "duration_seconds": max(6.0, round(target_seconds * 0.48, 1)),
                "source_credit": credit,
            })
            narration_parts.append(detail_text)

            closing_base = f"{labels['closing']} {closing_credit_spoken}".strip() if closing_credit_spoken else labels["closing"]
            closing_narr = (
                f"{closing_base}."
                + (f" {key_facts[0]}" if key_facts and len(key_facts) > 2 else "")
            ).strip()
            scenes.append({
                "source_article_id": str(art.id),
                "headline": closing_headline,
                "on_screen_text": closing_on_screen,
                "narration_text": closing_narr,
                "visual_instruction": "Branded attribution closing card with source credit",
                "duration_seconds": max(4.0, round(target_seconds * 0.24, 1)),
                "source_credit": credit,
            })
            narration_parts.append(closing_narr)
        else:
            per_dur = max(4.0, round(target_seconds / max(1, len(articles[:6])), 1))
            narr = f"{headline}. {summary_text[:180]}".strip()
            scenes.append({
                "source_article_id": str(art.id),
                "headline": headline,
                "on_screen_text": summary_text[:180],
                "narration_text": narr,
                "visual_instruction": "Vertical multi-headline bulletin plate with slow zoom",
                "duration_seconds": per_dur,
                "source_credit": credit,
            })
            narration_parts.append(narr)

    narration_script = " ".join(part for part in narration_parts if part).strip()
    if lang == "ta" and narration_script:
        from apps.ai_agents.services import has_meaningful_tamil_script
        from .tamil_narration import is_confirmed_breaking_news, prepare_tamil_reel_narration

        # Only wrap with Tamil anchor intro/outro when the article content itself
        # is already in Tamil, so untranslated English stories still fail lines 834/853.
        if has_meaningful_tamil_script(narration_script, min_chars=12):
            is_breaking = any(
                is_confirmed_breaking_news(
                    category=getattr(a, "category", "") or "",
                    verification_status=getattr(a, "verification_status", "") or "",
                )
                for a in articles[:6]
            )
            prepared = prepare_tamil_reel_narration(
                narration_script,
                is_breaking=is_breaking,
                include_intro=False,
                include_outro=True,
                min_tamil_chars=12,
            )
            narration_script = prepared["script"]

    return {
        "opening_hook": opening_hook,
        "narration_script": narration_script,
        "scenes": scenes,
    }


def _format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _build_draft_srt(narration_text: str, duration_seconds: float, words_per_cue: int = 8) -> str:
    words = [w for w in narration_text.split() if w.strip()]
    if not words:
        return ""
    chunks = [" ".join(words[i:i + words_per_cue]) for i in range(0, len(words), words_per_cue)]
    total_chars = max(1, sum(len(c) for c in chunks))
    cursor = 0.0
    lines: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        share = (len(chunk) / total_chars) * max(1.0, duration_seconds)
        end = min(max(1.0, duration_seconds), cursor + max(0.8, share))
        lines.append(f"{idx}\n{_format_srt_timestamp(cursor)} --> {_format_srt_timestamp(end)}\n{chunk}\n")
        cursor = end
    return "\n".join(lines)


class VideoSceneSerializer(serializers.ModelSerializer):
    source_article_id = serializers.UUIDField(source="source_article.id", read_only=True, allow_null=True)
    source_article_title = serializers.CharField(source="source_article.title", read_only=True, default="")
    source_article_publisher = serializers.CharField(source="source_article.publisher_name", read_only=True, default="")
    source_article_category = serializers.CharField(source="source_article.category", read_only=True, default="")
    source_article_image_url = serializers.SerializerMethodField()
    source_article_image_source = serializers.CharField(source="source_article.image_source", read_only=True, default="")
    source_article_image_credit = serializers.CharField(source="source_article.image_credit", read_only=True, default="")
    source_article_image_license = serializers.CharField(source="source_article.image_license", read_only=True, default="")
    source_article_image_license_type = serializers.CharField(source="source_article.image_license_type", read_only=True, default="")
    source_article_image_rights = serializers.SerializerMethodField()
    source_article_image_rights_label = serializers.SerializerMethodField()
    source_article_text_only_approved = serializers.BooleanField(source="source_article.text_only_approved", read_only=True, default=False)

    class Meta:
        model = VideoScene
        fields = "__all__"

    def get_source_article_image_url(self, obj: VideoScene) -> str:
        art = obj.source_article
        if not art:
            return ""
        url = (art.image_url or "").strip()
        return url if url.startswith("https://") else ""

    def get_source_article_image_rights(self, obj: VideoScene) -> str:
        art = obj.source_article
        if not art:
            return "missing"
        return get_article_effective_rights_status(art)

    def get_source_article_image_rights_label(self, obj: VideoScene) -> str:
        art = obj.source_article
        if not art:
            return "Missing photo"
        return get_article_rights_label(art)


class VideoProjectSerializer(serializers.ModelSerializer):
    scenes = VideoSceneSerializer(many=True, read_only=True)
    output_media_url = serializers.CharField(source="output_media.url", read_only=True, default="")
    voice_name = serializers.CharField(source="voice_config.name", read_only=True, default="")
    voice_id = serializers.CharField(source="voice_config.voice_id", read_only=True, default="")
    source_article_ids = serializers.SerializerMethodField()
    available_article_images = serializers.SerializerMethodField()
    article_image_status = serializers.SerializerMethodField()
    image_diagnostics = serializers.SerializerMethodField()
    requires_rerender = serializers.SerializerMethodField()
    rerender_reason = serializers.SerializerMethodField()
    image_changed_at = serializers.SerializerMethodField()
    synced_article_images = serializers.SerializerMethodField()
    text_only_approved = serializers.SerializerMethodField()
    active_job = serializers.SerializerMethodField()

    class Meta:
        model = VideoProject
        fields = "__all__"
        extra_kwargs = {"workspace": {"required": False}}

    def validate_template_id(self, value: str) -> str:
        cleaned = (value or "").strip().lower()
        if cleaned and cleaned not in BROADCAST_TEMPLATE_MAP:
            raise serializers.ValidationError(
                f"Unknown video template '{cleaned}'. Choose from: {', '.join(BROADCAST_TEMPLATE_MAP.keys())}."
            )
        return cleaned or "modern_news"

    def validate_design_settings(self, value):
        return sanitize_design_settings(value)

    def get_source_article_ids(self, obj: VideoProject) -> list[str]:
        return [str(aid) for aid in obj.source_articles.values_list("id", flat=True)]

    def get_available_article_images(self, obj: VideoProject) -> list[dict]:
        items: list[dict] = []
        for art in obj.source_articles.all():
            url = (art.image_url or "").strip()
            if url and url.startswith("https://"):
                items.append({
                    "article_id": str(art.id),
                    "url": url,
                    "title": art.title[:120],
                    "publisher": art.publisher_name,
                    "image_source": getattr(art, "image_source", "") or "",
                    "image_credit": getattr(art, "image_credit", "") or "",
                    "license": art.image_license or "",
                    "license_type": getattr(art, "image_license_type", "") or "",
                    "rights_status": get_article_effective_rights_status(art),
                    "rights_label": get_article_rights_label(art),
                })
        return items

    def get_article_image_status(self, obj: VideoProject) -> list[dict]:
        return _build_article_image_status(obj)

    def get_image_diagnostics(self, obj: VideoProject) -> list[dict]:
        report = obj.ffprobe_report if isinstance(obj.ffprobe_report, dict) else {}
        diags = report.get("image_diagnostics")
        return diags if isinstance(diags, list) else []

    def get_requires_rerender(self, obj: VideoProject) -> bool:
        ds = obj.design_settings if isinstance(obj.design_settings, dict) else {}
        return bool(ds.get("requires_rerender", False))

    def get_rerender_reason(self, obj: VideoProject) -> str:
        ds = obj.design_settings if isinstance(obj.design_settings, dict) else {}
        return str(ds.get("rerender_reason") or "")

    def get_image_changed_at(self, obj: VideoProject) -> str:
        ds = obj.design_settings if isinstance(obj.design_settings, dict) else {}
        return str(ds.get("image_changed_at") or "")

    def get_synced_article_images(self, obj: VideoProject) -> dict:
        ds = obj.design_settings if isinstance(obj.design_settings, dict) else {}
        val = ds.get("synced_article_images")
        return val if isinstance(val, dict) else {}

    def get_text_only_approved(self, obj: VideoProject) -> bool:
        ds = obj.design_settings if isinstance(obj.design_settings, dict) else {}
        return bool(ds.get("text_only_approved", False))

    def get_active_job(self, obj: VideoProject) -> dict | None:
        return _serialize_job(_find_latest_render_job(obj))


class VideoTemplatesView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response({"results": BROADCAST_TEMPLATES})


class VoiceConfigurationSerializer(serializers.ModelSerializer):
    class Meta:
        model = VoiceConfiguration
        fields = "__all__"
        extra_kwargs = {"workspace": {"required": False}}


class VoiceConfigurationViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = VoiceConfigurationSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(VoiceConfiguration.objects.all()).order_by("language", "name")

    def list(self, request, *args, **kwargs):
        workspace = self.resolve_workspace(require_write_role=False)
        _ensure_workspace_default_voices(workspace)
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer):
        workspace = self.resolve_workspace(require_write_role=True)
        serializer.save(workspace=workspace)


class VideoSceneAccessPermission(permissions.BasePermission):
    """Restrict VideoScene edits/reads to members/editors of the parent VideoProject's workspace."""

    def has_object_permission(self, request, view, obj):
        from apps.workspaces.models import WorkspaceMember
        roles = (
            WorkspaceMember.Role.values
            if request.method in permissions.SAFE_METHODS
            else [WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR]
        )
        return WorkspaceMember.objects.filter(
            workspace_id=obj.project.workspace_id,
            user=request.user,
            role__in=roles,
        ).exists()


class VideoSceneViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = VideoSceneSerializer
    permission_classes = [permissions.IsAuthenticated, VideoSceneAccessPermission]

    def get_queryset(self):
        ws_ids = list(self.get_workspace_ids())
        return VideoScene.objects.select_related("project").filter(project__workspace_id__in=ws_ids).order_by("order_index")

    def perform_create(self, serializer):
        project = serializer.validated_data["project"]
        self.resolve_workspace(explicit_workspace=project.workspace, require_write_role=True)
        src_art = serializer.validated_data.get("source_article")
        if src_art and src_art.workspace_id != project.workspace_id:
            raise serializers.ValidationError({"source_article": "Selected article does not belong to this workspace."})
        if str(project.language or "").strip().lower() == "ta":
            bundle = validate_tamil_video_bundle(
                scenes=[
                    {
                        "headline": serializer.validated_data.get("headline", ""),
                        "on_screen_text": serializer.validated_data.get("on_screen_text", ""),
                        "narration_text": serializer.validated_data.get("narration_text", ""),
                        "source_credit": serializer.validated_data.get("source_credit", ""),
                    }
                ],
                require_narration_script=False,
            )
            if not bundle["is_valid"]:
                raise serializers.ValidationError(bundle["field_errors"] or {"detail": bundle["errors"]})
        serializer.save()

    def perform_update(self, serializer):
        project = serializer.instance.project
        src_art = serializer.validated_data.get("source_article")
        if src_art and src_art.workspace_id != project.workspace_id:
            raise serializers.ValidationError({"source_article": "Selected article does not belong to this workspace."})
        if str(project.language or "").strip().lower() == "ta":
            inst = serializer.instance
            vd = serializer.validated_data
            bundle = validate_tamil_video_bundle(
                scenes=[
                    {
                        "headline": vd.get("headline", inst.headline),
                        "on_screen_text": vd.get("on_screen_text", inst.on_screen_text),
                        "narration_text": vd.get("narration_text", inst.narration_text),
                        "source_credit": vd.get("source_credit", inst.source_credit),
                    }
                ],
                require_narration_script=False,
            )
            if not bundle["is_valid"]:
                raise serializers.ValidationError(bundle["field_errors"] or {"detail": bundle["errors"]})
        serializer.save()


class VoicePreviewView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def post(self, request):
        text = (request.data.get("text") or "NewsPilot AI daily briefing preview.").strip()[:240]
        voice_id = (request.data.get("voice_id") or "en-IN-NeerjaNeural").strip()
        provider = settings.TTS_PROVIDER
        return Response({
            "provider": provider,
            "voice_id": voice_id,
            "preview_text": text,
            "notice": (
                "Edge TTS is configured for development/testing preview only. "
                "Real voice synthesis and MP4 encoding run via workers/video_worker.py."
            ),
        })


class VideoProjectViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = VideoProjectSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(
            VideoProject.objects.select_related("output_media", "voice_config").prefetch_related(
                "scenes__source_article", "source_articles"
            )
        ).order_by("-created_at")

    def perform_create(self, serializer):
        workspace = self.resolve_workspace(require_write_role=True)
        serializer.save(workspace=workspace)

    def perform_update(self, serializer):
        voice_config = serializer.validated_data.get("voice_config")
        if voice_config and voice_config.workspace_id != serializer.instance.workspace_id:
            raise serializers.ValidationError({"voice_config": "Selected voice does not belong to this workspace."})
        # Merge incoming design_settings cleanly with existing saved overrides
        save_kwargs = {"workspace": serializer.instance.workspace}
        merged_ds = dict(serializer.instance.design_settings or {})
        if "design_settings" in serializer.validated_data:
            existing_ds = dict(serializer.instance.design_settings or {})
            prev_text_only = bool(existing_ds.get("text_only_approved", False))
            merged = dict(existing_ds)
            merged.update(serializer.validated_data["design_settings"])
            new_text_only = bool(merged.get("text_only_approved", False))
            has_render = bool(
                serializer.instance.output_media_id
                or serializer.instance.status == VideoProject.Status.COMPLETED
                or (
                    isinstance(serializer.instance.ffprobe_report, dict)
                    and serializer.instance.ffprobe_report.get("image_diagnostics")
                )
            )
            if prev_text_only != new_text_only and has_render:
                merged["requires_rerender"] = True
                merged["rerender_reason"] = (
                    "Text-only coverage setting changed. Re-render required before publishing."
                )
                merged["image_changed_at"] = timezone.now().isoformat()
                if serializer.instance.output_media_id:
                    record_invalidated_media_asset(merged, serializer.instance.output_media_id)
            save_kwargs["design_settings"] = merged
            merged_ds = merged

        vd = serializer.validated_data
        effective_lang = str(vd.get("language") or serializer.instance.language or "en").strip().lower()
        if effective_lang == "ta":
            inst = serializer.instance
            bundle = validate_tamil_video_bundle(
                narration_script=vd.get("narration_script", inst.narration_script or ""),
                opening_hook=vd.get("opening_hook", inst.opening_hook or ""),
                ticker=str(merged_ds.get("ticker_text") or ""),
                subtitles_srt=vd.get("subtitles_srt", inst.subtitles_srt or ""),
                require_narration_script=False,
            )
            title_val = vd.get("title", inst.title or "")
            title_foreign = detect_foreign_scripts(title_val, expected_lang="ta")
            if title_foreign:
                bundle["field_errors"].setdefault("title", []).append(
                    f"title: {format_foreign_script_error(title_foreign)}"
                )
                bundle["is_valid"] = False
            if not bundle["is_valid"]:
                raise serializers.ValidationError(bundle["field_errors"] or {"detail": bundle["errors"]})
        serializer.save(**save_kwargs)

    def _enqueue_render(
        self,
        project: VideoProject,
        *,
        dry_run: bool = True,
        target_draft_id: str | None = None,
    ) -> Response:
        scenes = list(project.scenes.order_by("order_index"))
        if not scenes:
            return Response(
                {"detail": "Add at least one scene before rendering a video."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        narration = (project.narration_script or "").strip()
        if not narration:
            narration = " ".join((s.narration_text or "").strip() for s in scenes if (s.narration_text or "").strip()).strip()
            if not narration:
                return Response(
                    {"detail": "Narration script is empty. Enter narration text before rendering."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            project.narration_script = narration
            project.save(update_fields=["narration_script", "updated_at"])

        linked_articles = list(project.source_articles.all())
        if linked_articles:
            safety_error = _validate_articles_for_reel(linked_articles)
            if safety_error:
                return Response({"detail": safety_error}, status=status.HTTP_409_CONFLICT)

        if str(project.language or "").strip().lower() == "ta":
            validation = _validate_existing_tamil_project(
                project, scenes, require_narration_script=False
            )
            if not validation["is_valid"]:
                if _project_is_published(project):
                    return Response(
                        {
                            "detail": (
                                "Published Tamil Reel cannot be automatically regenerated; "
                                "create a new draft instead."
                            ),
                            "field_errors": validation["field_errors"],
                        },
                        status=status.HTTP_409_CONFLICT,
                    )
                if not linked_articles or not getattr(settings, "GEMINI_API_KEY", "").strip():
                    return Response(
                        {
                            "detail": (
                                "Tamil Reel validation failed before rendering: "
                                + " ".join(validation["errors"])[:300]
                            ),
                            "field_errors": validation["field_errors"],
                        },
                        status=status.HTTP_409_CONFLICT,
                    )
                try:
                    regen = generate_video_script(
                        project.workspace,
                        linked_articles,
                        language="ta",
                        target_seconds=project.target_duration_seconds,
                    )
                    article_by_id = {str(a.id): a for a in linked_articles}
                    regen_scenes = []
                    for s_idx, s in enumerate(regen.scenes):
                        matched_art = article_by_id.get(str(getattr(s, "article_id", "") or "").strip())
                        if matched_art is None:
                            matched_art = linked_articles[0] if len(linked_articles) == 1 else (
                                linked_articles[s_idx] if s_idx < len(linked_articles) else None
                            )
                        regen_scenes.append({
                            "source_article": matched_art,
                            "headline": str(s.headline or "")[:200],
                            "on_screen_text": str(s.on_screen_text or ""),
                            "narration_text": str(s.narration_text or ""),
                            "visual_instruction": str(s.visual_instruction or "")[:255],
                            "duration_seconds": float(s.duration_seconds or 5.0),
                            "source_credit": str(
                                s.source_credit
                                or (matched_art.publisher_name if matched_art else linked_articles[0].publisher_name)
                            )[:180],
                        })
                    regen_srt = _build_draft_srt(regen.narration_script, float(project.target_duration_seconds or 30))
                    regen_bundle = validate_tamil_video_bundle(
                        scenes=regen_scenes,
                        narration_script=regen.narration_script,
                        opening_hook=regen.opening_hook,
                        ticker="",
                        subtitles_srt=regen_srt,
                        require_opening_hook=True,
                        require_narration_script=True,
                    )
                    if not regen_bundle["is_valid"]:
                        raise TamilReelValidationError(" ".join(regen_bundle["errors"]))
                    with transaction.atomic():
                        project.scenes.all().delete()
                        new_scene_objs: list[VideoScene] = []
                        for idx, rs in enumerate(regen_scenes, start=1):
                            new_scene_objs.append(
                                VideoScene.objects.create(
                                    project=project,
                                    source_article=rs["source_article"],
                                    order_index=idx,
                                    headline=rs["headline"],
                                    on_screen_text=rs["on_screen_text"],
                                    narration_text=rs["narration_text"],
                                    visual_instruction=rs["visual_instruction"],
                                    duration_seconds=rs["duration_seconds"],
                                    source_credit=rs["source_credit"],
                                )
                            )
                        project.opening_hook = regen.opening_hook
                        project.narration_script = regen.narration_script
                        project.subtitles_srt = regen_srt
                        if detect_foreign_scripts(project.title or "", expected_lang="ta"):
                            project.title = (regen_scenes[0]["headline"] or regen.opening_hook)[:200]
                        project.save(update_fields=["title", "opening_hook", "narration_script", "subtitles_srt", "updated_at"])
                        scenes = new_scene_objs
                except Exception as exc:
                    return Response(
                        {
                            "detail": (
                                "Tamil Reel validation failed and bounded Gemini regeneration could not repair all scenes: "
                                + str(exc)[:260]
                            ),
                            "field_errors": validation["field_errors"],
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

        existing = _find_active_render_job(project)
        if existing:
            return Response(
                {
                    "detail": "A video render job is already queued or running for this project.",
                    "already_queued": True,
                    "job_id": str(existing.id),
                    "job_status": existing.status,
                },
                status=status.HTTP_409_CONFLICT,
            )

        raw_tpl_id = str(project.template_id or "").strip().lower()
        resolved_tpl_id = (
            raw_tpl_id
            if raw_tpl_id in BROADCAST_TEMPLATE_MAP
            else pick_default_template_id(
                project.language,
                video_type=project.video_type,
                category=linked_articles[0].category if linked_articles else "",
            )
        )
        all_articles_text_only = bool(linked_articles) and all(
            bool(getattr(a, "text_only_approved", False)) for a in linked_articles
        )
        proj_ds = project.design_settings if isinstance(project.design_settings, dict) else {}
        effective_text_only = bool(proj_ds.get("text_only_approved", False)) or all_articles_text_only
        job_payload: dict = {
            "video_project_id": str(project.id),
            "article_ids": [str(a.id) for a in linked_articles],
            "language": project.language,
            "template_id": resolved_tpl_id,
            "text_only_approved": effective_text_only,
            "dry_run": bool(dry_run),
            "schedule": False,
        }
        if target_draft_id:
            from apps.publishing.models import ContentDraft
            try:
                draft_uuid = uuid.UUID(str(target_draft_id).strip())
            except (TypeError, ValueError, AttributeError):
                return Response({"detail": "Invalid draft_id UUID."}, status=status.HTTP_400_BAD_REQUEST)
            if not ContentDraft.objects.filter(id=draft_uuid, workspace=project.workspace).exists():
                return Response({"detail": "Target draft not found in this workspace."}, status=status.HTTP_404_NOT_FOUND)
            job_payload["target_draft_id"] = str(draft_uuid)
        job = AutomationJob.objects.create(
            workspace=project.workspace,
            job_type=AutomationJob.JobType.RENDER_VIDEO,
            status=AutomationJob.Status.QUEUED,
            payload=job_payload,
            idempotency_key=f"render-video-{project.id}-{uuid.uuid4().hex[:8]}",
            run_after=timezone.now(),
        )
        project.status = VideoProject.Status.QUEUED
        project.progress_percent = 0
        project.error_message = ""
        project.save(update_fields=["status", "progress_percent", "error_message", "updated_at"])
        return Response(
            {
                "queued": True,
                "job_id": str(job.id),
                "project_status": project.status,
                "progress_percent": project.progress_percent,
                "dry_run": bool(dry_run),
                "schedule": False,
                "job": _serialize_job(job),
            },
            status=status.HTTP_202_ACCEPTED,
        )

    @action(detail=False, methods=["post"])
    def generate(self, request):
        workspace = self.resolve_workspace(require_write_role=True)
        _ensure_workspace_default_voices(workspace)

        article_ids = request.data.get("article_ids") or []
        if not isinstance(article_ids, list) or not article_ids:
            return Response({"detail": "Select at least one approved article."}, status=status.HTTP_400_BAD_REQUEST)

        language = str(request.data.get("language") or "en").strip().lower()
        if language not in ALLOWED_LANGUAGES:
            return Response({"detail": "Language must be 'en', 'ta', or 'hi'."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            raw_target = int(request.data.get("target_duration_seconds", 30))
        except (TypeError, ValueError):
            raw_target = 30
        target_seconds = max(10, min(raw_target, settings.MAX_VIDEO_DURATION_SECONDS))

        from apps.publishing.daily_reels import count_video_projects_today_ist, get_overnight_render_reserve

        check_now = timezone.now()
        today_count = count_video_projects_today_ist(workspace, now=check_now)
        overnight_reserve = get_overnight_render_reserve(workspace, now=check_now)["videos"]
        effective_manual_cap = max(0, settings.MAX_VIDEOS_DAILY - overnight_reserve)
        if today_count >= settings.MAX_VIDEOS_DAILY:
            return Response(
                {"detail": f"Daily free-tier video limit reached ({settings.MAX_VIDEOS_DAILY}/day)."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        if overnight_reserve > 0 and today_count >= effective_manual_cap:
            return Response(
                {
                    "detail": (
                        f"Daily video render capacity is reserved for overnight 24/7 rolling cycle preparation "
                        f"({today_count}/{settings.MAX_VIDEOS_DAILY} used; {overnight_reserve} reserved). "
                        "Retry after 00:00 IST quota reset."
                    ),
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        valid_article_uuids: list[uuid.UUID] = []
        for aid in article_ids:
            try:
                valid_article_uuids.append(uuid.UUID(str(aid).strip()))
            except (TypeError, ValueError, AttributeError):
                continue
        if not valid_article_uuids:
            return Response(
                {"detail": "No valid article UUIDs provided."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        articles = list(NewsArticle.objects.filter(id__in=valid_article_uuids, workspace=workspace))
        if not articles:
            return Response(
                {"detail": "No matching articles found in the active workspace."},
                status=status.HTTP_404_NOT_FOUND,
            )

        safety_error = _validate_articles_for_reel(articles)
        if safety_error:
            return Response({"detail": safety_error}, status=status.HTTP_409_CONFLICT)

        voice_config = None
        voice_config_id = request.data.get("voice_config")
        if voice_config_id:
            try:
                voice_uuid = uuid.UUID(str(voice_config_id).strip())
            except (TypeError, ValueError, AttributeError):
                return Response(
                    {"detail": "Selected voice configuration ID is not a valid UUID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            voice_config = VoiceConfiguration.objects.filter(id=voice_uuid, workspace=workspace).first()
            if not voice_config:
                return Response(
                    {"detail": "Selected voice configuration not found in this workspace."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            voice_id = str(request.data.get("voice_id") or "").strip()
            if voice_id:
                voice_config = VoiceConfiguration.objects.filter(workspace=workspace, voice_id=voice_id).first()
            if not voice_config:
                voice_config = _pick_default_voice_config(workspace, language)

        script_source = "gemini"
        script_notice = ""
        scenes_payload: list[dict] = []
        opening_hook = ""
        narration_script = ""

        article_by_id = {str(a.id): a for a in articles}
        if getattr(settings, "GEMINI_API_KEY", "").strip():
            try:
                script = generate_video_script(workspace, articles, language=language, target_seconds=target_seconds)
                opening_hook = script.opening_hook
                narration_script = script.narration_script
                scenes_payload = []
                for s_idx, s in enumerate(script.scenes):
                    raw_aid = str(getattr(s, "article_id", "") or "").strip()
                    matched_art = article_by_id.get(raw_aid)
                    if matched_art is None:
                        if len(articles) == 1:
                            matched_art = articles[0]
                        elif s_idx < len(articles):
                            matched_art = articles[s_idx]
                    scenes_payload.append({
                        "source_article_id": str(matched_art.id) if matched_art else "",
                        "headline": s.headline,
                        "on_screen_text": s.on_screen_text,
                        "narration_text": s.narration_text,
                        "visual_instruction": s.visual_instruction,
                        "duration_seconds": s.duration_seconds,
                        "source_credit": s.source_credit or (matched_art.publisher_name if matched_art else articles[0].publisher_name),
                    })
            except Exception as exc:
                built = _build_deterministic_scenes(articles, language=language, target_seconds=target_seconds)
                if language == "ta":
                    from apps.ai_agents.services import has_meaningful_tamil_script
                    if not has_meaningful_tamil_script(built.get("narration_script", ""), min_chars=12):
                        return Response(
                            {
                                "detail": (
                                    f"Tamil translation failed ({str(exc)[:180]}). "
                                    "Refusing to silently fall back to English narration and subtitles."
                                )
                            },
                            status=status.HTTP_503_SERVICE_UNAVAILABLE,
                        )
                script_source = "editorial_deterministic"
                script_notice = f"Gemini script generation unavailable ({str(exc)[:140]}); built factual scenes from saved article summary."
                opening_hook = built["opening_hook"]
                narration_script = built["narration_script"]
                scenes_payload = built["scenes"]
        else:
            built = _build_deterministic_scenes(articles, language=language, target_seconds=target_seconds)
            if language == "ta":
                from apps.ai_agents.services import has_meaningful_tamil_script
                if not has_meaningful_tamil_script(built.get("narration_script", ""), min_chars=12):
                    return Response(
                        {
                            "detail": (
                                "Tamil translation requires GEMINI_API_KEY or a saved Tamil summary for the selected article. "
                                "Refusing to silently fall back to English narration and subtitles."
                            )
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )
            script_source = "editorial_deterministic"
            script_notice = "GEMINI_API_KEY is not configured; built factual scenes directly from the saved article headline, summary, and key facts."
            opening_hook = built["opening_hook"]
            narration_script = built["narration_script"]
            scenes_payload = built["scenes"]

        title = str(request.data.get("title") or articles[0].title).strip()[:200]
        video_type = str(request.data.get("video_type") or "single").strip()
        allowed_types = {"single", "top_10_recap", "morning_bulletin", "evening_bulletin", "breaking", "custom"}
        if video_type not in allowed_types:
            video_type = "single"

        requested_tpl = str(request.data.get("template_id") or "").strip().lower()
        template_id = (
            requested_tpl
            if requested_tpl in BROADCAST_TEMPLATE_MAP
            else pick_default_template_id(language, video_type=video_type, category=articles[0].category)
        )
        design_settings = sanitize_design_settings(request.data.get("design_settings"))
        if not design_settings.get("brand_name"):
            bk = BrandKit.objects.filter(workspace=workspace).first()
            bk_name = (bk.brand_name or "").strip() if bk else ""
            if bk_name and bk_name.lower() not in {"my newsroom", "newspilot ai", "isma news"}:
                design_settings["brand_name"] = bk_name[:48]
            else:
                design_settings["brand_name"] = DEFAULT_BRAND_NAME
        if "transition_style" not in design_settings:
            design_settings["transition_style"] = "crossfade"
        if articles and all(bool(getattr(a, "text_only_approved", False)) for a in articles):
            design_settings["text_only_approved"] = True

        draft_srt = _build_draft_srt(narration_script, float(target_seconds))
        if language == "ta":
            gen_bundle = validate_tamil_video_bundle(
                scenes=scenes_payload,
                narration_script=narration_script,
                opening_hook=opening_hook,
                ticker=str(design_settings.get("ticker_text") or ""),
                subtitles_srt=draft_srt,
                require_opening_hook=True,
                require_narration_script=True,
            )
            if not gen_bundle["is_valid"]:
                return Response(
                    {
                        "detail": (
                            "Tamil translation validation failed before saving scenes: "
                            + " ".join(gen_bundle["errors"])[:260]
                        ),
                        "field_errors": gen_bundle["field_errors"],
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            explicit_req_title = str(request.data.get("title") or "").strip()
            if not explicit_req_title:
                first_ta_headline = str((scenes_payload[0] if scenes_payload else {}).get("headline") or opening_hook).strip()
                if not validate_tamil_visual_text(title, field_name="title", min_tamil_chars=2, allow_empty=False)[0] and first_ta_headline:
                    title = first_ta_headline[:200]
            else:
                title_foreign = detect_foreign_scripts(explicit_req_title, expected_lang="ta")
                if title_foreign:
                    return Response(
                        {"detail": f"title: {format_foreign_script_error(title_foreign)}"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        with transaction.atomic():
            project = VideoProject.objects.create(
                workspace=workspace,
                title=title,
                video_type=video_type,
                language=language,
                target_duration_seconds=target_seconds,
                aspect_ratio="9:16",
                fps=30,
                template_id=template_id,
                design_settings=design_settings,
                voice_config=voice_config,
                opening_hook=opening_hook,
                narration_script=narration_script,
                subtitles_srt=draft_srt,
                status=VideoProject.Status.QUEUED,
                progress_percent=0,
            )
            project.source_articles.set(articles)
            for idx, s in enumerate(scenes_payload, start=1):
                scene_art = article_by_id.get(str(s.get("source_article_id") or "").strip())
                if scene_art is None and len(articles) == 1:
                    scene_art = articles[0]
                VideoScene.objects.create(
                    project=project,
                    source_article=scene_art,
                    order_index=idx,
                    headline=str(s.get("headline") or (scene_art.title if scene_art else articles[0].title))[:200],
                    on_screen_text=str(s.get("on_screen_text") or ""),
                    narration_text=str(s.get("narration_text") or ""),
                    visual_instruction=str(s.get("visual_instruction") or "")[:255],
                    duration_seconds=float(s.get("duration_seconds") or 5.0),
                    source_credit=str(s.get("source_credit") or (scene_art.publisher_name if scene_art else articles[0].publisher_name))[:180],
                )

        data = VideoProjectSerializer(project).data
        data["script_source"] = script_source
        if script_notice:
            data["script_notice"] = script_notice
        return Response(data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def render(self, request, pk=None):
        project = self.get_object()
        dry_run = bool(request.data.get("dry_run", True))
        target_draft_id = str(request.data.get("draft_id") or "").strip() or None
        return self._enqueue_render(project, dry_run=dry_run, target_draft_id=target_draft_id)

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        project = self.get_object()
        dry_run = bool(request.data.get("dry_run", True))
        target_draft_id = str(request.data.get("draft_id") or "").strip() or None
        return self._enqueue_render(project, dry_run=dry_run, target_draft_id=target_draft_id)

    @action(detail=True, methods=["post"], url_path="generate-subtitles")
    def generate_subtitles(self, request, pk=None):
        project = self.get_object()
        script = (project.narration_script or "").strip()
        if not script:
            script = " ".join(s.narration_text for s in project.scenes.order_by("order_index")).strip()
        if not script:
            return Response({"detail": "Narration script is empty."}, status=status.HTTP_400_BAD_REQUEST)
        duration = float(project.actual_duration_seconds or project.target_duration_seconds or 30)
        srt_text = _build_draft_srt(script, duration)
        project.subtitles_srt = srt_text
        project.save(update_fields=["subtitles_srt", "updated_at"])
        return Response({
            "subtitles_srt": srt_text,
            "alignment_method": "proportional_draft_estimate",
            "duration_seconds": duration,
        })

    @action(detail=True, methods=["post"], url_path="upload-image")
    def upload_image(self, request, pk=None):
        project = self.get_object()
        upload_file = request.FILES.get("file")
        if not upload_file:
            return Response({"detail": "No image file provided."}, status=status.HTTP_400_BAD_REQUEST)
        if upload_file.size > MAX_VIDEO_IMAGE_BYTES:
            return Response(
                {"detail": "Image exceeds maximum allowed size (15 MB)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ext = Path(upload_file.name).suffix.lower()
        mime = (upload_file.content_type or "").split(";")[0].strip().lower()
        if ext not in ALLOWED_VIDEO_IMAGE_EXTENSIONS or mime not in ALLOWED_VIDEO_IMAGE_MIMES:
            return Response(
                {"detail": "Only PNG, JPEG, and WebP image files are supported."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target = str(request.data.get("target") or "background").strip().lower()
        if target not in {"scene", "background", "logo"}:
            return Response(
                {"detail": "Target must be 'scene', 'background', or 'logo'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        scene = None
        if target == "scene":
            raw_scene_id = str(request.data.get("scene_id") or "").strip()
            try:
                scene_uuid = uuid.UUID(raw_scene_id)
            except (TypeError, ValueError, AttributeError):
                return Response({"detail": "Valid scene_id UUID is required for target='scene'."}, status=status.HTTP_400_BAD_REQUEST)
            scene = VideoScene.objects.filter(id=scene_uuid, project=project).first()
            if not scene:
                return Response({"detail": "Scene not found on this video project."}, status=status.HTTP_404_NOT_FOUND)

        # Validate magic bytes & decoded image dimensions before uploading
        raw_bytes = upload_file.read()
        upload_file.seek(0)
        is_magic_ok = (
            raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
            or raw_bytes.startswith(b"\xff\xd8\xff")
            or (len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP")
        )
        if not is_magic_ok:
            return Response(
                {"detail": "Uploaded file failed PNG/JPEG/WebP binary signature verification."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if target != "logo":
            try:
                import io
                from PIL import Image
                Image.MAX_IMAGE_PIXELS = MAX_UPLOAD_IMAGE_PIXELS
                with Image.open(io.BytesIO(raw_bytes)) as img:
                    img.verify()
                with Image.open(io.BytesIO(raw_bytes)) as img:
                    w, h = img.size
                if w < 200 or h < 120:
                    return Response(
                        {"detail": f"Uploaded photo is too small ({w}x{h}); minimum 200x120 pixels."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            except ImportError:
                pass
            except Exception as exc:
                return Response(
                    {"detail": f"Uploaded image could not be decoded safely: {str(exc)[:140]}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        if not _configure_cloudinary():
            return Response(
                {"detail": "Cloudinary credentials are not configured on the backend. Add them to backend/.env or provide a licensed HTTPS image URL instead."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # Preserve explicit license/attribution entered by the editor; never fabricate licensing rights.
        license_name = str(request.data.get("license_name") or "").strip()[:120]
        attribution_text = str(request.data.get("attribution_text") or "").strip()[:300]
        asset_type = "logo" if target == "logo" else "image"
        try:
            result = cloudinary.uploader.upload(
                upload_file,
                resource_type="image",
                folder="newspilot_ai/video_images",
            )
        except Exception as exc:
            return Response(
                {"detail": f"Image upload failed: {str(exc)[:180]}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        secure_url = str(result.get("secure_url") or "").strip()
        if not secure_url.startswith("https://"):
            return Response({"detail": "Upload did not return a secure HTTPS URL."}, status=status.HTTP_502_BAD_GATEWAY)

        asset = MediaAsset.objects.create(
            workspace=project.workspace,
            title=str(request.data.get("title") or upload_file.name).strip()[:200],
            asset_type=asset_type,
            url=secure_url,
            storage_public_id=str(result.get("public_id") or ""),
            mime_type=mime,
            file_size_bytes=upload_file.size,
            width=result.get("width"),
            height=result.get("height"),
            license_name=license_name,
            attribution_text=attribution_text,
            uploaded_by=request.user,
        )

        merged_design = dict(project.design_settings or {})
        has_render = bool(
            project.output_media_id
            or project.status == VideoProject.Status.COMPLETED
            or (isinstance(project.ffprobe_report, dict) and project.ffprobe_report.get("image_diagnostics"))
        )
        if target == "logo":
            merged_design["brand_logo_url"] = secure_url
        elif target == "background":
            merged_design["background_image_url"] = secure_url
            if has_render:
                merged_design["requires_rerender"] = True
                merged_design["rerender_reason"] = "Background image changed. Re-render required before publishing."
                merged_design["image_changed_at"] = timezone.now().isoformat()
        elif target == "scene" and scene is not None:
            scene.media_asset = asset
            if attribution_text and not scene.source_credit:
                scene.source_credit = attribution_text[:180]
                scene.save(update_fields=["media_asset", "source_credit", "updated_at"])
            else:
                scene.save(update_fields=["media_asset", "updated_at"])
            overrides = dict(merged_design.get("scene_image_overrides") or {})
            overrides[str(scene.id)] = secure_url
            merged_design["scene_image_overrides"] = overrides
            if has_render:
                merged_design["requires_rerender"] = True
                merged_design["rerender_reason"] = f"Scene {scene.order_index} image changed. Re-render required before publishing."
                merged_design["image_changed_at"] = timezone.now().isoformat()

        project.design_settings = merged_design
        project.save(update_fields=["design_settings", "updated_at"])

        # Optional: persist manually uploaded photo directly to a linked workspace article
        applied_article_id = None
        returned_rights_status = classify_image_rights(asset.license_name)
        apply_to_article = str(request.data.get("apply_to_article") or "").strip().lower() in ("1", "true", "yes")
        if apply_to_article and target != "logo":
            raw_art_id = str(request.data.get("article_id") or "").strip()
            target_art = None
            if raw_art_id:
                try:
                    art_uuid = uuid.UUID(raw_art_id)
                    target_art = project.source_articles.filter(id=art_uuid, workspace=project.workspace).first()
                except (TypeError, ValueError):
                    target_art = None
            if target_art is None and scene is not None and scene.source_article_id:
                target_art = scene.source_article
            if target_art is None and project.source_articles.count() == 1:
                target_art = project.source_articles.filter(workspace=project.workspace).first()
            if target_art:
                prev_url = (target_art.image_url or "").strip()
                prev_rights = get_article_effective_rights_status(target_art)
                combined_license = " — ".join(p for p in [license_name, attribution_text] if p)
                changed_fields = apply_image_change_invalidation(
                    target_art,
                    new_image_url=secure_url,
                    new_source="manual_upload",
                    credit=attribution_text,
                    license_label=combined_license or "Manual upload — verify editorial rights",
                )
                changed_fields.append("updated_at")
                target_art.save(update_fields=changed_fields)
                record_image_audit(
                    workspace=project.workspace,
                    actor=request.user,
                    action="news_image_uploaded",
                    article=target_art,
                    request=request,
                    details={
                        "previous_image_url": prev_url,
                        "previous_rights_status": prev_rights,
                        "new_image_url": secure_url,
                        "video_project_id": str(project.id),
                        "media_asset_id": str(asset.id),
                        "auto_approved": False,
                    },
                )
                sync_article_to_video_projects(
                    target_art,
                    image_changed=True,
                    clear_scene_overrides=False,
                    reason=f"Photo uploaded for '{target_art.title[:80]}'. Re-render required before publishing.",
                )
                project.refresh_from_db()
                applied_article_id = str(target_art.id)
                returned_rights_status = "rights_pending"

        return Response(
            {
                "url": secure_url,
                "target": target,
                "scene_id": str(scene.id) if scene else None,
                "media_asset_id": str(asset.id),
                "applied_article_id": applied_article_id,
                "license_name": asset.license_name,
                "attribution_text": asset.attribution_text,
                "rights_status": returned_rights_status,
                "project": VideoProjectSerializer(project).data,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="refresh-images")
    def refresh_images(self, request, pk=None):
        """Fetch Open Graph / Twitter Card / Schema.org NewsArticle HTTPS images for linked articles."""
        project = self.get_object()
        results: list[dict] = []
        updated_count = 0
        for art in project.source_articles.all():
            if bool(getattr(art, "text_only_approved", False)):
                results.append({
                    "article_id": str(art.id),
                    "status": "text_only_approved",
                    "rights_status": "text_only_approved",
                    "image_url": "",
                    "reason": "Text-only coverage approved; skipping Open Graph photo lookup.",
                })
                continue
            existing = (art.image_url or "").strip()
            if existing.startswith("https://"):
                results.append({
                    "article_id": str(art.id),
                    "status": "already_available",
                    "rights_status": get_article_effective_rights_status(art),
                    "image_url": existing,
                    "reason": "",
                })
                continue
            diag = resolve_article_image(
                article_url=art.canonical_url,
                source_name=art.publisher_name,
                timeout=10,
                validate_image=True,
                license_hint=(art.image_license or "").strip(),
            )
            if diag["status"] == "found" and diag["image_url"]:
                prev_url = existing
                prev_rights = get_article_effective_rights_status(art)
                origin = str(diag.get("origin") or "og_image")[:64]
                changed_fields = apply_image_change_invalidation(
                    art,
                    new_image_url=diag["image_url"],
                    new_source=origin,
                    credit="",
                    license_label=diag["image_license"],
                )
                changed_fields.append("updated_at")
                art.save(update_fields=changed_fields)
                record_image_audit(
                    workspace=project.workspace,
                    actor=request.user,
                    action="news_image_replaced",
                    article=art,
                    request=request,
                    details={
                        "previous_image_url": prev_url,
                        "previous_rights_status": prev_rights,
                        "new_image_url": art.image_url,
                        "image_source": origin,
                        "video_project_id": str(project.id),
                        "auto_approved": False,
                    },
                )
                sync_article_to_video_projects(
                    art,
                    image_changed=True,
                    clear_scene_overrides=False,
                    reason=f"Source image refreshed for '{art.title[:80]}'. Re-render required before publishing.",
                )
                updated_count += 1
                results.append({
                    "article_id": str(art.id),
                    "status": "found",
                    "origin": origin,
                    "rights_status": "rights_pending",
                    "image_url": art.image_url,
                    "image_license": art.image_license,
                    "dimensions": diag["dimensions"],
                    "reason": "",
                })
            else:
                results.append({
                    "article_id": str(art.id),
                    "status": diag["status"],
                    "rights_status": get_article_effective_rights_status(art),
                    "image_url": "",
                    "reason": diag["reason"],
                })
        project.refresh_from_db()
        return Response({
            "updated_count": updated_count,
            "results": results,
            "article_image_status": _build_article_image_status(project),
            "project": VideoProjectSerializer(project).data,
        })

    @action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        project = self.get_object()
        latest_job = _find_latest_render_job(project)
        report = project.ffprobe_report if isinstance(project.ffprobe_report, dict) else {}
        diags = report.get("image_diagnostics")
        ds = project.design_settings if isinstance(project.design_settings, dict) else {}
        return Response({
            "id": str(project.id),
            "status": project.status,
            "progress_percent": project.progress_percent,
            "error_message": project.error_message,
            "output_media_url": project.output_media.url if project.output_media else "",
            "actual_duration_seconds": project.actual_duration_seconds,
            "subtitles_srt": project.subtitles_srt,
            "ffprobe_report": project.ffprobe_report,
            "image_diagnostics": diags if isinstance(diags, list) else [],
            "article_image_status": _build_article_image_status(project),
            "text_only_approved": bool(ds.get("text_only_approved", False)),
            "requires_rerender": bool(ds.get("requires_rerender", False)),
            "rerender_reason": str(ds.get("rerender_reason") or ""),
            "image_changed_at": str(ds.get("image_changed_at") or ""),
            "synced_article_images": ds.get("synced_article_images") if isinstance(ds.get("synced_article_images"), dict) else {},
            "active_job": _serialize_job(latest_job),
            "updated_at": project.updated_at.isoformat() if project.updated_at else None,
        })


router = DefaultRouter()
router.register(r"voices", VoiceConfigurationViewSet, basename="voice-config")
router.register(r"scenes", VideoSceneViewSet, basename="video-scene")
router.register(r"", VideoProjectViewSet, basename="video-project")
urlpatterns = [
    path("templates/", VideoTemplatesView.as_view(), name="video-templates"),
    path("voice-preview/", VoicePreviewView.as_view(), name="voice-preview"),
    path("", include(router.urls)),
]
