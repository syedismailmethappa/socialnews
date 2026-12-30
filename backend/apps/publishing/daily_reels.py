"""
24/7 Daily News Publishing Orchestration Service (12 Reels + 24 Image Posts = 36/IST Day).

Design invariants:
- Rolling 24/7 default schedule in Asia/Kolkata (IST):
    12 cycles/day every 120 minutes starting at 00:00 IST:
      00:00, 02:00, 04:00, 06:00, 08:00, 10:00, 12:00, 14:00, 16:00, 18:00, 20:00, 22:00 IST
    Each cycle creates 3 distinct slots:
      - 1 Tamil Reel (1080x1920, 9:16) at cycle start
      - 1 Tamil branded Image post at cycle start + image_post_offset_1_minutes (default 5 min)
      - 1 Tamil branded Image post at cycle start + image_post_offset_2_minutes (default 10 min)
- All timings, intervals, and offsets are editable per workspace in Settings.
- Legacy fixed_batches mode (10 daily Reel slots) remains fully supported.
- Hard daily IST caps: MAX_AUTO_REELS_DAILY (<=12), MAX_AUTO_IMAGES_DAILY (<=24),
  MAX_AUTO_POSTS_DAILY (<=36), plus live Instagram Graph API quota checks.
- Never publishes before the configured scheduled slot time.
- Never publishes multiple missed batches at once (default max_missed_cycles_per_tick=1).
- Respects MAX_VIDEOS_DAILY, MAX_IMAGES_DAILY, DRY_RUN, ALLOW_LIVE_PUBLISHING,
  ENABLE_SCHEDULED_LIVE_PUBLISHING, editorial safety checks, sensitive-story review,
  and image-rights/text-only approval.
- Auto-approval runs ONLY when the workspace Owner/Admin explicitly enabled
  `auto_approve_verified_content=True` AND `automation_mode=automatic`.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Avg, Q
from django.utils import timezone

from apps.automation.models import AutomationJob
from apps.instagram.client import (
    InstagramAPIError,
    InstagramGraphClient,
    count_published_images_today_ist,
    count_published_posts_today_ist,
    count_published_reels_today_ist,
    execute_scheduled_publish,
    get_max_auto_images_daily,
    get_max_auto_posts_daily,
    get_max_auto_reels_daily,
    is_dry_run_enforced,
    prepare_ig_container_for_scheduled_post,
    sanitize_meta_error,
)
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import DailyNewsSelection, NewsArticle, NewsSummary
from apps.news.rights import check_article_rights_for_publishing, get_article_effective_rights_status
from apps.news.wikimedia import discover_and_apply_licensed_image
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.publishing.scheduler import (
    IST_TZ,
    ensure_publish_job_for_scheduled_post,
    format_ist,
    is_scheduled_live_env_allowed,
    to_utc_iso,
)
from apps.videos.broadcast_templates import pick_default_template_id
from apps.videos.models import VideoProject, VideoScene, VoiceConfiguration
from apps.videos.tamil_narration import (
    detect_foreign_scripts,
    format_foreign_script_error,
    validate_tamil_video_bundle,
    validate_tamil_visual_text,
)
from apps.workspaces.models import (
    Workspace,
    default_evening_reel_slots,
    default_morning_reel_slots,
)

logger = logging.getLogger(__name__)


class TamilReelContentError(ValueError):
    """Raised when Tamil Reel/Image copy fails strict script validation after bounded retries."""


class TamilReelAIDeferredError(TamilReelContentError):
    """Raised when a Tamil Reel cannot be prepared right now due to AI quota, rate limit, or 503 unavailability."""

    def __init__(
        self,
        message: str,
        *,
        error_kind: str = "provider_rate_limit",
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        self.error_kind = error_kind
        self.retry_after_seconds = retry_after_seconds

_TIME_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

_ELIGIBLE_VERIFICATION_STATUSES = {
    NewsArticle.VerificationStatus.APPROVED,
    NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
    NewsArticle.VerificationStatus.SINGLE_SOURCE,
}

_BLOCKED_VERIFICATION_STATUSES = {
    NewsArticle.VerificationStatus.UNVERIFIED,
    NewsArticle.VerificationStatus.CONFLICTING,
    NewsArticle.VerificationStatus.NEEDS_REVIEW,
}

_ALLOWED_INTERVAL_MINUTES = {60, 120, 180, 240, 360}
_LAST_TAMIL_SUMMARY_STATE = threading.local()
_FALLBACK_ARTICLE_SCAN_LIMIT = 250
_MAX_IMAGE_REPLACEMENT_ATTEMPTS = 12
_ARTICLE_MAX_AGE_HOURS = 36


def _set_last_tamil_summary_error(
    reason: str = "",
    *,
    is_global: bool = False,
    is_retryable: bool = False,
    error_kind: str = "",
    retry_after_seconds: int | None = None,
) -> None:
    _LAST_TAMIL_SUMMARY_STATE.error = {
        "reason": str(reason or "")[:240],
        "is_global": bool(is_global),
        "is_retryable": bool(is_retryable),
        "error_kind": str(error_kind or ""),
        "retry_after_seconds": retry_after_seconds,
    }


def _get_last_tamil_summary_error() -> dict[str, Any]:
    raw = getattr(_LAST_TAMIL_SUMMARY_STATE, "error", None)
    if isinstance(raw, dict):
        return raw
    return {
        "reason": "",
        "is_global": False,
        "is_retryable": False,
        "error_kind": "",
        "retry_after_seconds": None,
    }


def _set_last_reel_ai_error(
    reason: str = "",
    *,
    is_global: bool = False,
    is_retryable: bool = False,
    error_kind: str = "",
    retry_after_seconds: int | None = None,
) -> None:
    _LAST_TAMIL_SUMMARY_STATE.reel_error = {
        "reason": str(reason or "")[:240],
        "is_global": bool(is_global),
        "is_retryable": bool(is_retryable),
        "error_kind": str(error_kind or ""),
        "retry_after_seconds": retry_after_seconds,
    }


def _get_last_reel_ai_error() -> dict[str, Any]:
    raw = getattr(_LAST_TAMIL_SUMMARY_STATE, "reel_error", None)
    if isinstance(raw, dict):
        return raw
    return {
        "reason": "",
        "is_global": False,
        "is_retryable": False,
        "error_kind": "",
        "retry_after_seconds": None,
    }


def _classify_ai_error(exc: Exception) -> dict[str, Any]:
    """Classify a Gemini/AI error into a structured dict distinguishing internal cap, 429 daily, 429 rate-limit, 503, and budget reservation."""
    from apps.ai_agents.services import classify_gemini_exception

    msg = re.sub(r"\s+", " ", str(exc or type(exc).__name__)).strip()[:220]
    err_kind, _status_code, retry_after = classify_gemini_exception(exc)
    if err_kind == "missing_key":
        return {"reason": msg, "is_global": True, "is_retryable": False, "error_kind": err_kind, "retry_after_seconds": None}
    if err_kind in {"internal_daily_quota", "provider_daily_quota", "budget_reserved", "provider_rate_limit", "service_unavailable"}:
        return {"reason": msg, "is_global": True, "is_retryable": True, "error_kind": err_kind, "retry_after_seconds": retry_after}
    return {"reason": msg, "is_global": False, "is_retryable": False, "error_kind": err_kind, "retry_after_seconds": None}


def _classify_tamil_summary_error(exc: Exception) -> tuple[str, bool, bool]:
    """Return (sanitized_reason, is_global_ai_block, is_retryable)."""
    info = _classify_ai_error(exc)
    return info["reason"], info["is_global"], info["is_retryable"]


def _format_ai_deferral(
    error_kind: str,
    err_detail: str,
    *,
    check_now: datetime,
    next_reset_utc: datetime,
    retry_after_seconds: int | None = None,
) -> tuple[str, datetime]:
    """Format an explicit, accurate slot deferral reason and retry timestamp based on AI error class."""
    detail = str(err_detail or "Tamil AI generation temporarily unavailable.").strip()
    if error_kind == "internal_daily_quota" or (
        "quota" in detail.lower() and ("free-tier ai" in detail.lower() or "max_ai_requests_daily" in detail.lower())
    ):
        return (
            f"Deferred until IST quota reset (00:00 IST): Tamil summary unavailable — {detail}"[:300],
            next_reset_utc,
        )
    if error_kind == "provider_daily_quota":
        return (
            f"Deferred until IST quota reset (00:00 IST): Provider daily Gemini quota exhausted — {detail}"[:300],
            next_reset_utc,
        )
    if error_kind == "budget_reserved":
        return (
            f"Deferred until IST quota reset (00:00 IST): AI budget reserved for upcoming scheduled Reels — {detail}"[:300],
            next_reset_utc,
        )
    if error_kind == "provider_rate_limit":
        cd = max(30, min(900, int(retry_after_seconds or getattr(settings, "GEMINI_429_COOLDOWN_SECONDS", 180) or 180)))
        return (
            f"Deferred (Gemini 429 rate limit cooldown, retry in {cd}s): {detail}"[:300],
            check_now + timedelta(seconds=cd),
        )
    if error_kind == "service_unavailable":
        cd = max(30, min(900, int(retry_after_seconds or getattr(settings, "GEMINI_503_COOLDOWN_SECONDS", 120) or 120)))
        return (
            f"Deferred (Gemini 503 temporarily unavailable, retry in {cd}s): {detail}"[:300],
            check_now + timedelta(seconds=cd),
        )
    return (
        f"Deferred (Tamil translation unavailable): {detail}"[:300],
        check_now + timedelta(minutes=10),
    )


def _preload_clean_tamil_summary_article_ids(articles: list[NewsArticle]) -> set[Any]:
    if not articles:
        return set()
    art_ids = [a.id for a in articles]
    clean_ids: set[Any] = set()
    for summary in NewsSummary.objects.filter(article_id__in=art_ids, language="ta"):
        ok, _ = _is_clean_tamil_summary(summary)
        if ok:
            clean_ids.add(summary.article_id)
    return clean_ids


def get_ist_date(when: datetime | None = None) -> date:
    ref = when or timezone.now()
    if not timezone.is_aware(ref):
        ref = timezone.make_aware(ref, dt_timezone.utc)
    return ref.astimezone(IST_TZ).date()


def ist_day_bounds_utc(slot_date_ist: date) -> tuple[datetime, datetime]:
    start_ist = datetime.combine(slot_date_ist, time(0, 0, 0), tzinfo=IST_TZ)
    end_ist = start_ist + timedelta(days=1)
    return start_ist.astimezone(dt_timezone.utc), end_ist.astimezone(dt_timezone.utc)


def resolve_slot_utc(slot_date_ist: date, slot_time_ist: str) -> datetime:
    hh_str, mm_str = slot_time_ist.split(":", 1)
    dt_ist = datetime(
        slot_date_ist.year,
        slot_date_ist.month,
        slot_date_ist.day,
        int(hh_str),
        int(mm_str),
        0,
        tzinfo=IST_TZ,
    )
    return dt_ist.astimezone(dt_timezone.utc)


def validate_reel_slot_times(
    morning_slots: Any,
    evening_slots: Any,
) -> tuple[list[str], list[str]]:
    """Validate and normalize editable morning (<=5) and evening (<=5) IST HH:MM slot lists."""
    if not isinstance(morning_slots, list) or not isinstance(evening_slots, list):
        raise ValueError("morning_reel_slots and evening_reel_slots must be lists of HH:MM strings.")

    def _clean_group(raw_list: list[Any], label: str) -> list[str]:
        cleaned: list[str] = []
        for entry in raw_list:
            val = str(entry or "").strip()
            if not _TIME_HHMM_RE.match(val):
                raise ValueError(f"Invalid {label} slot time '{val}'. Expected 24-hour HH:MM IST format.")
            cleaned.append(val)
        if len(cleaned) > 5:
            raise ValueError(f"Maximum 5 {label} slots are allowed in fixed batch mode.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError(f"Duplicate times found in {label}_reel_slots.")
        cleaned.sort()
        return cleaned

    m_clean = _clean_group(morning_slots, "morning")
    e_clean = _clean_group(evening_slots, "evening")
    if set(m_clean) & set(e_clean):
        raise ValueError("Morning and evening slot times must not overlap.")
    if len(m_clean) + len(e_clean) == 0:
        raise ValueError("Configure at least one publishing time slot.")
    if len(m_clean) + len(e_clean) > 10:
        raise ValueError("Maximum 10 fixed batch Reel slots are allowed.")
    return m_clean, e_clean


def validate_rolling_schedule_config(
    *,
    cycle_interval_minutes: Any,
    cycle_start_time_ist: Any,
    image_post_offset_1_minutes: Any,
    image_post_offset_2_minutes: Any,
    max_missed_cycles_per_tick: Any = 1,
) -> dict[str, Any]:
    """Validate editable 24/7 rolling schedule parameters."""
    try:
        interval = int(cycle_interval_minutes)
    except (TypeError, ValueError) as exc:
        raise ValueError("cycle_interval_minutes must be an integer (60, 120, 180, 240, or 360).") from exc
    if interval not in _ALLOWED_INTERVAL_MINUTES:
        raise ValueError("cycle_interval_minutes must be one of: 60, 120, 180, 240, 360.")

    start_str = str(cycle_start_time_ist or "00:00").strip()
    if not _TIME_HHMM_RE.match(start_str):
        raise ValueError("cycle_start_time_ist must be in 24-hour HH:MM IST format (e.g. '00:00').")

    try:
        off1 = int(image_post_offset_1_minutes)
        off2 = int(image_post_offset_2_minutes)
    except (TypeError, ValueError) as exc:
        raise ValueError("Image post offsets must be whole minutes.") from exc
    if off1 < 0 or off2 < 0:
        raise ValueError("Image post offsets cannot be negative.")
    if off1 >= interval or off2 >= interval:
        raise ValueError("Image post offsets must be smaller than cycle_interval_minutes.")
    if off1 == off2:
        raise ValueError("Image post 1 and Image post 2 offsets must be distinct.")

    try:
        max_missed = int(max_missed_cycles_per_tick)
    except (TypeError, ValueError):
        max_missed = 1
    max_missed = max(1, min(2, max_missed))

    return {
        "cycle_interval_minutes": interval,
        "cycle_start_time_ist": start_str,
        "image_post_offset_1_minutes": off1,
        "image_post_offset_2_minutes": off2,
        "max_missed_cycles_per_tick": max_missed,
    }


def get_workspace_slot_lists(workspace: Workspace) -> tuple[list[str], list[str]]:
    raw_m = getattr(workspace, "morning_reel_slots", None)
    raw_e = getattr(workspace, "evening_reel_slots", None)
    m_list = raw_m if isinstance(raw_m, list) and raw_m else default_morning_reel_slots()
    e_list = raw_e if isinstance(raw_e, list) and raw_e else default_evening_reel_slots()
    try:
        return validate_reel_slot_times(list(m_list), list(e_list))
    except ValueError:
        return default_morning_reel_slots(), default_evening_reel_slots()


def resolve_reel_batch(when: datetime | None = None) -> str:
    ref = when or timezone.now()
    if not timezone.is_aware(ref):
        ref = timezone.make_aware(ref, dt_timezone.utc)
    now_ist = ref.astimezone(IST_TZ)
    return DailyReelSlot.Batch.EVENING if now_ist.hour >= 15 else DailyReelSlot.Batch.MORNING


def compute_rolling_cycle_specs(workspace: Workspace, slot_date_ist: date) -> list[dict[str, Any]]:
    """
    Build all rolling 24/7 IST->UTC slot specs for `slot_date_ist`.
    With default interval=120, start=00:00, offsets=5 & 10:
      Produces 12 cycles x 3 posts = 36 slots (12 Reels + 24 Image posts).
    Enforces hard caps of 12 Reels and 24 Image posts per IST day.
    """
    interval = int(getattr(workspace, "cycle_interval_minutes", 120) or 120)
    if interval not in _ALLOWED_INTERVAL_MINUTES:
        interval = 120
    start_str = str(getattr(workspace, "cycle_start_time_ist", "00:00") or "00:00").strip()
    if not _TIME_HHMM_RE.match(start_str):
        start_str = "00:00"
    off1 = int(getattr(workspace, "image_post_offset_1_minutes", 5) if getattr(workspace, "image_post_offset_1_minutes", None) is not None else 5)
    off2 = int(getattr(workspace, "image_post_offset_2_minutes", 10) if getattr(workspace, "image_post_offset_2_minutes", None) is not None else 10)
    if off1 < 0 or off1 >= interval:
        off1 = min(5, interval - 2)
    if off2 < 0 or off2 >= interval or off2 == off1:
        off2 = min(off1 + 5, interval - 1)

    max_reels = get_max_auto_reels_daily()
    max_images = get_max_auto_images_daily()
    start_hh, start_mm = (int(x) for x in start_str.split(":", 1))
    day_start_ist = datetime(slot_date_ist.year, slot_date_ist.month, slot_date_ist.day, start_hh, start_mm, 0, tzinfo=IST_TZ)
    day_end_ist = datetime.combine(slot_date_ist + timedelta(days=1), time(0, 0, 0), tzinfo=IST_TZ)

    specs: list[dict[str, Any]] = []
    cycle_num = 1
    slot_idx = 1
    reels_added = 0
    images_added = 0
    cursor_ist = day_start_ist
    while cursor_ist < day_end_ist and cycle_num <= 12 and (reels_added < max_reels or images_added < max_images):
        cycle_utc = cursor_ist.astimezone(dt_timezone.utc)
        if reels_added < max_reels:
            specs.append(
                {
                    "batch": DailyReelSlot.Batch.ROLLING,
                    "cycle_index": cycle_num,
                    "cycle_start_utc": cycle_utc,
                    "post_type": ContentDraft.PostType.REEL,
                    "slot_index": slot_idx,
                    "slot_time_ist": cursor_ist.strftime("%H:%M"),
                    "scheduled_for": cycle_utc,
                }
            )
            reels_added += 1
            slot_idx += 1

        for off_min in sorted([off1, off2]):
            if images_added >= max_images:
                break
            img_ist = cursor_ist + timedelta(minutes=off_min)
            if img_ist.date() != slot_date_ist:
                continue
            specs.append(
                {
                    "batch": DailyReelSlot.Batch.ROLLING,
                    "cycle_index": cycle_num,
                    "cycle_start_utc": cycle_utc,
                    "post_type": ContentDraft.PostType.IMAGE,
                    "slot_index": slot_idx,
                    "slot_time_ist": img_ist.strftime("%H:%M"),
                    "scheduled_for": img_ist.astimezone(dt_timezone.utc),
                }
            )
            images_added += 1
            slot_idx += 1

        cycle_num += 1
        cursor_ist += timedelta(minutes=interval)

    return specs


def ensure_daily_reel_slots(
    workspace: Workspace,
    *,
    slot_date_ist: date | None = None,
    now: datetime | None = None,
) -> list[DailyReelSlot]:
    """
    Transactionally and idempotently materialize all daily IST slots for `workspace`:
    - `rolling_24_7` (default): 36 slots (12 Reels + 24 Image posts across 12 two-hour cycles).
    - `fixed_batches`: legacy 10 Reel slots (5 morning + 5 evening).
    """
    target_date = slot_date_ist or get_ist_date(now)
    date_tag = target_date.strftime("%Y-%m-%d")
    mode = getattr(workspace, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7)

    if mode == Workspace.ScheduleMode.FIXED_BATCHES:
        morning_slots, evening_slots = get_workspace_slot_lists(workspace)
        slot_specs: list[dict[str, Any]] = []
        idx = 1
        for hhmm in morning_slots:
            sched_utc = resolve_slot_utc(target_date, hhmm)
            slot_specs.append(
                {
                    "batch": DailyReelSlot.Batch.MORNING,
                    "cycle_index": idx,
                    "cycle_start_utc": sched_utc,
                    "post_type": ContentDraft.PostType.REEL,
                    "slot_index": idx,
                    "slot_time_ist": hhmm,
                    "scheduled_for": sched_utc,
                }
            )
            idx += 1
        for hhmm in evening_slots:
            sched_utc = resolve_slot_utc(target_date, hhmm)
            slot_specs.append(
                {
                    "batch": DailyReelSlot.Batch.EVENING,
                    "cycle_index": idx,
                    "cycle_start_utc": sched_utc,
                    "post_type": ContentDraft.PostType.REEL,
                    "slot_index": idx,
                    "slot_time_ist": hhmm,
                    "scheduled_for": sched_utc,
                }
            )
            idx += 1
    else:
        slot_specs = compute_rolling_cycle_specs(workspace, target_date)

    results: list[DailyReelSlot] = []
    with transaction.atomic():
        for spec in slot_specs:
            compact_time = spec["slot_time_ist"].replace(":", "")
            pt = spec["post_type"]
            idem_key = f"slot:{workspace.id}:{date_tag}:{compact_time}:{pt}"
            try:
                slot, created = DailyReelSlot.objects.get_or_create(
                    idempotency_key=idem_key,
                    defaults={
                        "workspace": workspace,
                        "slot_date_ist": target_date,
                        "batch": spec["batch"],
                        "post_type": pt,
                        "cycle_index": spec["cycle_index"],
                        "cycle_start_utc": spec["cycle_start_utc"],
                        "slot_index": spec["slot_index"],
                        "slot_time_ist": spec["slot_time_ist"],
                        "scheduled_for": spec["scheduled_for"],
                        "status": DailyReelSlot.Status.PENDING,
                    },
                )
            except IntegrityError:
                slot = (
                    DailyReelSlot.objects.filter(idempotency_key=idem_key).first()
                    or DailyReelSlot.objects.filter(
                        workspace=workspace,
                        slot_date_ist=target_date,
                        slot_time_ist=spec["slot_time_ist"],
                        post_type=pt,
                    ).first()
                )
                created = False
            if slot is not None:
                if not created and slot.status in {DailyReelSlot.Status.PENDING, DailyReelSlot.Status.PREPARING}:
                    changed: list[str] = []
                    for field_name in ("slot_index", "scheduled_for", "batch", "cycle_index", "cycle_start_utc"):
                        if getattr(slot, field_name) != spec[field_name]:
                            setattr(slot, field_name, spec[field_name])
                            changed.append(field_name)
                    if changed:
                        changed.append("updated_at")
                        slot.save(update_fields=changed)
                results.append(slot)
    results.sort(key=lambda s: (s.scheduled_for, s.slot_index))
    return results


def is_article_eligible_for_auto_reel(
    article: NewsArticle,
    *,
    check_image_rights: bool = True,
) -> tuple[bool, str]:
    """Check whether an article satisfies factual verification, safety, and image-rights rules for auto selection."""
    if article.is_duplicate:
        return False, "Article is marked as duplicate."
    if article.editorial_status == NewsArticle.EditorialStatus.REJECTED:
        return False, "Article was rejected by editorial review."
    if article.is_sensitive:
        return False, "Sensitive story requires human editorial review."
    if article.verification_status in _BLOCKED_VERIFICATION_STATUSES:
        return False, f"Verification status '{article.verification_status}' requires editorial review."
    if article.verification_status not in _ELIGIBLE_VERIFICATION_STATUSES:
        return False, f"Verification status '{article.verification_status}' is not eligible."
    if check_image_rights:
        rights_ok, rights_reason = check_article_rights_for_publishing(article)
        if not rights_ok:
            return False, rights_reason
    return True, ""


def select_batch_articles(
    workspace: Workspace,
    batch: str,
    *,
    limit: int = 5,
    slot_date_ist: date | None = None,
    lookback_days: int = 3,
    now: datetime | None = None,
    require_cleared_rights: bool = False,
    selection_stats: dict[str, Any] | None = None,
    exclude_article_ids: set[Any] | None = None,
    prefer_tamil_summary: bool = False,
    require_existing_tamil_summary: bool = False,
) -> list[NewsArticle]:
    """
    Select up to `limit` unique, eligible, non-expired, non-repeated stories.
    Prevents duplicates and excludes stories already assigned in recent DailyReelSlots.
    When `require_cleared_rights=True`, attempts licensed visual discovery where
    appropriate and excludes articles whose effective publishing rights remain unresolved.
    When `prefer_tamil_summary=True`, orders candidates that already have a valid Tamil
    summary ahead of untranslated candidates without weakening rights or verification rules.
    When `require_existing_tamil_summary=True`, only selects candidates that already have
    a valid Tamil summary (useful when live AI translation is rate-limited or quota-capped).
    """
    del batch
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    target_date = slot_date_ist or get_ist_date(check_now)
    batch_cap = max(1, min(int(limit or 5), 10))
    freshness_cutoff = check_now - timedelta(hours=_ARTICLE_MAX_AGE_HOURS)

    recent_cutoff_date = target_date - timedelta(days=max(1, lookback_days))
    recent_cutoff_utc, _ = ist_day_bounds_utc(recent_cutoff_date)
    used_article_ids = set(
        DailyReelSlot.objects.filter(
            workspace=workspace,
            slot_date_ist__gte=recent_cutoff_date,
            article__isnull=False,
        )
        .exclude(status=DailyReelSlot.Status.SKIPPED)
        .values_list("article_id", flat=True)
    )
    if exclude_article_ids:
        used_article_ids.update(exclude_article_ids)
    # Also exclude stories already scheduled or published by legacy/manual pipelines.
    used_article_ids.update(
        ScheduledPost.objects.filter(
            workspace=workspace,
            status__in=[ContentDraft.Status.SCHEDULED, ContentDraft.Status.PROCESSING],
            draft__articles__isnull=False,
        ).values_list("draft__articles__id", flat=True)
    )
    used_article_ids.update(
        PublishedPost.objects.filter(
            workspace=workspace,
            published_at__gte=recent_cutoff_utc,
            draft__articles__isnull=False,
        ).values_list("draft__articles__id", flat=True)
    )
    used_hashes: set[str] = set()
    used_urls: set[str] = set()
    if used_article_ids:
        for chash, curl in NewsArticle.objects.filter(id__in=used_article_ids).values_list("content_hash", "canonical_url"):
            if chash:
                used_hashes.add(chash)
            if curl:
                used_urls.add(curl)

    ranked_pool: list[NewsArticle] = []
    seen_ids: set[Any] = set()
    for sel in (
        DailyNewsSelection.objects.select_related("article")
        .filter(workspace=workspace, selection_date=target_date)
        .order_by("rank")
    ):
        if sel.article_id not in seen_ids:
            ranked_pool.append(sel.article)
            seen_ids.add(sel.article_id)

    fallback_qs = (
        NewsArticle.objects.filter(
            workspace=workspace,
            is_duplicate=False,
            published_at__gte=freshness_cutoff,
        )
        .exclude(editorial_status=NewsArticle.EditorialStatus.REJECTED)
        .order_by("-rank_score", "-published_at")[:_FALLBACK_ARTICLE_SCAN_LIMIT]
    )
    for art in fallback_qs:
        if art.id not in seen_ids:
            ranked_pool.append(art)
            seen_ids.add(art.id)

    clean_ta_ids: set[Any] = set()
    if prefer_tamil_summary or require_existing_tamil_summary:
        clean_ta_ids = _preload_clean_tamil_summary_article_ids(ranked_pool)
        if require_existing_tamil_summary:
            ranked_pool = [art for art in ranked_pool if art.id in clean_ta_ids]
        elif prefer_tamil_summary and clean_ta_ids:
            # Stable partition: keep rank order within each group.
            ranked_pool = [art for art in ranked_pool if art.id in clean_ta_ids] + [
                art for art in ranked_pool if art.id not in clean_ta_ids
            ]

    selected: list[NewsArticle] = []
    for art in ranked_pool:
        if len(selected) >= batch_cap:
            break
        if art.id in used_article_ids:
            continue
        if art.content_hash and art.content_hash in used_hashes:
            continue
        if art.canonical_url and art.canonical_url in used_urls:
            continue
        # Never select expired stories even if referenced by a stale DailyNewsSelection row.
        if art.published_at and art.published_at < freshness_cutoff:
            if selection_stats is not None:
                selection_stats.setdefault("skipped", []).append(
                    {
                        "article_id": str(art.id),
                        "title": art.title[:80],
                        "reason": f"Article expired (older than {_ARTICLE_MAX_AGE_HOURS} hours).",
                    }
                )
                selection_stats["expired_count"] = int(selection_stats.get("expired_count") or 0) + 1
            continue
        eligible, elig_reason = is_article_eligible_for_auto_reel(
            art,
            check_image_rights=not require_cleared_rights,
        )
        if not eligible:
            if selection_stats is not None:
                selection_stats.setdefault("skipped", []).append(
                    {"article_id": str(art.id), "title": art.title[:80], "reason": elig_reason}
                )
            continue
        if require_cleared_rights:
            rights_ok, rights_reason = check_article_rights_for_publishing(art)
            if not rights_ok:
                eff_rights = get_article_effective_rights_status(art)
                if (
                    eff_rights != "rejected"
                    and getattr(workspace, "auto_discover_licensed_images", True)
                    and bool(getattr(workspace, "auto_approve_verified_cc_images", False))
                ):
                    _discover_wikimedia_if_needed(workspace, art)
                    rights_ok, rights_reason = check_article_rights_for_publishing(art)
            if not rights_ok:
                # Only allow automatic text-only fallback when the workspace owner explicitly enabled it.
                if bool(getattr(workspace, "enable_text_only_fallback", False)) and get_article_effective_rights_status(art) != "rejected":
                    art.text_only_approved = True
                    art.text_only_reason = "Workspace owner enabled automatic text-only fallback when no licensed visual was available."
                    art.image_visual_type = "text_only"
                    art.image_rights_status = "text_only_approved"
                    art.save(
                        update_fields=[
                            "text_only_approved",
                            "text_only_reason",
                            "image_visual_type",
                            "image_rights_status",
                            "updated_at",
                        ]
                    )
                    rights_ok = True
                else:
                    if selection_stats is not None:
                        selection_stats.setdefault("skipped", []).append(
                            {"article_id": str(art.id), "title": art.title[:80], "reason": rights_reason}
                        )
                    continue
        selected.append(art)
        used_article_ids.add(art.id)
        if art.content_hash:
            used_hashes.add(art.content_hash)
        if art.canonical_url:
            used_urls.add(art.canonical_url)

    return selected


def get_next_ist_reset_utc(now: datetime | None = None) -> datetime:
    """Return the UTC timestamp for the next 00:00 IST quota reset."""
    today_ist = get_ist_date(now)
    return ist_day_bounds_utc(today_ist + timedelta(days=1))[0]


def count_video_projects_today_ist(workspace: Workspace, now: datetime | None = None) -> int:
    """Count non-cancelled, non-failed VideoProject rows created during the current IST calendar day."""
    start_utc, end_utc = ist_day_bounds_utc(get_ist_date(now))
    return VideoProject.objects.filter(
        workspace=workspace,
        created_at__gte=start_utc,
        created_at__lt=end_utc,
    ).exclude(status__in=[VideoProject.Status.CANCELLED, VideoProject.Status.FAILED]).count()


def count_image_assets_today_ist(workspace: Workspace, now: datetime | None = None) -> int:
    """Count Image MediaAsset rows created during the current IST calendar day."""
    start_utc, end_utc = ist_day_bounds_utc(get_ist_date(now))
    return MediaAsset.objects.filter(
        workspace=workspace,
        asset_type=MediaAsset.AssetType.IMAGE,
        created_at__gte=start_utc,
        created_at__lt=end_utc,
    ).count()


def count_queued_image_renders_today_ist(workspace: Workspace, now: datetime | None = None) -> int:
    """
    Count queued/leased RENDER_IMAGE jobs scheduled to run on the current IST calendar day
    whose linked DailyReelSlot does not yet have a rendered IMAGE MediaAsset.
    Prevents over-booking MAX_IMAGES_DAILY before workers finish creating MediaAsset rows.
    """
    start_utc, end_utc = ist_day_bounds_utc(get_ist_date(now))
    active_jobs = list(
        AutomationJob.objects.filter(
            workspace=workspace,
            job_type=AutomationJob.JobType.RENDER_IMAGE,
            status__in=[AutomationJob.Status.QUEUED, AutomationJob.Status.LEASED],
        )
        .filter(
            Q(run_after__gte=start_utc, run_after__lt=end_utc)
            | Q(run_after__isnull=True, created_at__gte=start_utc, created_at__lt=end_utc)
        )
        .only("id", "payload")
    )
    if not active_jobs:
        return 0
    slot_ids: list[str] = []
    unlinked_count = 0
    for job in active_jobs:
        sid = str((job.payload or {}).get("daily_reel_slot_id") or "").strip()
        if sid:
            slot_ids.append(sid)
        else:
            try:
                unlinked_count += max(1, int((job.payload or {}).get("limit") or 1))
            except (TypeError, ValueError):
                unlinked_count += 1
    if not slot_ids:
        return unlinked_count
    slots_with_image = set(
        str(sid)
        for sid in DailyReelSlot.objects.filter(
            workspace=workspace,
            id__in=slot_ids,
            draft__media_assets__asset_type=MediaAsset.AssetType.IMAGE,
        ).values_list("id", flat=True)
    )
    pending_slot_jobs = sum(1 for sid in set(slot_ids) if sid not in slots_with_image)
    return unlinked_count + pending_slot_jobs


def count_video_renders_for_slot_date_ist(workspace: Workspace, slot_date_ist: date) -> int:
    """
    Count video renders attributed to a publishing day (`slot_date_ist`) in IST:
    - Non-cancelled VideoProjects linked to a DailyReelSlot on `slot_date_ist`
      (even if pre-rendered the previous night at 23:25 IST).
    - Non-cancelled VideoProjects NOT linked to any DailyReelSlot whose `created_at`
      falls on `slot_date_ist` IST (unless explicitly tagged for another `slot_date_ist`).
    - Non-skipped REEL DailyReelSlots on `slot_date_ist` that already have an article
      assigned but no VideoProject attached yet.
    """
    start_utc, end_utc = ist_day_bounds_utc(slot_date_ist)
    target_date_str = slot_date_ist.isoformat()
    all_slot_video_ids = set(
        DailyReelSlot.objects.filter(
            workspace=workspace,
            video_project__isnull=False,
        ).values_list("video_project_id", flat=True)
    )
    target_slot_video_ids = set(
        DailyReelSlot.objects.filter(
            workspace=workspace,
            slot_date_ist=slot_date_ist,
            video_project__isnull=False,
        ).values_list("video_project_id", flat=True)
    )
    linked_count = (
        VideoProject.objects.filter(workspace=workspace, id__in=target_slot_video_ids)
        .exclude(status__in=[VideoProject.Status.CANCELLED, VideoProject.Status.FAILED])
        .count()
        if target_slot_video_ids
        else 0
    )
    unlinked_qs = VideoProject.objects.filter(
        workspace=workspace,
        created_at__gte=start_utc,
        created_at__lt=end_utc,
    ).exclude(status__in=[VideoProject.Status.CANCELLED, VideoProject.Status.FAILED])
    if all_slot_video_ids:
        unlinked_qs = unlinked_qs.exclude(id__in=all_slot_video_ids)
    unlinked_count = 0
    for proj in unlinked_qs.only("id", "design_settings"):
        tagged_date = str((proj.design_settings or {}).get("slot_date_ist") or "").strip()
        if tagged_date and tagged_date != target_date_str:
            continue
        unlinked_count += 1
    reserved_without_project = (
        DailyReelSlot.objects.filter(
            workspace=workspace,
            slot_date_ist=slot_date_ist,
            post_type=ContentDraft.PostType.REEL,
            article__isnull=False,
            video_project__isnull=True,
        )
        .exclude(status=DailyReelSlot.Status.SKIPPED)
        .count()
    )
    return linked_count + unlinked_count + reserved_without_project


def count_image_renders_for_slot_date_ist(workspace: Workspace, slot_date_ist: date) -> int:
    """
    Count image renders attributed to a publishing day (`slot_date_ist`) in IST:
    - Image MediaAssets linked via Drafts to a DailyReelSlot on `slot_date_ist`
      (even if pre-rendered the previous night at 23:25 IST).
    - Image MediaAssets NOT linked to any DailyReelSlot whose `created_at` falls on `slot_date_ist` IST.
    - Non-skipped IMAGE DailyReelSlots on `slot_date_ist` already assigned an article
      that do not yet have a rendered IMAGE MediaAsset attached to their draft.
    """
    start_utc, end_utc = ist_day_bounds_utc(slot_date_ist)
    all_slot_img_ids = set(
        MediaAsset.objects.filter(
            workspace=workspace,
            asset_type=MediaAsset.AssetType.IMAGE,
            drafts__daily_reel_slots__isnull=False,
        ).values_list("id", flat=True)
    )
    target_slot_img_ids = set(
        MediaAsset.objects.filter(
            workspace=workspace,
            asset_type=MediaAsset.AssetType.IMAGE,
            drafts__daily_reel_slots__slot_date_ist=slot_date_ist,
        ).values_list("id", flat=True)
    )
    unlinked_qs = MediaAsset.objects.filter(
        workspace=workspace,
        asset_type=MediaAsset.AssetType.IMAGE,
        created_at__gte=start_utc,
        created_at__lt=end_utc,
    )
    if all_slot_img_ids:
        unlinked_qs = unlinked_qs.exclude(id__in=all_slot_img_ids)
    unlinked_count = unlinked_qs.count()

    assigned_image_slots = list(
        DailyReelSlot.objects.filter(
            workspace=workspace,
            slot_date_ist=slot_date_ist,
            post_type=ContentDraft.PostType.IMAGE,
            article__isnull=False,
        )
        .exclude(status=DailyReelSlot.Status.SKIPPED)
        .only("id", "draft_id")
    )
    draft_ids_with_img = set(
        DailyReelSlot.objects.filter(
            workspace=workspace,
            slot_date_ist=slot_date_ist,
            post_type=ContentDraft.PostType.IMAGE,
            draft__media_assets__asset_type=MediaAsset.AssetType.IMAGE,
        ).values_list("id", flat=True)
    )
    pending_assigned = sum(1 for s in assigned_image_slots if s.id not in draft_ids_with_img)
    return len(target_slot_img_ids) + unlinked_count + pending_assigned


def get_overnight_render_reserve(
    workspace: Workspace,
    *,
    now: datetime | None = None,
    target_date_ist: date | None = None,
) -> dict[str, int]:
    """
    Reserve calendar-day render capacity for tomorrow's first rolling cycle (00:00, 00:05, 00:10 IST)
    so daytime/manual renders cannot starve overnight pre-rendering on a rolling 24/7 workspace.
    Returns zeros when preparing tomorrow's cycle itself or in fixed_batches mode.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    today_ist = get_ist_date(check_now)
    mode = getattr(workspace, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7)
    is_rolling = (
        bool(getattr(workspace, "auto_24_7_enabled", False))
        and mode != Workspace.ScheduleMode.FIXED_BATCHES
    )
    if not is_rolling:
        return {"videos": 0, "images": 0}
    if target_date_ist is not None and target_date_ist > today_ist:
        return {"videos": 0, "images": 0}

    tomorrow_ist = today_ist + timedelta(days=1)
    tomorrow_c1 = list(
        DailyReelSlot.objects.filter(
            workspace=workspace,
            slot_date_ist=tomorrow_ist,
            cycle_index=1,
        ).only("post_type", "status", "article_id", "video_project_id")
    )
    if not tomorrow_c1:
        return {"videos": 1, "images": 2}
    videos_needed = sum(
        1
        for s in tomorrow_c1
        if s.post_type == ContentDraft.PostType.REEL
        and s.status == DailyReelSlot.Status.PENDING
        and s.article_id is None
        and s.video_project_id is None
    )
    images_needed = sum(
        1
        for s in tomorrow_c1
        if s.post_type == ContentDraft.PostType.IMAGE
        and s.status == DailyReelSlot.Status.PENDING
        and s.article_id is None
    )
    return {"videos": min(1, videos_needed), "images": min(2, images_needed)}


def sync_slot_after_cancel(
    scheduled: ScheduledPost | None,
    *,
    reason: str = "Scheduled post was cancelled.",
) -> int:
    """
    Synchronize DailyReelSlot rows linked to a cancelled/deleted ScheduledPost so the
    dashboard never shows a cancelled post as ready, container_ready, or remaining.
    Never modifies slots that are already published.
    """
    if scheduled is None:
        return 0
    if scheduled.draft_id and PublishedPost.objects.filter(draft_id=scheduled.draft_id).exists():
        return 0
    clean_reason = (reason or "Scheduled post was cancelled.")[:500]
    updated = 0
    qs = DailyReelSlot.objects.filter(scheduled_post_id=scheduled.id).exclude(
        status=DailyReelSlot.Status.PUBLISHED
    )
    for slot in qs:
        if slot.status == DailyReelSlot.Status.SKIPPED and slot.skip_or_error_reason:
            continue
        slot.status = DailyReelSlot.Status.SKIPPED
        slot.skip_or_error_reason = clean_reason
        slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
        updated += 1
    return updated


def _pick_tamil_voice(workspace: Workspace) -> VoiceConfiguration | None:
    from apps.videos.voice_defaults import pick_workspace_default_voice_config

    return pick_workspace_default_voice_config(workspace, "ta", ensure_seeded=True)


def _discover_wikimedia_if_needed(workspace: Workspace, article: NewsArticle) -> None:
    from apps.news.media_providers import discover_multi_source_visual, has_extra_media_providers_enabled

    rights_status = get_article_effective_rights_status(article)
    if (
        getattr(workspace, "auto_discover_licensed_images", True)
        and not bool(getattr(article, "text_only_approved", False))
        and rights_status not in {"authorized", "text_only_approved"}
    ):
        try:
            if has_extra_media_providers_enabled(workspace):
                discover_multi_source_visual(article, timeout=8, validate_remote_bytes=True, use_ai_metadata=False)
            else:
                discover_and_apply_licensed_image(article, timeout=8, validate_remote_bytes=True)
            article.refresh_from_db()
        except Exception as exc:
            logger.warning("Licensed media discovery skipped for article %s: %s", article.id, exc)


def _is_clean_tamil_summary(summary: NewsSummary | None) -> tuple[bool, list[str]]:
    if not summary:
        return False, ["Missing Tamil summary."]
    reasons: list[str] = []
    ok_h, errs_h, _ = validate_tamil_visual_text(
        summary.headline or "", field_name="summary.headline", min_tamil_chars=2, allow_empty=False
    )
    if not ok_h:
        reasons.extend(errs_h)
    ok_s, errs_s, _ = validate_tamil_visual_text(
        summary.summary or "", field_name="summary.summary", min_tamil_chars=6, allow_empty=False
    )
    if not ok_s:
        reasons.extend(errs_s)
    for idx, kf in enumerate(list(summary.key_facts or []), start=1):
        kf_text = str(kf or "").strip()
        if not kf_text:
            continue
        ok_k, errs_k, _ = validate_tamil_visual_text(
            kf_text, field_name=f"summary.key_facts[{idx}]", min_tamil_chars=2, allow_empty=True
        )
        if not ok_k:
            reasons.extend(errs_k)
    cap_text = str(summary.caption or "").strip()
    if cap_text:
        ok_c, errs_c, _ = validate_tamil_visual_text(
            cap_text, field_name="summary.caption", min_tamil_chars=2, allow_empty=True, allow_hashtags=True
        )
        if not ok_c:
            reasons.extend(errs_c)
    return len(reasons) == 0, reasons


def _ensure_tamil_summary(article: NewsArticle) -> NewsSummary | None:
    from apps.ai_agents.services import summarize_article_with_gemini

    _set_last_tamil_summary_error()
    summary = NewsSummary.objects.filter(article=article, language="ta").first()
    was_contaminated = False
    if summary:
        clean_ok, clean_reasons = _is_clean_tamil_summary(summary)
        if clean_ok:
            return summary
        was_contaminated = True
        logger.warning(
            "Existing Tamil summary for article %s failed validation (%s); regenerating via Gemini.",
            article.id,
            "; ".join(clean_reasons[:3]),
        )

    try:
        regenerated = summarize_article_with_gemini(article, language="ta")
        clean_ok, clean_reasons = _is_clean_tamil_summary(regenerated)
        if clean_ok:
            return regenerated
        joined = "; ".join(clean_reasons[:3]) or "Missing valid Tamil summary."
        _set_last_tamil_summary_error(joined, is_global=False, is_retryable=False)
        logger.warning(
            "Regenerated Tamil summary for article %s failed validation (%s).",
            article.id,
            joined,
        )
        return None
    except Exception as exc:
        err_info = _classify_ai_error(exc)
        _set_last_tamil_summary_error(
            err_info["reason"],
            is_global=err_info["is_global"],
            is_retryable=err_info["is_retryable"],
            error_kind=err_info["error_kind"],
            retry_after_seconds=err_info["retry_after_seconds"],
        )
        logger.warning("Tamil Gemini summary failed for article %s: %s", article.id, err_info["reason"])
        return None if was_contaminated else summary


def _create_single_article_tamil_reel_project(
    workspace: Workspace,
    article: NewsArticle,
    slot: DailyReelSlot,
    *,
    skip_ai_script: bool = False,
) -> VideoProject:
    """
    Create ONE individual 1080x1920 (9:16) Tamil VideoProject for a single article.
    Validates every Tamil visual/caption/subtitle/spoken field before persisting any DB rows.
    """
    from apps.ai_agents.services import generate_video_script
    from apps.videos.urls import _build_deterministic_scenes, _build_draft_srt, _ensure_workspace_default_voices

    _set_last_reel_ai_error()
    _ensure_workspace_default_voices(workspace)
    voice_cfg = _pick_tamil_voice(workspace)
    art_cat_norm = (article.category or "").strip().lower().replace("-", "_").replace(" ", "_")
    is_breaking_story = art_cat_norm in {"breaking", "breaking_news", "urgent_alert"}
    template_id = pick_default_template_id(
        "ta",
        video_type="single",
        category=article.category or "",
        is_breaking=is_breaking_story,
    )

    from apps.ai_agents.services import ai_call_priority

    _discover_wikimedia_if_needed(workspace, article)
    with ai_call_priority("reel"):
        summary = _ensure_tamil_summary(article)
    sum_err = _get_last_tamil_summary_error()
    if sum_err.get("is_global"):
        _set_last_reel_ai_error(
            str(sum_err.get("reason") or ""),
            is_global=True,
            is_retryable=bool(sum_err.get("is_retryable")),
            error_kind=str(sum_err.get("error_kind") or ""),
            retry_after_seconds=sum_err.get("retry_after_seconds"),
        )
    if summary:
        sum_foreign = detect_foreign_scripts(
            f"{summary.headline or ''}\n{summary.summary or ''}\n{summary.caption or ''}",
            expected_lang="ta",
        )
        if sum_foreign:
            raise TamilReelContentError(
                f"Tamil summary contains unexpected non-Tamil script: {format_foreign_script_error(sum_foreign)}"
            )

    opening_hook = ""
    narration_script = ""
    scene_payloads: list[dict[str, Any]] = []
    script_err: Exception | None = None
    if skip_ai_script:
        det = _build_deterministic_scenes([article], "ta", 35)
        opening_hook = str(det.get("opening_hook") or "")
        narration_script = str(det.get("narration_script") or "")
        for idx, sc in enumerate(det.get("scenes") or []):
            scene_payloads.append(
                {
                    "order_index": idx,
                    "headline": str(sc.get("headline") or article.title)[:200],
                    "on_screen_text": str(sc.get("on_screen_text") or "")[:400],
                    "narration_text": str(sc.get("narration_text") or article.title)[:800],
                    "visual_instruction": str(sc.get("visual_instruction") or "")[:255],
                    "duration_seconds": max(3.0, min(15.0, float(sc.get("duration_seconds") or 6.0))),
                    "source_credit": str(sc.get("source_credit") or article.image_credit or article.publisher_name)[:180],
                }
            )
    else:
        try:
            script = generate_video_script(workspace, [article], language="ta", target_seconds=35)
            opening_hook = script.opening_hook
            narration_script = script.narration_script
            for idx, sc in enumerate(script.scenes[:5]):
                scene_payloads.append(
                    {
                        "order_index": idx,
                        "headline": str(sc.headline or (summary.headline if summary else article.title))[:200],
                        "on_screen_text": str(sc.on_screen_text or "")[:400],
                        "narration_text": str(sc.narration_text or sc.headline or article.title)[:800],
                        "visual_instruction": str(sc.visual_instruction or "")[:255],
                        "duration_seconds": max(3.0, min(15.0, float(sc.duration_seconds or 6.0))),
                        "source_credit": str(sc.source_credit or article.image_credit or article.publisher_name)[:180],
                    }
                )
        except Exception as exc:
            script_err = exc
            err_info = _classify_ai_error(exc)
            if err_info["is_global"]:
                _set_last_reel_ai_error(
                    err_info["reason"],
                    is_global=True,
                    is_retryable=err_info["is_retryable"],
                    error_kind=err_info["error_kind"],
                    retry_after_seconds=err_info["retry_after_seconds"],
                )
            logger.warning("Tamil script generation fallback for article %s: %s", article.id, exc)
            det = _build_deterministic_scenes([article], "ta", 35)
        if not skip_ai_script and script_err is not None:
            opening_hook = str(det.get("opening_hook") or "")
            narration_script = str(det.get("narration_script") or "")
            for idx, sc in enumerate(det.get("scenes") or []):
                scene_payloads.append(
                    {
                        "order_index": idx,
                        "headline": str(sc.get("headline") or article.title)[:200],
                        "on_screen_text": str(sc.get("on_screen_text") or "")[:400],
                        "narration_text": str(sc.get("narration_text") or article.title)[:800],
                        "visual_instruction": str(sc.get("visual_instruction") or "")[:255],
                        "duration_seconds": max(3.0, min(15.0, float(sc.get("duration_seconds") or 6.0))),
                        "source_credit": str(sc.get("source_credit") or article.image_credit or article.publisher_name)[:180],
                    }
                )

    text_only_approved = bool(getattr(article, "text_only_approved", False))
    design_settings: dict[str, Any] = {
        "text_only_approved": text_only_approved,
        "daily_reel_slot_id": str(slot.id),
        "slot_date_ist": slot.slot_date_ist.isoformat(),
        "slot_time_ist": slot.slot_time_ist,
        "slot_batch": slot.batch,
        "cycle_index": slot.cycle_index,
        "brand_label": "ISMA TAMIL NEWS",
        "is_breaking_story": is_breaking_story,
    }
    if text_only_approved:
        design_settings["background_image_url"] = ""
        design_settings["scene_image_overrides"] = {}

    draft_srt = _build_draft_srt(narration_script, 35.0) if narration_script else ""
    first_scene_head = str((scene_payloads[0] if scene_payloads else {}).get("headline") or "").strip()
    if summary and validate_tamil_visual_text(summary.headline or "", field_name="title", min_tamil_chars=2, allow_empty=False)[0]:
        project_title = str(summary.headline).strip()[:200]
    elif first_scene_head and validate_tamil_visual_text(first_scene_head, field_name="title", min_tamil_chars=2, allow_empty=False)[0]:
        project_title = first_scene_head[:200]
    else:
        project_title = (opening_hook or (summary.headline if summary else article.title))[:200]

    bundle = validate_tamil_video_bundle(
        scenes=scene_payloads,
        narration_script=narration_script,
        opening_hook=opening_hook,
        ticker=str(design_settings.get("ticker_text") or ""),
        subtitles_srt=draft_srt,
        title=project_title,
        require_opening_hook=True,
        require_narration_script=True,
    )
    if not bundle["is_valid"]:
        prefix = f"Script fallback validation failed ({script_err}); " if script_err else ""
        if script_err is not None:
            err_info = _classify_ai_error(script_err)
            if err_info["is_global"] and err_info["is_retryable"]:
                raise TamilReelAIDeferredError(
                    err_info["reason"],
                    error_kind=err_info["error_kind"],
                    retry_after_seconds=err_info["retry_after_seconds"],
                )
        if sum_err.get("is_global") and sum_err.get("is_retryable"):
            raise TamilReelAIDeferredError(
                str(sum_err.get("reason") or "Tamil summary AI unavailable."),
                error_kind=str(sum_err.get("error_kind") or "provider_rate_limit"),
                retry_after_seconds=sum_err.get("retry_after_seconds"),
            )
        raise TamilReelContentError(
            prefix + "Tamil Reel pre-save validation failed: " + " ".join(bundle["errors"])[:280]
        )

    with transaction.atomic():
        project = VideoProject.objects.create(
            workspace=workspace,
            title=project_title,
            video_type="single",
            language="ta",
            target_duration_seconds=35,
            aspect_ratio="9:16",
            fps=30,
            bitrate="5000k",
            template_id=template_id,
            design_settings=design_settings,
            voice_config=voice_cfg,
            opening_hook=opening_hook,
            narration_script=narration_script,
            subtitles_srt=draft_srt,
            status=VideoProject.Status.QUEUED,
        )
        project.source_articles.add(article)
        for sc in scene_payloads:
            VideoScene.objects.create(
                project=project,
                source_article=article,
                order_index=sc["order_index"],
                headline=sc["headline"],
                on_screen_text=sc["on_screen_text"],
                narration_text=sc["narration_text"],
                visual_instruction=sc["visual_instruction"],
                duration_seconds=sc["duration_seconds"],
                transition="crossfade",
                source_credit=sc["source_credit"],
            )
    return project


def prepare_cycle_content(
    workspace: Workspace,
    *,
    cycle_index: int | None = None,
    slot_date_ist: date | None = None,
    dry_run: bool | None = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Prepare the upcoming (or specified) 2-hour cycle's 3 distinct slots:
      - 1 individual 1080x1920 Tamil Reel (RENDER_VIDEO)
      - 2 individual branded Tamil Image posts (RENDER_IMAGE, limit=1 each)
    Strictly honors MAX_VIDEOS_DAILY, MAX_IMAGES_DAILY, deduplication, and rights safeguards.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    lead_minutes = int(getattr(settings, "CYCLE_PREPARE_LEAD_MINUTES", 35) or 35)
    target_date = slot_date_ist or get_ist_date(check_now)
    effective_dry_run = is_dry_run_enforced(dry_run)

    slots = ensure_daily_reel_slots(workspace, slot_date_ist=target_date, now=check_now)

    overdue_skipped_slots: list[dict[str, Any]] = []
    # Pick target cycle: explicit cycle_index OR earliest cycle with pending unassigned slots
    # whose start is either upcoming within lead window or currently active.
    if cycle_index is not None:
        target_cycle = int(cycle_index)
    else:
        overdue_cutoff = check_now - timedelta(minutes=15)
        for overdue_slot in slots:
            if (
                overdue_slot.status == DailyReelSlot.Status.PENDING
                and overdue_slot.article_id is None
                and overdue_slot.scheduled_for < overdue_cutoff
            ):
                prior_reason = (overdue_slot.skip_or_error_reason or "").strip()
                if prior_reason and not prior_reason.lower().startswith("skipped overdue"):
                    overdue_reason = (
                        f"Skipped overdue unassigned slot ({overdue_slot.slot_time_ist} IST): "
                        f"preparation window expired ({prior_reason})"
                    )[:300]
                else:
                    overdue_reason = (
                        f"Skipped overdue unassigned slot ({overdue_slot.slot_time_ist} IST): "
                        "preparation window expired before an eligible verified article with valid Tamil summary "
                        "and cleared visual rights was prepared."
                    )[:300]
                overdue_slot.status = DailyReelSlot.Status.SKIPPED
                overdue_slot.skip_or_error_reason = overdue_reason
                overdue_slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                overdue_skipped_slots.append(
                    {
                        "slot_id": str(overdue_slot.id),
                        "post_type": overdue_slot.post_type,
                        "slot_time_ist": overdue_slot.slot_time_ist,
                        "status": overdue_slot.status,
                        "reason": overdue_reason,
                    }
                )
        upcoming_pending = [
            s
            for s in slots
            if s.status == DailyReelSlot.Status.PENDING
            and s.article_id is None
            and s.scheduled_for >= overdue_cutoff
            and s.scheduled_for <= check_now + timedelta(minutes=lead_minutes + 120)
        ]
        # Overnight midnight rollover: e.g. 23:25-23:59 IST prepares next day's 00:00 IST cycle.
        if not upcoming_pending and slot_date_ist is None:
            tomorrow_date = target_date + timedelta(days=1)
            tomorrow_slots = ensure_daily_reel_slots(workspace, slot_date_ist=tomorrow_date, now=check_now)
            tomorrow_due_prep = [
                s
                for s in tomorrow_slots
                if s.status == DailyReelSlot.Status.PENDING
                and s.article_id is None
                and s.scheduled_for <= check_now + timedelta(minutes=lead_minutes)
            ]
            if tomorrow_due_prep:
                target_date = tomorrow_date
                slots = tomorrow_slots
                upcoming_pending = tomorrow_due_prep
        if not upcoming_pending:
            upcoming_pending = [
                s
                for s in slots
                if s.status == DailyReelSlot.Status.PENDING
                and s.article_id is None
                and s.scheduled_for >= overdue_cutoff
            ]
        target_cycle = upcoming_pending[0].cycle_index if upcoming_pending else 0

    cycle_slots = [
        s
        for s in slots
        if s.cycle_index == target_cycle
        and s.status == DailyReelSlot.Status.PENDING
        and s.article_id is None
    ]
    if not cycle_slots:
        return {
            "workspace_id": str(workspace.id),
            "slot_date_ist": target_date.isoformat(),
            "cycle_index": target_cycle,
            "dry_run": effective_dry_run,
            "total_slots": len(slots),
            "prepared_count": 0,
            "reels_prepared": 0,
            "images_prepared": 0,
            "skipped_count": len(overdue_skipped_slots),
            "deferred_count": 0,
            "deferred": False,
            "retry_after_utc": None,
            "slots": overdue_skipped_slots,
            "reason": "No unassigned pending slots for this cycle.",
        }

    today_ist = get_ist_date(check_now)
    next_reset_utc = get_next_ist_reset_utc(check_now)
    max_videos_daily = max(1, int(getattr(settings, "MAX_VIDEOS_DAILY", 12) or 12))
    max_images_daily = max(1, int(getattr(settings, "MAX_IMAGES_DAILY", 24) or 24))

    # Publishing-day usage attributed strictly to `target_date` (IST slot publishing date).
    videos_used_target = count_video_renders_for_slot_date_ist(workspace, target_date)
    images_used_target = count_image_renders_for_slot_date_ist(workspace, target_date)
    target_video_quota = max(0, max_videos_daily - videos_used_target)
    target_image_quota = max(0, max_images_daily - images_used_target)

    # Calendar-day actual service usage on `today_ist` (protects real daily render limits).
    calendar_videos_today = count_video_projects_today_ist(workspace, now=check_now)
    calendar_images_today = (
        count_image_assets_today_ist(workspace, now=check_now)
        + count_queued_image_renders_today_ist(workspace, now=check_now)
    )
    calendar_video_quota = max(0, max_videos_daily - calendar_videos_today)
    calendar_image_quota = max(0, max_images_daily - calendar_images_today)
    overnight_reserve = get_overnight_render_reserve(
        workspace,
        now=check_now,
        target_date_ist=target_date,
    )

    video_quota = min(target_video_quota, calendar_video_quota)
    image_quota = min(target_image_quota, calendar_image_quota)

    # Select distinct verified stories — prioritize eligible articles that already have clean Tamil summaries.
    selection_stats: dict[str, Any] = {"skipped": []}
    articles = select_batch_articles(
        workspace,
        DailyReelSlot.Batch.ROLLING,
        limit=len(cycle_slots),
        slot_date_ist=target_date,
        now=check_now,
        require_cleared_rights=True,
        selection_stats=selection_stats,
        prefer_tamil_summary=True,
    )

    prepared_reels = 0
    prepared_images = 0
    skipped_count = len(overdue_skipped_slots)
    deferred_count = 0
    earliest_retry_at: datetime | None = None
    updated_slots: list[dict[str, Any]] = list(overdue_skipped_slots)
    pending_articles: list[NewsArticle] = [a for a in articles if a]
    excluded_article_ids: set[Any] = set()
    ai_block_state: dict[str, Any] = {
        "blocked": False,
        "retryable": False,
        "reason": "",
        "error_kind": "",
        "retry_after_seconds": None,
    }

    def _record_retry_at(retry_dt: datetime) -> None:
        nonlocal earliest_retry_at
        if earliest_retry_at is None or retry_dt < earliest_retry_at:
            earliest_retry_at = retry_dt

    def _pop_next_article(
        *,
        prefer_tamil_summary: bool = False,
        require_existing_tamil_summary: bool = False,
    ) -> NewsArticle | None:
        if not prefer_tamil_summary and not require_existing_tamil_summary and pending_articles:
            return pending_articles.pop(0)
        exclude_now = set(excluded_article_ids)
        repl = select_batch_articles(
            workspace,
            DailyReelSlot.Batch.ROLLING,
            limit=1,
            slot_date_ist=target_date,
            now=check_now,
            require_cleared_rights=True,
            selection_stats=selection_stats,
            exclude_article_ids=exclude_now,
            prefer_tamil_summary=prefer_tamil_summary,
            require_existing_tamil_summary=require_existing_tamil_summary,
        )
        if repl:
            pending_articles[:] = [a for a in pending_articles if a.id != repl[0].id]
            return repl[0]
        if not require_existing_tamil_summary and pending_articles:
            return pending_articles.pop(0)
        return None

    for slot in cycle_slots:
        slot_is_upcoming = target_date > today_ist or slot.scheduled_for >= check_now - timedelta(minutes=15)
        if slot.post_type == ContentDraft.PostType.REEL and video_quota <= 0:
            if target_video_quota > 0 and calendar_video_quota <= 0 and slot_is_upcoming:
                # Real calendar-day resource limit hit before midnight IST: defer and retry after reset.
                slot.status = DailyReelSlot.Status.PENDING
                slot.skip_or_error_reason = (
                    f"Deferred until IST quota reset (00:00 IST): Daily video render limit reached "
                    f"(MAX_VIDEOS_DAILY={max_videos_daily}) on {today_ist.isoformat()}; "
                    f"will retry for publishing date {target_date.isoformat()}."
                )
                slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                deferred_count += 1
                _record_retry_at(next_reset_utc)
                updated_slots.append(
                    {
                        "slot_id": str(slot.id),
                        "post_type": slot.post_type,
                        "slot_time_ist": slot.slot_time_ist,
                        "status": slot.status,
                        "deferred": True,
                        "retry_after_utc": to_utc_iso(next_reset_utc),
                        "reason": slot.skip_or_error_reason,
                    }
                )
                continue
            slot.status = DailyReelSlot.Status.SKIPPED
            slot.skip_or_error_reason = (
                f"Daily video render limit reached (MAX_VIDEOS_DAILY={max_videos_daily}) "
                f"for publishing date {target_date.isoformat()}."
            )
            slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
            skipped_count += 1
            updated_slots.append({"slot_id": str(slot.id), "post_type": slot.post_type, "slot_time_ist": slot.slot_time_ist, "status": slot.status, "reason": slot.skip_or_error_reason})
            continue
        if slot.post_type == ContentDraft.PostType.IMAGE and image_quota <= 0:
            if target_image_quota > 0 and calendar_image_quota <= 0 and slot_is_upcoming:
                # Real calendar-day resource limit hit before midnight IST: defer and retry after reset.
                slot.status = DailyReelSlot.Status.PENDING
                slot.skip_or_error_reason = (
                    f"Deferred until IST quota reset (00:00 IST): Daily image render limit reached "
                    f"(MAX_IMAGES_DAILY={max_images_daily}) on {today_ist.isoformat()}; "
                    f"will retry for publishing date {target_date.isoformat()}."
                )
                slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                deferred_count += 1
                _record_retry_at(next_reset_utc)
                updated_slots.append(
                    {
                        "slot_id": str(slot.id),
                        "post_type": slot.post_type,
                        "slot_time_ist": slot.slot_time_ist,
                        "status": slot.status,
                        "deferred": True,
                        "retry_after_utc": to_utc_iso(next_reset_utc),
                        "reason": slot.skip_or_error_reason,
                    }
                )
                continue
            slot.status = DailyReelSlot.Status.SKIPPED
            slot.skip_or_error_reason = (
                f"Daily image render limit reached (MAX_IMAGES_DAILY={max_images_daily}) "
                f"for publishing date {target_date.isoformat()}."
            )
            slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
            skipped_count += 1
            updated_slots.append({"slot_id": str(slot.id), "post_type": slot.post_type, "slot_time_ist": slot.slot_time_ist, "status": slot.status, "reason": slot.skip_or_error_reason})
            continue
        if ai_block_state["blocked"]:
            article = _pop_next_article(
                prefer_tamil_summary=True,
                require_existing_tamil_summary=True,
            )
            if article is None:
                err_detail = str(ai_block_state["reason"] or "Tamil translation temporarily unavailable.")
                if ai_block_state["retryable"] and slot_is_upcoming:
                    defer_reason, retry_at = _format_ai_deferral(
                        str(ai_block_state.get("error_kind") or ""),
                        err_detail,
                        check_now=check_now,
                        next_reset_utc=next_reset_utc,
                        retry_after_seconds=ai_block_state.get("retry_after_seconds"),
                    )
                    slot.skip_or_error_reason = defer_reason
                    slot.status = DailyReelSlot.Status.PENDING
                    slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                    deferred_count += 1
                    _record_retry_at(retry_at)
                    updated_slots.append(
                        {
                            "slot_id": str(slot.id),
                            "post_type": slot.post_type,
                            "slot_time_ist": slot.slot_time_ist,
                            "status": slot.status,
                            "deferred": True,
                            "retry_after_utc": to_utc_iso(retry_at),
                            "reason": slot.skip_or_error_reason,
                        }
                    )
                else:
                    slot.status = DailyReelSlot.Status.SKIPPED
                    slot_label = "Reel" if slot.post_type == ContentDraft.PostType.REEL else "Image"
                    if ai_block_state["retryable"] and not slot_is_upcoming:
                        slot.skip_or_error_reason = (
                            f"Skipped expired {slot_label} slot ({slot.slot_time_ist} IST): "
                            f"preparation window expired during AI deferral ({err_detail})"
                        )[:300]
                    else:
                        slot.skip_or_error_reason = f"Tamil summary unavailable: {err_detail}"[:300]
                    slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                    skipped_count += 1
                    updated_slots.append(
                        {
                            "slot_id": str(slot.id),
                            "post_type": slot.post_type,
                            "slot_time_ist": slot.slot_time_ist,
                            "status": slot.status,
                            "reason": slot.skip_or_error_reason,
                        }
                    )
                continue
        else:
            article = _pop_next_article()
        if article is None:
            skipped_items = selection_stats.get("skipped") or []
            if skipped_items:
                top_reason = str(skipped_items[0].get("reason") or "")[:160]
                slot.skip_or_error_reason = (
                    f"No eligible unique verified article with cleared visual rights "
                    f"({len(skipped_items)} candidate(s) skipped; e.g., {top_reason})."
                )[:300]
            else:
                slot.skip_or_error_reason = "No eligible unique verified article available for this cycle slot."
            slot.status = DailyReelSlot.Status.SKIPPED
            slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
            skipped_count += 1
            updated_slots.append({"slot_id": str(slot.id), "post_type": slot.post_type, "slot_time_ist": slot.slot_time_ist, "status": slot.status, "reason": slot.skip_or_error_reason})
            continue

        excluded_article_ids.add(article.id)
        with transaction.atomic():
            locked_slot = DailyReelSlot.objects.select_for_update().get(id=slot.id)
            if locked_slot.article_id is not None:
                continue

            if locked_slot.post_type == ContentDraft.PostType.REEL:
                existing_vp = locked_slot.video_project
                reuse_existing_vp = bool(
                    existing_vp is not None
                    and existing_vp.status not in {VideoProject.Status.CANCELLED, VideoProject.Status.FAILED}
                )
                chosen_article = article
                project = None
                last_reel_err = ""
                if reuse_existing_vp:
                    from apps.videos.urls import _validate_existing_tamil_project

                    existing_scenes = list(existing_vp.scenes.order_by("order_index"))
                    if existing_scenes and not _validate_existing_tamil_project(existing_vp, existing_scenes)["is_valid"]:
                        reuse_existing_vp = False
                    else:
                        project = existing_vp

                reel_ai_deferred: TamilReelAIDeferredError | None = None
                if project is None:
                    candidate_queue = [article]
                    max_replacements = 3 if slot_is_upcoming else 0
                    for _attempt in range(max_replacements + 1):
                        if _attempt >= len(candidate_queue):
                            repl_art = _pop_next_article(prefer_tamil_summary=True)
                            if repl_art is None:
                                break
                            excluded_article_ids.add(repl_art.id)
                            candidate_queue.append(repl_art)
                        cand = candidate_queue[_attempt]
                        try:
                            with transaction.atomic():
                                project = _create_single_article_tamil_reel_project(
                                    workspace,
                                    cand,
                                    locked_slot,
                                    skip_ai_script=bool(ai_block_state["blocked"]),
                                )
                            chosen_article = cand
                            reel_ai_err = _get_last_reel_ai_error()
                            if reel_ai_err.get("is_global"):
                                ai_block_state["blocked"] = True
                                ai_block_state["retryable"] = bool(reel_ai_err.get("is_retryable"))
                                ai_block_state["reason"] = str(reel_ai_err.get("reason") or "")
                                ai_block_state["error_kind"] = str(reel_ai_err.get("error_kind") or "")
                                ai_block_state["retry_after_seconds"] = reel_ai_err.get("retry_after_seconds")
                            break
                        except TamilReelAIDeferredError as exc:
                            reel_ai_deferred = exc
                            last_reel_err = str(exc)
                            ai_block_state["blocked"] = True
                            ai_block_state["retryable"] = True
                            ai_block_state["reason"] = str(exc)
                            ai_block_state["error_kind"] = exc.error_kind
                            ai_block_state["retry_after_seconds"] = exc.retry_after_seconds
                            break
                        except TamilReelContentError as exc:
                            last_reel_err = str(exc)
                            logger.warning(
                                "Tamil Reel story %s skipped for slot %s (%s): %s",
                                cand.id,
                                locked_slot.slot_time_ist,
                                cand.publisher_name,
                                last_reel_err[:200],
                            )
                            continue

                if project is None:
                    if reel_ai_deferred is not None and slot_is_upcoming:
                        defer_reason, retry_at = _format_ai_deferral(
                            reel_ai_deferred.error_kind,
                            str(reel_ai_deferred),
                            check_now=check_now,
                            next_reset_utc=next_reset_utc,
                            retry_after_seconds=reel_ai_deferred.retry_after_seconds,
                        )
                        locked_slot.status = DailyReelSlot.Status.PENDING
                        locked_slot.skip_or_error_reason = defer_reason
                        locked_slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                        deferred_count += 1
                        _record_retry_at(retry_at)
                        updated_slots.append(
                            {
                                "slot_id": str(locked_slot.id),
                                "post_type": locked_slot.post_type,
                                "slot_time_ist": locked_slot.slot_time_ist,
                                "status": locked_slot.status,
                                "deferred": True,
                                "retry_after_utc": to_utc_iso(retry_at),
                                "reason": locked_slot.skip_or_error_reason,
                            }
                        )
                        continue
                    locked_slot.status = DailyReelSlot.Status.SKIPPED
                    if reel_ai_deferred is not None and not slot_is_upcoming:
                        locked_slot.skip_or_error_reason = (
                            f"Skipped expired Reel slot ({locked_slot.slot_time_ist} IST): "
                            f"preparation window expired during AI deferral ({last_reel_err})"
                        )[:300]
                    else:
                        locked_slot.skip_or_error_reason = (
                            f"Tamil validation failed after bounded retries; no clean replacement found: {last_reel_err}"
                        )[:300]
                    locked_slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                    skipped_count += 1
                    updated_slots.append(
                        {
                            "slot_id": str(locked_slot.id),
                            "post_type": locked_slot.post_type,
                            "slot_time_ist": locked_slot.slot_time_ist,
                            "status": locked_slot.status,
                            "reason": locked_slot.skip_or_error_reason,
                        }
                    )
                    continue

                locked_slot.article = chosen_article
                locked_slot.video_project = project
                locked_slot.status = DailyReelSlot.Status.RENDERING
                locked_slot.skip_or_error_reason = ""
                locked_slot.save(update_fields=["article", "video_project", "status", "skip_or_error_reason", "updated_at"])

                from apps.videos.voice_defaults import resolve_workspace_default_voice_id

                resolved_voice_id = (
                    project.voice_config.voice_id
                    if project.voice_config_id and project.voice_config
                    else resolve_workspace_default_voice_id(workspace, "ta")
                )
                AutomationJob.objects.get_or_create(
                    idempotency_key=f"reel_render:{locked_slot.id}",
                    defaults={
                        "workspace": workspace,
                        "job_type": AutomationJob.JobType.RENDER_VIDEO,
                        "payload": {
                            "video_project_id": str(project.id),
                            "article_ids": [str(chosen_article.id)],
                            "template_id": project.template_id,
                            "language": "ta",
                            "voice_id": resolved_voice_id,
                            "dry_run": effective_dry_run,
                            "schedule": not effective_dry_run,
                            "daily_reel_slot_id": str(locked_slot.id),
                            "slot_date_ist": target_date.isoformat(),
                            "target_publish_date_ist": target_date.isoformat(),
                            "slot_scheduled_for": to_utc_iso(locked_slot.scheduled_for),
                            "excluded_article_ids": [str(aid) for aid in excluded_article_ids],
                            "replacement_attempt": 0,
                        },
                        "status": AutomationJob.Status.QUEUED,
                        "priority": 2,
                        "run_after": check_now,
                    },
                )
                video_quota -= 1
                target_video_quota = max(0, target_video_quota - 1)
                calendar_video_quota = max(0, calendar_video_quota - 1)
                prepared_reels += 1
                updated_slots.append(
                    {
                        "slot_id": str(locked_slot.id),
                        "post_type": locked_slot.post_type,
                        "slot_time_ist": locked_slot.slot_time_ist,
                        "status": locked_slot.status,
                        "article_id": str(chosen_article.id),
                        "video_project_id": str(project.id),
                    }
                )
            else:
                chosen_img_article = article
                img_ready = False
                last_img_err = ""
                deferred_for_ai = False
                candidate_img_queue = [article]
                max_img_repl = _MAX_IMAGE_REPLACEMENT_ATTEMPTS if slot_is_upcoming else 0
                for _attempt in range(max_img_repl + 1):
                    if _attempt >= len(candidate_img_queue):
                        repl_img = _pop_next_article(
                            prefer_tamil_summary=True,
                            require_existing_tamil_summary=bool(ai_block_state["blocked"]),
                        )
                        if repl_img is None:
                            break
                        excluded_article_ids.add(repl_img.id)
                        candidate_img_queue.append(repl_img)
                    cand_img = candidate_img_queue[_attempt]
                    _discover_wikimedia_if_needed(workspace, cand_img)
                    _set_last_tamil_summary_error()
                    cand_sum = _ensure_tamil_summary(cand_img)
                    clean_img_ok, clean_img_errs = _is_clean_tamil_summary(cand_sum)
                    if not clean_img_ok:
                        sum_err = _get_last_tamil_summary_error()
                        last_img_err = (
                            str(sum_err.get("reason") or "").strip()
                            or "; ".join(clean_img_errs[:3])
                            or "Missing valid Tamil summary."
                        )
                        if sum_err.get("is_global"):
                            ai_block_state["blocked"] = True
                            ai_block_state["retryable"] = bool(sum_err.get("is_retryable"))
                            ai_block_state["reason"] = last_img_err
                            ai_block_state["error_kind"] = str(sum_err.get("error_kind") or "")
                            ai_block_state["retry_after_seconds"] = sum_err.get("retry_after_seconds")
                            # Immediately pivot to eligible alternates that already have a clean Tamil summary.
                            if not slot_is_upcoming:
                                break
                            deferred_for_ai = bool(sum_err.get("is_retryable"))
                        continue
                    chosen_img_article = cand_img
                    img_ready = True
                    deferred_for_ai = False
                    break

                if not img_ready:
                    if deferred_for_ai and slot_is_upcoming:
                        defer_reason, retry_at = _format_ai_deferral(
                            str(ai_block_state.get("error_kind") or ""),
                            last_img_err,
                            check_now=check_now,
                            next_reset_utc=next_reset_utc,
                            retry_after_seconds=ai_block_state.get("retry_after_seconds"),
                        )
                        locked_slot.skip_or_error_reason = defer_reason
                        locked_slot.status = DailyReelSlot.Status.PENDING
                        locked_slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                        deferred_count += 1
                        _record_retry_at(retry_at)
                        updated_slots.append(
                            {
                                "slot_id": str(locked_slot.id),
                                "post_type": locked_slot.post_type,
                                "slot_time_ist": locked_slot.slot_time_ist,
                                "status": locked_slot.status,
                                "deferred": True,
                                "retry_after_utc": to_utc_iso(retry_at),
                                "reason": locked_slot.skip_or_error_reason,
                            }
                        )
                        continue
                    locked_slot.status = DailyReelSlot.Status.SKIPPED
                    if deferred_for_ai and not slot_is_upcoming:
                        locked_slot.skip_or_error_reason = (
                            f"Skipped expired Image slot ({locked_slot.slot_time_ist} IST): "
                            f"preparation window expired during AI deferral ({last_img_err})"
                        )[:300]
                    else:
                        locked_slot.skip_or_error_reason = (
                            f"Tamil image text validation failed after {len(candidate_img_queue)} candidate(s): {last_img_err}"
                        )[:300]
                    locked_slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                    skipped_count += 1
                    updated_slots.append(
                        {
                            "slot_id": str(locked_slot.id),
                            "post_type": locked_slot.post_type,
                            "slot_time_ist": locked_slot.slot_time_ist,
                            "status": locked_slot.status,
                            "reason": locked_slot.skip_or_error_reason,
                        }
                    )
                    continue

                locked_slot.article = chosen_img_article
                locked_slot.status = DailyReelSlot.Status.RENDERING
                locked_slot.skip_or_error_reason = ""
                locked_slot.save(update_fields=["article", "status", "skip_or_error_reason", "updated_at"])

                AutomationJob.objects.get_or_create(
                    idempotency_key=f"img_render:{locked_slot.id}",
                    defaults={
                        "workspace": workspace,
                        "job_type": AutomationJob.JobType.RENDER_IMAGE,
                        "payload": {
                            "article_ids": [str(chosen_img_article.id)],
                            "limit": 1,
                            "format": "1080x1350",
                            "language": "ta",
                            "dry_run": effective_dry_run,
                            "schedule": not effective_dry_run,
                            "daily_reel_slot_id": str(locked_slot.id),
                            "slot_date_ist": target_date.isoformat(),
                            "target_publish_date_ist": target_date.isoformat(),
                            "slot_scheduled_for": to_utc_iso(locked_slot.scheduled_for),
                            "cycle_index": locked_slot.cycle_index,
                            "date_label": target_date.strftime("%d %b %Y"),
                        },
                        "status": AutomationJob.Status.QUEUED,
                        "priority": 2,
                        "run_after": check_now,
                    },
                )
                image_quota -= 1
                target_image_quota = max(0, target_image_quota - 1)
                calendar_image_quota = max(0, calendar_image_quota - 1)
                prepared_images += 1
                updated_slots.append(
                    {
                        "slot_id": str(locked_slot.id),
                        "post_type": locked_slot.post_type,
                        "slot_time_ist": locked_slot.slot_time_ist,
                        "status": locked_slot.status,
                        "article_id": str(chosen_img_article.id),
                    }
                )

    return {
        "workspace_id": str(workspace.id),
        "slot_date_ist": target_date.isoformat(),
        "cycle_index": target_cycle,
        "dry_run": effective_dry_run,
        "total_slots": len(slots),
        "prepared_count": prepared_reels + prepared_images,
        "reels_prepared": prepared_reels,
        "images_prepared": prepared_images,
        "skipped_count": skipped_count,
        "deferred_count": deferred_count,
        "deferred": deferred_count > 0,
        "retry_after_utc": to_utc_iso(earliest_retry_at or next_reset_utc) if deferred_count > 0 else None,
        "max_videos_daily": max_videos_daily,
        "max_images_daily": max_images_daily,
        "videos_created_today": videos_used_target + prepared_reels,
        "images_created_today": images_used_target + prepared_images,
        "videos_used_for_target_date": videos_used_target + prepared_reels,
        "images_used_for_target_date": images_used_target + prepared_images,
        "calendar_videos_created_today": calendar_videos_today + prepared_reels,
        "calendar_images_created_today": calendar_images_today + prepared_images,
        "overnight_video_reserve": overnight_reserve["videos"],
        "overnight_image_reserve": overnight_reserve["images"],
        "slots": updated_slots,
    }


def prepare_daily_batch_reels(
    workspace: Workspace,
    *,
    batch: str | None = None,
    slot_date_ist: date | None = None,
    dry_run: bool | None = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Backwards-compatible entry point:
    - In `rolling_24_7` mode, delegates to `prepare_cycle_content` (1 Reel + 2 Images per 2-hour cycle).
    - In `fixed_batches` mode, preserves the legacy morning/evening 5-Reel batch preparation.
    """
    mode = getattr(workspace, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7)
    is_rolling_ws = (
        bool(getattr(workspace, "auto_24_7_enabled", False))
        and mode != Workspace.ScheduleMode.FIXED_BATCHES
    )
    if is_rolling_ws or (
        mode == Workspace.ScheduleMode.ROLLING_24_7
        and batch not in {DailyReelSlot.Batch.MORNING, DailyReelSlot.Batch.EVENING}
    ):
        return prepare_cycle_content(workspace, slot_date_ist=slot_date_ist, dry_run=dry_run, now=now)

    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    target_date = slot_date_ist or get_ist_date(check_now)
    target_batch = batch if batch in {DailyReelSlot.Batch.MORNING, DailyReelSlot.Batch.EVENING} else resolve_reel_batch(check_now)
    effective_dry_run = is_dry_run_enforced(dry_run)

    slots = ensure_daily_reel_slots(workspace, slot_date_ist=target_date, now=check_now)
    batch_slots = [s for s in slots if s.batch == target_batch and s.post_type == ContentDraft.PostType.REEL]
    pending_slots = [s for s in batch_slots if s.status == DailyReelSlot.Status.PENDING and s.article_id is None]

    if not pending_slots:
        return {
            "workspace_id": str(workspace.id),
            "slot_date_ist": target_date.isoformat(),
            "batch": target_batch,
            "dry_run": effective_dry_run,
            "total_slots": len(slots),
            "batch_slots": len(batch_slots),
            "prepared_count": 0,
            "skipped_count": 0,
            "max_videos_daily": int(getattr(settings, "MAX_VIDEOS_DAILY", 12) or 12),
            "videos_created_today": count_video_projects_today_ist(workspace, now=check_now),
            "reason": "No unassigned pending slots in this batch.",
            "slots": [],
        }

    max_videos_daily = max(1, int(getattr(settings, "MAX_VIDEOS_DAILY", 12) or 12))
    used_today = count_video_projects_today_ist(workspace, now=check_now)
    remaining_video_quota = max(0, max_videos_daily - used_today)
    batch_limit = min(len(pending_slots), int(getattr(workspace, "daily_batch_size", 5) or 5), 5)

    articles = select_batch_articles(
        workspace,
        target_batch,
        limit=batch_limit,
        slot_date_ist=target_date,
        now=check_now,
    )

    prepared_count = 0
    skipped_count = 0
    updated_slots: list[dict[str, Any]] = []
    pending_batch_articles: list[NewsArticle] = [a for a in articles if a]
    batch_excluded_ids: set[Any] = set()

    def _pop_next_batch_article() -> NewsArticle | None:
        if pending_batch_articles:
            return pending_batch_articles.pop(0)
        repl = select_batch_articles(
            workspace,
            target_batch,
            limit=1,
            slot_date_ist=target_date,
            now=check_now,
            exclude_article_ids=batch_excluded_ids,
        )
        return repl[0] if repl else None

    for slot in pending_slots:
        if remaining_video_quota <= 0:
            slot.status = DailyReelSlot.Status.SKIPPED
            slot.skip_or_error_reason = f"Daily video render limit reached (MAX_VIDEOS_DAILY={max_videos_daily})."
            slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
            skipped_count += 1
            updated_slots.append({"slot_id": str(slot.id), "slot_time_ist": slot.slot_time_ist, "status": slot.status, "reason": slot.skip_or_error_reason})
            continue
        article = _pop_next_batch_article()
        if article is None:
            slot.status = DailyReelSlot.Status.SKIPPED
            slot.skip_or_error_reason = "No eligible unique verified article available for this slot."
            slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
            skipped_count += 1
            updated_slots.append({"slot_id": str(slot.id), "slot_time_ist": slot.slot_time_ist, "status": slot.status, "reason": slot.skip_or_error_reason})
            continue

        batch_excluded_ids.add(article.id)
        with transaction.atomic():
            locked_slot = DailyReelSlot.objects.select_for_update().get(id=slot.id)
            if locked_slot.article_id is not None:
                continue
            slot_is_upcoming = target_date > get_ist_date(check_now) or locked_slot.scheduled_for >= check_now - timedelta(minutes=15)
            chosen_art = article
            project = None
            last_err = ""
            cands = [article]
            reel_ai_deferred: TamilReelAIDeferredError | None = None
            for _attempt in range((3 if slot_is_upcoming else 0) + 1):
                if _attempt >= len(cands):
                    repl_art = _pop_next_batch_article()
                    if repl_art is None:
                        break
                    batch_excluded_ids.add(repl_art.id)
                    cands.append(repl_art)
                cand = cands[_attempt]
                try:
                    with transaction.atomic():
                        project = _create_single_article_tamil_reel_project(workspace, cand, locked_slot)
                    chosen_art = cand
                    break
                except TamilReelAIDeferredError as exc:
                    reel_ai_deferred = exc
                    last_err = str(exc)
                    break
                except TamilReelContentError as exc:
                    last_err = str(exc)
                    continue
            if project is None:
                if reel_ai_deferred is not None and slot_is_upcoming:
                    defer_reason, retry_at = _format_ai_deferral(
                        reel_ai_deferred.error_kind,
                        str(reel_ai_deferred),
                        check_now=check_now,
                        next_reset_utc=get_next_ist_reset_utc(check_now),
                        retry_after_seconds=reel_ai_deferred.retry_after_seconds,
                    )
                    locked_slot.status = DailyReelSlot.Status.PENDING
                    locked_slot.skip_or_error_reason = defer_reason
                    locked_slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                    updated_slots.append(
                        {
                            "slot_id": str(locked_slot.id),
                            "slot_time_ist": locked_slot.slot_time_ist,
                            "status": locked_slot.status,
                            "deferred": True,
                            "retry_after_utc": to_utc_iso(retry_at),
                            "reason": locked_slot.skip_or_error_reason,
                        }
                    )
                    continue
                locked_slot.status = DailyReelSlot.Status.SKIPPED
                if reel_ai_deferred is not None and not slot_is_upcoming:
                    locked_slot.skip_or_error_reason = (
                        f"Skipped expired Reel slot ({locked_slot.slot_time_ist} IST): "
                        f"preparation window expired during AI deferral ({last_err})"
                    )[:300]
                else:
                    locked_slot.skip_or_error_reason = f"Tamil Reel validation failed: {last_err}"[:300]
                locked_slot.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                skipped_count += 1
                updated_slots.append({"slot_id": str(locked_slot.id), "slot_time_ist": locked_slot.slot_time_ist, "status": locked_slot.status, "reason": locked_slot.skip_or_error_reason})
                continue
            locked_slot.article = chosen_art
            locked_slot.video_project = project
            locked_slot.status = DailyReelSlot.Status.RENDERING
            locked_slot.skip_or_error_reason = ""
            locked_slot.save(update_fields=["article", "video_project", "status", "skip_or_error_reason", "updated_at"])

            from apps.videos.voice_defaults import resolve_workspace_default_voice_id

            resolved_voice_id = (
                project.voice_config.voice_id
                if project.voice_config_id and project.voice_config
                else resolve_workspace_default_voice_id(workspace, "ta")
            )
            AutomationJob.objects.get_or_create(
                idempotency_key=f"reel_render:{locked_slot.id}",
                defaults={
                    "workspace": workspace,
                    "job_type": AutomationJob.JobType.RENDER_VIDEO,
                    "payload": {
                        "video_project_id": str(project.id),
                        "article_ids": [str(chosen_art.id)],
                        "template_id": project.template_id,
                        "language": "ta",
                        "voice_id": resolved_voice_id,
                        "dry_run": effective_dry_run,
                        "schedule": not effective_dry_run,
                        "daily_reel_slot_id": str(locked_slot.id),
                        "slot_scheduled_for": to_utc_iso(locked_slot.scheduled_for),
                    },
                    "status": AutomationJob.Status.QUEUED,
                    "priority": 2,
                    "run_after": check_now,
                },
            )
            remaining_video_quota -= 1
            prepared_count += 1
            updated_slots.append(
                {
                    "slot_id": str(locked_slot.id),
                    "slot_time_ist": locked_slot.slot_time_ist,
                    "status": locked_slot.status,
                    "article_id": str(chosen_art.id),
                    "video_project_id": str(project.id),
                }
            )

    return {
        "workspace_id": str(workspace.id),
        "slot_date_ist": target_date.isoformat(),
        "batch": target_batch,
        "dry_run": effective_dry_run,
        "total_slots": len(slots),
        "batch_slots": len(batch_slots),
        "prepared_count": prepared_count,
        "skipped_count": skipped_count,
        "max_videos_daily": max_videos_daily,
        "videos_created_today": used_today + prepared_count,
        "slots": updated_slots,
    }


def recover_slot_with_alternate_article(
    slot_id: Any,
    *,
    failed_article_ids: list[str] | None = None,
    reason: str = "",
    replacement_attempt: int = 0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    When an unpublished Tamil Reel fails worker-side Tamil validation/regeneration after
    bounded retries while the slot's preparation window is still open, skip the contaminated
    story and queue an alternate eligible verified article without disturbing quotas or
    ever republishing expired/published slots.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)

    max_attempts = 2
    if int(replacement_attempt or 0) >= max_attempts:
        return {"recovered": False, "window_open": False, "reason": "Bounded article replacement limit reached."}

    excluded_ids: set[Any] = set()
    for raw_aid in failed_article_ids or []:
        s_aid = str(raw_aid or "").strip()
        if s_aid:
            excluded_ids.add(s_aid)

    with transaction.atomic():
        slot = DailyReelSlot.objects.select_for_update().select_related("workspace", "video_project").filter(id=slot_id).first()
        if not slot:
            return {"recovered": False, "window_open": False, "reason": "Slot not found."}
        if slot.post_type != ContentDraft.PostType.REEL:
            return {"recovered": False, "window_open": False, "reason": "Slot is not a REEL slot."}
        if slot.status in {
            DailyReelSlot.Status.PUBLISHED,
            DailyReelSlot.Status.SKIPPED,
            DailyReelSlot.Status.READY,
            DailyReelSlot.Status.CONTAINER_READY,
            DailyReelSlot.Status.PUBLISHING,
        } or slot.scheduled_post_id is not None:
            return {"recovered": False, "window_open": False, "reason": f"Slot status '{slot.status}' is locked."}

        today_ist = get_ist_date(check_now)
        window_open = slot.slot_date_ist > today_ist or slot.scheduled_for >= check_now - timedelta(minutes=15)
        if not window_open:
            return {"recovered": False, "window_open": False, "reason": "Slot preparation window has expired."}

        max_videos_daily = max(1, int(getattr(settings, "MAX_VIDEOS_DAILY", 12) or 12))
        if count_video_projects_today_ist(slot.workspace, now=check_now) >= max_videos_daily:
            return {"recovered": False, "window_open": True, "reason": "Daily video render quota reached."}

        if slot.article_id:
            excluded_ids.add(slot.article_id)

        selected_project: VideoProject | None = None
        selected_article: NewsArticle | None = None
        last_err = reason
        for _try in range(3):
            candidates = select_batch_articles(
                slot.workspace,
                slot.batch or DailyReelSlot.Batch.ROLLING,
                limit=1,
                slot_date_ist=slot.slot_date_ist,
                now=check_now,
                require_cleared_rights=True,
                exclude_article_ids=excluded_ids,
            )
            if not candidates:
                break
            cand = candidates[0]
            excluded_ids.add(cand.id)
            try:
                with transaction.atomic():
                    selected_project = _create_single_article_tamil_reel_project(slot.workspace, cand, slot)
                selected_article = cand
                break
            except TamilReelContentError as exc:
                last_err = str(exc)
                continue

        if selected_project is None or selected_article is None:
            return {
                "recovered": False,
                "window_open": True,
                "reason": last_err or "No eligible alternate article available in preparation window.",
            }

        prev_job = (
            AutomationJob.objects.filter(
                workspace=slot.workspace,
                job_type=AutomationJob.JobType.RENDER_VIDEO,
                payload__daily_reel_slot_id=str(slot.id),
            )
            .order_by("-created_at")
            .first()
        )
        prev_payload = dict(prev_job.payload or {}) if prev_job else {}
        dry_run = is_dry_run_enforced(prev_payload.get("dry_run") if isinstance(prev_payload.get("dry_run"), bool) else None)
        from apps.videos.voice_defaults import resolve_workspace_default_voice_id

        voice_id = (
            selected_project.voice_config.voice_id
            if selected_project.voice_config_id and selected_project.voice_config
            else resolve_workspace_default_voice_id(slot.workspace, "ta")
        )
        next_attempt = int(replacement_attempt or 0) + 1
        slot.article = selected_article
        slot.video_project = selected_project
        slot.status = DailyReelSlot.Status.RENDERING
        slot.skip_or_error_reason = ""
        slot.save(update_fields=["article", "video_project", "status", "skip_or_error_reason", "updated_at"])

        new_job, _ = AutomationJob.objects.get_or_create(
            idempotency_key=f"reel_render:{slot.id}:retry:{next_attempt}",
            defaults={
                "workspace": slot.workspace,
                "job_type": AutomationJob.JobType.RENDER_VIDEO,
                "payload": {
                    "video_project_id": str(selected_project.id),
                    "article_ids": [str(selected_article.id)],
                    "template_id": selected_project.template_id,
                    "language": "ta",
                    "voice_id": voice_id,
                    "dry_run": dry_run,
                    "schedule": not dry_run,
                    "daily_reel_slot_id": str(slot.id),
                    "slot_date_ist": slot.slot_date_ist.isoformat(),
                    "target_publish_date_ist": slot.slot_date_ist.isoformat(),
                    "slot_scheduled_for": to_utc_iso(slot.scheduled_for),
                    "excluded_article_ids": [str(eid) for eid in excluded_ids],
                    "replacement_attempt": next_attempt,
                },
                "status": AutomationJob.Status.QUEUED,
                "priority": 2,
                "run_after": check_now,
            },
        )
        return {
            "recovered": True,
            "window_open": True,
            "slot_id": str(slot.id),
            "article_id": str(selected_article.id),
            "video_project_id": str(selected_project.id),
            "job_id": str(new_job.id),
            "replacement_attempt": next_attempt,
        }


def evaluate_slot_auto_approval(
    workspace: Workspace,
    article: NewsArticle | None,
    *,
    rendered_unauthorized_photo: bool = False,
) -> tuple[bool, str]:
    """
    Strictly evaluate whether a rendered Reel/Image draft may be auto-approved & scheduled for its slot.
    Never fabricates permission, never bypasses sensitive/unverified checks or image-rights checks.
    """
    if rendered_unauthorized_photo:
        return False, "Rendered media contains an unresolved or rejected photo."
    if workspace.automation_paused:
        return False, "Workspace automation is paused."
    if not getattr(workspace, "auto_approve_verified_content", False):
        return False, "Workspace auto-approval opt-in is disabled; awaiting editorial review."
    if workspace.automation_mode != Workspace.AutomationMode.AUTOMATIC:
        return False, "Workspace is not in Fully Automatic mode; awaiting editorial review."
    if article is None:
        return False, "No linked source article found."
    ok_article, article_reason = is_article_eligible_for_auto_reel(article)
    if not ok_article:
        return False, article_reason
    ok_rights, rights_reason = check_article_rights_for_publishing(article)
    if not ok_rights:
        return False, rights_reason
    return True, ""


def sync_slot_after_render(
    video_project: VideoProject | None,
    draft: ContentDraft | None,
    *,
    slot_id: str | None = None,
    rendered_unauthorized_photo: bool = False,
    blocked_reason: str = "",
    dry_run: bool = True,
    now: datetime | None = None,
) -> DailyReelSlot | None:
    """
    Link rendered VideoProject/Image ContentDraft to its DailyReelSlot and schedule strictly at
    slot.scheduled_for when auto-approval policy and all safety checks pass.
    """
    if not draft:
        return None
    slot = None
    if slot_id:
        slot = (
            DailyReelSlot.objects.select_related("workspace", "article", "scheduled_post")
            .filter(id=slot_id, workspace_id=draft.workspace_id)
            .first()
        )
    if not slot and video_project:
        slot = (
            DailyReelSlot.objects.select_related("workspace", "article", "scheduled_post")
            .filter(video_project=video_project)
            .first()
        )
    if not slot:
        return None

    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    ws = slot.workspace
    slot.draft = draft

    can_auto_approve, block_reason = evaluate_slot_auto_approval(
        ws,
        slot.article,
        rendered_unauthorized_photo=rendered_unauthorized_photo,
    )
    effective_block_reason = str(blocked_reason or "").strip() or block_reason
    if dry_run:
        slot.status = DailyReelSlot.Status.AWAITING_REVIEW
        slot.skip_or_error_reason = effective_block_reason or "Dry-run mode active; draft prepared for review."
        slot.save(update_fields=["draft", "status", "skip_or_error_reason", "updated_at"])
        return slot

    if not can_auto_approve or str(blocked_reason or "").strip():
        draft.status = ContentDraft.Status.AWAITING_REVIEW
        draft.save(update_fields=["status", "updated_at"])
        slot.status = DailyReelSlot.Status.AWAITING_REVIEW
        slot.skip_or_error_reason = effective_block_reason[:500]
        slot.save(update_fields=["draft", "status", "skip_or_error_reason", "updated_at"])
        return slot

    ig_account = InstagramAccount.objects.filter(
        workspace=ws,
        status=InstagramAccount.Status.CONNECTED,
        can_publish=True,
    ).first()
    if not ig_account:
        draft.status = ContentDraft.Status.AWAITING_REVIEW
        draft.save(update_fields=["status", "updated_at"])
        slot.status = DailyReelSlot.Status.AWAITING_REVIEW
        slot.skip_or_error_reason = "No connected publishable Instagram account."
        slot.save(update_fields=["draft", "status", "skip_or_error_reason", "updated_at"])
        return slot

    # Keep exact slot.scheduled_for so delay metrics honestly measure lateness.
    target_time = slot.scheduled_for
    sched_key = hashlib.sha256(f"slot_sched:{slot.id}:{draft.id}".encode("utf-8")).hexdigest()[:64]
    with transaction.atomic():
        draft.status = ContentDraft.Status.SCHEDULED
        draft.save(update_fields=["status", "updated_at"])
        scheduled, _ = ScheduledPost.objects.get_or_create(
            idempotency_key=sched_key,
            defaults={
                "workspace": ws,
                "draft": draft,
                "instagram_account": ig_account,
                "scheduled_for": target_time,
                "status": ContentDraft.Status.SCHEDULED,
            },
        )
        slot.scheduled_post = scheduled
        slot.status = (
            DailyReelSlot.Status.CONTAINER_READY
            if scheduled.ig_container_id and scheduled.container_status == "FINISHED"
            else DailyReelSlot.Status.READY
        )
        slot.skip_or_error_reason = ""
        slot.save(update_fields=["draft", "scheduled_post", "status", "skip_or_error_reason", "updated_at"])
        ensure_publish_job_for_scheduled_post(
            scheduled,
            now=check_now,
            sync_existing=True,
            explicit_dry_run=False,
        )
    return slot


def execute_due_scheduled_publishes(
    *,
    worker_id: str = "cloudflare-direct",
    max_publish: int | None = None,
    prepare_containers: bool = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Direct authenticated publishing execution path called every minute by Cloudflare Worker.
    Shares the exact same DB row locking, idempotency, reconciliation, preflight checks,
    Instagram quota check, and hard daily IST caps (12 Reels, 24 Images, 36 total).

    Safeguards:
    - NEVER publishes before `scheduled_for` (UTC).
    - NEVER publishes multiple missed batches at once (keeps newest eligible missed cycle,
      skips older stale cycles cleanly so the account is never flooded).
    - Preserves manually scheduled posts untouched (never skipped as stale missed cycles).
    - NEVER blindly retries uncertain Instagram publish attempts.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    else:
        check_now = check_now.astimezone(dt_timezone.utc)

    env_dry_run = bool(getattr(settings, "DRY_RUN", True))
    sched_live_ok = bool(is_scheduled_live_env_allowed())
    run_limit = max(1, min(int(max_publish or getattr(settings, "MAX_PUBLISH_PER_RUN", 3) or 3), 5))
    lead_minutes = int(getattr(settings, "CONTAINER_PREPARE_LEAD_MINUTES", 20) or 20)
    max_missed_cycles = max(1, min(2, int(getattr(settings, "MAX_MISSED_CYCLES_PER_TICK", 1) or 1)))

    report: dict[str, Any] = {
        "checked_at_utc": to_utc_iso(check_now),
        "checked_at_ist": format_ist(check_now),
        "env_dry_run": env_dry_run,
        "scheduled_live_ready": sched_live_ok,
        "max_auto_reels_daily": get_max_auto_reels_daily(),
        "max_auto_images_daily": get_max_auto_images_daily(),
        "max_auto_posts_daily": get_max_auto_posts_daily(),
        "containers_prepared": 0,
        "jobs_promoted": 0,
        "published_count": 0,
        "skipped_count": 0,
        "skipped_stale_cycles": 0,
        "failed_count": 0,
        "uncertain_count": 0,
        "results": [],
    }

    if not sched_live_ok:
        report["reason"] = "Scheduled live publishing environment gates are disabled (DRY_RUN / ALLOW_LIVE_PUBLISHING / ENABLE_SCHEDULED_LIVE_PUBLISHING)."
        return report

    # 1. Pre-create Instagram media containers shortly before scheduled slot time (Reels only, never calls media_publish).
    if prepare_containers:
        prep_cutoff = check_now + timedelta(minutes=lead_minutes)
        upcoming_qs = (
            ScheduledPost.objects.select_related("workspace", "draft", "instagram_account")
            .prefetch_related("draft__media_assets", "draft__articles")
            .filter(
                status=ContentDraft.Status.SCHEDULED,
                scheduled_for__gt=check_now,
                scheduled_for__lte=prep_cutoff,
                reconciliation_required=False,
                ig_container_id="",
                workspace__automation_paused=False,
                workspace__auto_prepare_ig_containers=True,
                draft__post_type=ContentDraft.PostType.REEL,
            )
            .order_by("scheduled_for")[:5]
        )
        for sched in upcoming_qs:
            try:
                prep_res = prepare_ig_container_for_scheduled_post(sched, now=check_now)
                if prep_res.get("prepared"):
                    report["containers_prepared"] += 1
                    report["results"].append(
                        {
                            "scheduled_post_id": str(sched.id),
                            "action": "container_prepared",
                            "ig_container_id": prep_res.get("ig_container_id", ""),
                            "container_status": prep_res.get("container_status", ""),
                        }
                    )
                else:
                    report["results"].append(
                        {
                            "scheduled_post_id": str(sched.id),
                            "action": "container_prep_skipped",
                            "reason": sanitize_meta_error(
                                prep_res.get("reason") or "Container pre-creation skipped."
                            ),
                        }
                    )
            except Exception as exc:
                report["results"].append(
                    {
                        "scheduled_post_id": str(sched.id),
                        "action": "container_prep_skipped",
                        "reason": sanitize_meta_error(exc),
                    }
                )

    # 2. Fetch due scheduled posts and prevent bursting multiple missed automated cycles at once.
    all_due = list(
        ScheduledPost.objects.select_related("workspace", "draft", "instagram_account")
        .prefetch_related("draft__media_assets", "draft__articles")
        .filter(
            status=ContentDraft.Status.SCHEDULED,
            scheduled_for__lte=check_now,
            reconciliation_required=False,
        )
        .order_by("scheduled_for")[:30]
    )

    from apps.publishing.scheduler import skip_stale_missed_cycles

    eligible_to_publish, skipped_stale = skip_stale_missed_cycles(
        all_due,
        now=check_now,
        max_missed_cycles_default=max_missed_cycles,
    )
    for sched, stale_reason in skipped_stale:
        report["skipped_count"] += 1
        report["skipped_stale_cycles"] += 1
        report["results"].append(
            {
                "scheduled_post_id": str(sched.id),
                "action": "skipped_stale_cycle",
                "reason": stale_reason,
                "retryable": False,
            }
        )

    for sched in eligible_to_publish[:run_limit]:
        pub_job = AutomationJob.objects.filter(idempotency_key=f"pub:{sched.id}").first()
        if pub_job and pub_job.status == AutomationJob.Status.QUEUED:
            job_payload = dict(pub_job.payload or {})
            if job_payload.get("explicit_dry_run") is True:
                report["skipped_count"] += 1
                report["results"].append(
                    {
                        "scheduled_post_id": str(sched.id),
                        "job_id": str(pub_job.id),
                        "action": "skipped_explicit_dry_run",
                        "error_class": "dry_run",
                        "reason": "Explicitly requested dry-run job; automatic live execution skipped.",
                        "retryable": False,
                    }
                )
                continue
            if job_payload.get("dry_run", True) is not False or job_payload.get("live_publish_authorized") is not True:
                promoted_job, _, promo_blockers = ensure_publish_job_for_scheduled_post(
                    sched,
                    now=check_now,
                    sync_existing=True,
                )
                pub_job = promoted_job or pub_job
                promoted_payload = dict(pub_job.payload or {}) if pub_job else {}
                if (
                    promoted_payload.get("dry_run") is False
                    and promoted_payload.get("live_publish_authorized") is True
                ):
                    report["jobs_promoted"] += 1
                else:
                    reason = "; ".join(promo_blockers) or "Job is not eligible for live promotion."
                    report["skipped_count"] += 1
                    report["results"].append(
                        {
                            "scheduled_post_id": str(sched.id),
                            "job_id": str(pub_job.id) if pub_job else None,
                            "action": "skipped_not_live_eligible",
                            "error_class": "auth_gate",
                            "reason": reason,
                            "retryable": False,
                        }
                    )
                    continue

        reused_container_id = sched.ig_container_id or ""
        try:
            published = execute_scheduled_publish(
                sched,
                worker_id=worker_id,
                dry_run=False,
                live_publish_authorized=True,
                require_explicit_approval=False,
                check_schedule_time=True,
                enforce_daily_reel_cap=True,
                now=check_now,
            )
            sched.refresh_from_db(fields=["actual_published_at", "publish_delay_seconds", "ig_container_id"])
            res_payload = {
                "scheduled_post_id": str(sched.id),
                "action": "published",
                "ig_media_id": published.ig_media_id,
                "ig_container_id": published.ig_container_id or sched.ig_container_id or "",
                "reused_container": bool(reused_container_id and reused_container_id == (published.ig_container_id or sched.ig_container_id)),
                "permalink": published.permalink,
                "scheduled_for": to_utc_iso(sched.scheduled_for),
                "actual_published_at": to_utc_iso(sched.actual_published_at or published.published_at),
                "publish_delay_seconds": sched.publish_delay_seconds,
                "reconciled": published.reconciled_at is not None,
                "retryable": False,
            }
            if pub_job and pub_job.status in {AutomationJob.Status.QUEUED, AutomationJob.Status.LEASED}:
                pub_job.status = AutomationJob.Status.COMPLETED
                pub_job.worker_id = worker_id
                pub_job.attempts = max(int(pub_job.attempts or 0), 1)
                pub_job.last_error = ""
                pub_job.result = res_payload
                pub_job.save(update_fields=["status", "worker_id", "attempts", "last_error", "result", "updated_at"])
                res_payload["job_id"] = str(pub_job.id)
            report["published_count"] += 1
            report["results"].append(res_payload)
        except InstagramAPIError as exc:
            err_cls = exc.error_class or "publish_error"
            clean_err = sanitize_meta_error(exc)
            if err_cls in {"uncertain_timeout", "reconciliation_required"}:
                report["uncertain_count"] += 1
                action = "deferred_uncertain"
                retryable = False
            elif err_cls in {
                "not_due",
                "paused",
                "daily_cap_reached",
                "ig_quota_exhausted",
                "locked",
                "already_published",
                "dry_run",
                "auth_gate",
                "rolling_legacy_blocked",
            }:
                report["skipped_count"] += 1
                action = f"skipped_{err_cls}"
                retryable = err_cls == "ig_quota_exhausted"
            else:
                report["failed_count"] += 1
                action = "failed"
                retryable = bool(exc.recoverable)
            report["results"].append(
                {
                    "scheduled_post_id": str(sched.id),
                    "action": action,
                    "error_class": err_cls,
                    "reason": clean_err,
                    "retryable": retryable,
                }
            )
        except Exception as exc:
            report["failed_count"] += 1
            report["results"].append(
                {
                    "scheduled_post_id": str(sched.id),
                    "action": "failed",
                    "error_class": "unexpected_error",
                    "reason": sanitize_meta_error(exc),
                    "retryable": False,
                }
            )

    return report


def _fetch_ig_quota_safe(workspace: Workspace, published_total_today: int) -> dict[str, Any]:
    account = InstagramAccount.objects.filter(
        workspace=workspace,
        status=InstagramAccount.Status.CONNECTED,
        can_publish=True,
    ).first()
    if account:
        try:
            return InstagramGraphClient(account).get_content_publishing_limit()
        except Exception as exc:
            logger.debug("IG quota lookup fallback for workspace %s: %s", workspace.id, sanitize_meta_error(exc))
    fallback_total = 50
    return {
        "quota_usage": published_total_today,
        "quota_total": fallback_total,
        "quota_remaining": max(0, fallback_total - published_total_today),
        "quota_duration_seconds": 86400,
        "source": "local_estimate",
    }


def get_daily_reel_dashboard(
    workspace: Workspace,
    *,
    slot_date_ist: date | None = None,
    now: datetime | None = None,
    include_live_ig_quota: bool = True,
) -> dict[str, Any]:
    """Return full 24/7 Automation Dashboard metrics for a workspace's IST calendar day."""
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    target_date = slot_date_ist or get_ist_date(check_now)
    start_utc, end_utc = ist_day_bounds_utc(target_date)

    slots = list(
        DailyReelSlot.objects.select_related("article", "video_project", "draft", "scheduled_post")
        .filter(workspace=workspace, slot_date_ist=target_date)
        .order_by("scheduled_for", "slot_index")
    )

    news_collected = NewsArticle.objects.filter(
        workspace=workspace,
        created_at__gte=start_utc,
        created_at__lt=end_utc,
        is_duplicate=False,
    ).count()

    reels_published_total = count_published_reels_today_ist(workspace, now=check_now)
    images_published_total = count_published_images_today_ist(workspace, now=check_now)
    posts_published_total = count_published_posts_today_ist(workspace, now=check_now)
    max_reels_cap = get_max_auto_reels_daily()
    max_images_cap = get_max_auto_images_daily()
    max_posts_cap = get_max_auto_posts_daily()
    max_videos_daily = int(getattr(settings, "MAX_VIDEOS_DAILY", 12) or 12)
    max_images_daily = int(getattr(settings, "MAX_IMAGES_DAILY", 24) or 24)
    max_articles_daily = int(getattr(settings, "MAX_ARTICLES_DAILY", 120) or 120)
    videos_created_today = count_video_renders_for_slot_date_ist(workspace, target_date)
    images_created_today = count_image_renders_for_slot_date_ist(workspace, target_date)
    calendar_videos_created_today = count_video_projects_today_ist(workspace, now=check_now)
    calendar_images_created_today = (
        count_image_assets_today_ist(workspace, now=check_now)
        + count_queued_image_renders_today_ist(workspace, now=check_now)
    )
    overnight_reserve = get_overnight_render_reserve(
        workspace,
        now=check_now,
        target_date_ist=target_date,
    )

    if include_live_ig_quota:
        ig_quota = _fetch_ig_quota_safe(workspace, posts_published_total)
    else:
        ig_quota = {
            "quota_usage": posts_published_total,
            "quota_total": 50,
            "quota_remaining": max(0, 50 - posts_published_total),
            "quota_duration_seconds": 86400,
            "source": "local_estimate",
        }

    pub_jobs_by_key: dict[str, AutomationJob] = {}
    sched_ids = [s.scheduled_post_id for s in slots if s.scheduled_post_id]
    if sched_ids:
        idem_keys = [f"pub:{sid}" for sid in sched_ids]
        for pj in AutomationJob.objects.filter(
            workspace=workspace,
            job_type=AutomationJob.JobType.PUBLISH_POST,
            idempotency_key__in=idem_keys,
        ):
            pub_jobs_by_key[pj.idempotency_key] = pj

    def _effective_slot_status(s: DailyReelSlot) -> tuple[str, bool, bool, str]:
        sched_cancelled = bool(
            s.scheduled_post_id
            and s.scheduled_post
            and s.scheduled_post.status == ContentDraft.Status.CANCELLED
        )
        is_deferred = (
            s.status == DailyReelSlot.Status.PENDING
            and (s.skip_or_error_reason or "").lower().startswith("deferred")
        )
        if sched_cancelled and s.status not in {
            DailyReelSlot.Status.PUBLISHED,
            DailyReelSlot.Status.FAILED,
            DailyReelSlot.Status.SKIPPED,
        }:
            return (
                DailyReelSlot.Status.SKIPPED,
                True,
                False,
                s.skip_or_error_reason or "Scheduled post was cancelled.",
            )
        reason = s.skip_or_error_reason or ""
        if (
            not reason
            and s.scheduled_post_id
            and s.status in {DailyReelSlot.Status.READY, DailyReelSlot.Status.CONTAINER_READY}
        ):
            pj = pub_jobs_by_key.get(f"pub:{s.scheduled_post_id}")
            pj_err = (pj.last_error or "") if pj else ""
            sp_err = (s.scheduled_post.last_error or "") if s.scheduled_post else ""
            if pj_err:
                reason = pj_err
            elif sp_err:
                reason = sp_err
        return s.status, sched_cancelled, is_deferred, reason

    enriched_slots = [(s, *_effective_slot_status(s)) for s in slots]

    def _slot_is_due_blocked(s: DailyReelSlot, eff: str, eff_reason: str) -> bool:
        if eff not in {DailyReelSlot.Status.READY, DailyReelSlot.Status.CONTAINER_READY}:
            return False
        if not s.scheduled_for or s.scheduled_for > check_now:
            return False
        pj = pub_jobs_by_key.get(f"pub:{s.scheduled_post_id}") if s.scheduled_post_id else None
        if pj and pj.status == AutomationJob.Status.QUEUED:
            pl = pj.payload or {}
            if pl.get("dry_run", True) is not False or pl.get("live_publish_authorized") is not True:
                return bool(eff_reason or pl.get("deferred_until_due") is False)
        return bool(eff_reason.startswith("Live promotion blocked:"))

    rendering_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff in {DailyReelSlot.Status.PREPARING, DailyReelSlot.Status.RENDERING})
    pending_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff == DailyReelSlot.Status.PENDING)
    deferred_count = sum(1 for _, _, _, is_def, _ in enriched_slots if is_def)
    ready_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff in {DailyReelSlot.Status.READY, DailyReelSlot.Status.CONTAINER_READY})
    container_ready_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff == DailyReelSlot.Status.CONTAINER_READY)
    awaiting_review_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff == DailyReelSlot.Status.AWAITING_REVIEW)
    published_slots_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff == DailyReelSlot.Status.PUBLISHED)
    failed_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff == DailyReelSlot.Status.FAILED)
    skipped_count = sum(1 for _, eff, _, _, _ in enriched_slots if eff == DailyReelSlot.Status.SKIPPED)
    cancelled_count = sum(1 for _, _, is_canc, _, _ in enriched_slots if is_canc)
    due_blocked_count = sum(1 for s, eff, _, _, rsn in enriched_slots if _slot_is_due_blocked(s, eff, rsn))
    blocked_count = awaiting_review_count + skipped_count + due_blocked_count
    remaining_slots = sum(
        1
        for _, eff, _, _, _ in enriched_slots
        if eff not in {DailyReelSlot.Status.PUBLISHED, DailyReelSlot.Status.FAILED, DailyReelSlot.Status.SKIPPED}
    )

    upcoming = [
        s
        for s, eff, _, _, _ in enriched_slots
        if eff
        in {
            DailyReelSlot.Status.READY,
            DailyReelSlot.Status.CONTAINER_READY,
            DailyReelSlot.Status.RENDERING,
            DailyReelSlot.Status.PREPARING,
            DailyReelSlot.Status.PENDING,
        }
        and s.scheduled_for >= check_now - timedelta(minutes=5)
    ]
    upcoming.sort(key=lambda s: s.scheduled_for)
    next_slot = upcoming[0] if upcoming else None

    delay_qs = ScheduledPost.objects.filter(
        workspace=workspace,
        actual_published_at__gte=start_utc,
        actual_published_at__lt=end_utc,
        publish_delay_seconds__isnull=False,
    ).order_by("-actual_published_at")
    avg_delay = delay_qs.aggregate(avg=Avg("publish_delay_seconds")).get("avg")
    latest_delay_obj = delay_qs.first()

    mode = getattr(workspace, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7)
    is_rolling = mode == Workspace.ScheduleMode.ROLLING_24_7
    reel_target = min(int(getattr(workspace, "daily_reel_target", 12 if is_rolling else 10) or (12 if is_rolling else 10)), max_reels_cap)
    image_target = min(int(getattr(workspace, "daily_image_target", 24 if is_rolling else 0) or 0), max_images_cap) if is_rolling else 0
    total_target = min(reel_target + image_target, max_posts_cap)

    morning_slots, evening_slots = get_workspace_slot_lists(workspace)
    slot_items = []
    for s, eff_status, is_cancelled, is_deferred, eff_reason in enriched_slots:
        pj = pub_jobs_by_key.get(f"pub:{s.scheduled_post_id}") if s.scheduled_post_id else None
        pj_payload = (pj.payload or {}) if pj else {}
        is_due_blocked = _slot_is_due_blocked(s, eff_status, eff_reason)
        slot_items.append(
            {
                "id": str(s.id),
                "batch": s.batch,
                "post_type": s.post_type,
                "cycle_index": s.cycle_index,
                "slot_index": s.slot_index,
                "slot_time_ist": s.slot_time_ist,
                "scheduled_for": to_utc_iso(s.scheduled_for),
                "scheduled_for_ist": format_ist(s.scheduled_for),
                "status": eff_status,
                "scheduled_post_status": s.scheduled_post.status if s.scheduled_post_id and s.scheduled_post else None,
                "publish_job_status": pj.status if pj else None,
                "publish_dry_run": pj_payload.get("dry_run") if pj else None,
                "publish_live_authorized": pj_payload.get("live_publish_authorized") if pj else None,
                "is_promotion_blocked": is_due_blocked,
                "is_cancelled": is_cancelled,
                "is_deferred": is_deferred,
                "article_id": str(s.article_id) if s.article_id else None,
                "article_title": s.article.title if s.article_id and s.article else "",
                "video_project_id": str(s.video_project_id) if s.video_project_id else None,
                "draft_id": str(s.draft_id) if s.draft_id else None,
                "scheduled_post_id": str(s.scheduled_post_id) if s.scheduled_post_id else None,
                "ig_container_ready": bool(
                    s.scheduled_post_id
                    and s.scheduled_post
                    and s.scheduled_post.ig_container_id
                    and s.scheduled_post.container_status in {"FINISHED", "PUBLISHED"}
                ),
                "actual_published_at": to_utc_iso(s.actual_published_at),
                "publish_delay_seconds": s.publish_delay_seconds,
                "reason": eff_reason,
                "blocking_reason": eff_reason if (is_due_blocked or eff_status == DailyReelSlot.Status.AWAITING_REVIEW) else "",
            }
        )

    # Real database-backed worker, source, Gemini AI quota, jobs summary, and skipped reasons
    from apps.ai_agents.models import AIUsageLog
    from apps.sources.models import NewsSource

    video_failed_today = VideoProject.objects.filter(
        workspace=workspace,
        created_at__gte=start_utc,
        created_at__lt=end_utc,
        status=VideoProject.Status.FAILED,
    ).count()
    image_failed_today = AutomationJob.objects.filter(
        workspace=workspace,
        job_type=AutomationJob.JobType.RENDER_IMAGE,
        status=AutomationJob.Status.FAILED,
        updated_at__gte=start_utc,
        updated_at__lt=end_utc,
    ).count()
    video_renders_remaining = max(0, max_videos_daily - videos_created_today)
    image_renders_remaining = max(0, max_images_daily - images_created_today)

    ws_jobs_qs = AutomationJob.objects.filter(workspace=workspace)
    queued_jobs = ws_jobs_qs.filter(status=AutomationJob.Status.QUEUED).count()
    leased_jobs = ws_jobs_qs.filter(status=AutomationJob.Status.LEASED).count()
    stale_cutoff = check_now - timedelta(minutes=10)
    stale_jobs = ws_jobs_qs.filter(
        status=AutomationJob.Status.LEASED,
        lease_expires_at__lt=check_now,
    ).count()
    last_hb_job = (
        ws_jobs_qs.filter(heartbeat_at__isnull=False).order_by("-heartbeat_at").first()
        or ws_jobs_qs.filter(status=AutomationJob.Status.COMPLETED).order_by("-updated_at").first()
    )
    last_hb_at = (last_hb_job.heartbeat_at or last_hb_job.updated_at) if last_hb_job else None
    last_hb_age = int((check_now - last_hb_at).total_seconds()) if last_hb_at else None
    if stale_jobs > 0 or (last_hb_at is not None and last_hb_at < stale_cutoff and queued_jobs > 0):
        worker_status = "degraded"
    elif leased_jobs > 0 or (last_hb_age is not None and last_hb_age <= 900):
        worker_status = "healthy"
    else:
        worker_status = "idle"

    failed_jobs_today_qs = ws_jobs_qs.filter(
        status=AutomationJob.Status.FAILED,
        updated_at__gte=start_utc,
        updated_at__lt=end_utc,
    ).order_by("-updated_at")
    failed_jobs_today = failed_jobs_today_qs.count()
    recent_failures = [
        {
            "id": str(j.id),
            "job_type": j.job_type,
            "error": (j.last_error or "")[:240],
            "attempts": int(j.attempts or 0),
            "max_attempts": int(j.max_attempts or 0),
            "updated_at": to_utc_iso(j.updated_at),
        }
        for j in failed_jobs_today_qs[:5]
    ]

    all_sources = list(NewsSource.objects.filter(workspace=workspace).order_by("name"))
    source_items = []
    enabled_sources = 0
    healthy_sources = 0
    failing_sources = 0
    for src in all_sources:
        raw_err = src.last_error or ""
        err_low = raw_err.lower()
        is_legacy_cap_note = err_low.startswith("daily rss article cap reached")
        display_err = "" if is_legacy_cap_note else raw_err
        if not src.enabled:
            src_status = "disabled"
        elif is_legacy_cap_note:
            src_status = "healthy"
            enabled_sources += 1
            healthy_sources += 1
        elif any(tok in err_low for tok in ("429", "quota", "rate limit", "too many requests")):
            src_status = "quota_limited"
            enabled_sources += 1
            failing_sources += 1
        elif raw_err:
            src_status = "error"
            enabled_sources += 1
            failing_sources += 1
        elif src.last_fetched_at is None:
            src_status = "never_fetched"
            enabled_sources += 1
        else:
            src_status = "healthy"
            enabled_sources += 1
            healthy_sources += 1
        source_items.append(
            {
                "id": str(src.id),
                "name": src.name,
                "enabled": bool(src.enabled),
                "language": src.language,
                "status": src_status,
                "last_fetched_at": to_utc_iso(src.last_fetched_at),
                "last_error": display_err[:240],
                "total_articles_collected": int(src.total_articles_collected or 0),
            }
        )

    ig_acct = (
        InstagramAccount.objects.filter(
            workspace=workspace,
            status=InstagramAccount.Status.CONNECTED,
            can_publish=True,
        )
        .order_by("-last_verified_at", "-updated_at")
        .first()
        or InstagramAccount.objects.filter(workspace=workspace)
        .order_by("-updated_at")
        .first()
    )
    ig_token_expired = bool(ig_acct and ig_acct.token_expires_at and ig_acct.token_expires_at <= check_now)
    instagram_health = {
        "connected": bool(
            ig_acct
            and ig_acct.status == InstagramAccount.Status.CONNECTED
            and ig_acct.can_publish
            and not ig_token_expired
        ),
        "status": (
            "expired"
            if ig_token_expired
            else (ig_acct.status if ig_acct else "disconnected")
        ),
        "username": ig_acct.username if ig_acct else "",
        "can_publish": bool(ig_acct and ig_acct.can_publish and not ig_token_expired),
        "token_expires_at": to_utc_iso(ig_acct.token_expires_at) if ig_acct else None,
        "last_verified_at": to_utc_iso(ig_acct.last_verified_at) if ig_acct else None,
    }

    from apps.ai_agents.services import get_workspace_ai_budget_snapshot

    gemini_logs_today = AIUsageLog.objects.filter(
        workspace=workspace,
        provider__iexact="gemini",
        created_at__gte=start_utc,
        created_at__lt=end_utc,
    )
    gemini_used_today = gemini_logs_today.count()
    in_flight_reserved_today = gemini_logs_today.filter(
        succeeded=False,
        error_message__startswith="[reserved]",
    ).count()
    gemini_failed_logs = gemini_logs_today.filter(succeeded=False).exclude(
        error_message__startswith="[reserved]",
    )
    gemini_failed_today = gemini_failed_logs.count()
    gemini_quota_errors_today = gemini_failed_logs.filter(
        Q(error_message__icontains="429")
        | Q(error_message__icontains="quota")
        | Q(error_message__icontains="RESOURCE_EXHAUSTED")
    ).count()
    gemini_503_errors_today = gemini_failed_logs.filter(
        Q(error_message__icontains="503")
        | Q(error_message__icontains="UNAVAILABLE")
        | Q(error_message__icontains="overloaded")
    ).count()
    ai_budget = get_workspace_ai_budget_snapshot(workspace, now=now)
    gemini_limit = int(ai_budget["daily_limit"])
    gemini_cooldown = ai_budget.get("cooldown") or {}

    reason_counts: dict[tuple[str, str], int] = {}
    for _s, eff, _is_canc, is_def, eff_reason in enriched_slots:
        is_promo_blocked = _slot_is_due_blocked(_s, eff, eff_reason)
        if eff in {DailyReelSlot.Status.SKIPPED, DailyReelSlot.Status.FAILED} or is_def or is_promo_blocked:
            label = (eff_reason or ("Blocked from live promotion." if is_promo_blocked else f"Slot {eff}")).strip()[:160]
            key = ("deferred" if is_def else ("blocked" if is_promo_blocked else eff), label)
            reason_counts[key] = reason_counts.get(key, 0) + 1
    skipped_reasons = [
        {"status": st, "reason": rsn, "count": cnt}
        for (st, rsn), cnt in sorted(reason_counts.items(), key=lambda kv: (-kv[1], kv[0][1]))[:8]
    ]

    return {
        "workspace_id": str(workspace.id),
        "slot_date_ist": target_date.isoformat(),
        "timezone": "Asia/Kolkata",
        "schedule_mode": mode,
        "cycle_interval_minutes": int(getattr(workspace, "cycle_interval_minutes", 120) or 120),
        "cycle_start_time_ist": str(getattr(workspace, "cycle_start_time_ist", "00:00") or "00:00"),
        "image_post_offset_1_minutes": int(getattr(workspace, "image_post_offset_1_minutes", 5) if getattr(workspace, "image_post_offset_1_minutes", None) is not None else 5),
        "image_post_offset_2_minutes": int(getattr(workspace, "image_post_offset_2_minutes", 10) if getattr(workspace, "image_post_offset_2_minutes", None) is not None else 10),
        "daily_target": reel_target,
        "daily_reel_target": reel_target,
        "daily_image_target": image_target,
        "daily_total_target": total_target,
        "daily_cap_max": max_posts_cap,
        "daily_cap_remaining": max(0, max_posts_cap - posts_published_total),
        "max_videos_daily": max_videos_daily,
        "videos_created_today": videos_created_today,
        "news_collected": news_collected,
        "reels_rendering": rendering_count,
        "reels_ready": ready_count,
        "reels_container_ready": container_ready_count,
        "reels_awaiting_review": awaiting_review_count,
        "reels_published": reels_published_total,
        "images_published": images_published_total,
        "total_published": max(posts_published_total, published_slots_count),
        "pending_slots": pending_count,
        "deferred_slots": deferred_count,
        "blocked_slots": blocked_count,
        "remaining_slots": remaining_slots,
        "failed_slots": failed_count,
        "skipped_slots": skipped_count,
        "cancelled_slots": cancelled_count,
        "next_scheduled_at_utc": to_utc_iso(next_slot.scheduled_for) if next_slot else None,
        "next_scheduled_at_ist": format_ist(next_slot.scheduled_for) if next_slot else "",
        "next_slot_time_ist": next_slot.slot_time_ist if next_slot else "",
        "next_slot_post_type": next_slot.post_type if next_slot else "",
        "avg_publish_delay_seconds": round(float(avg_delay), 1) if avg_delay is not None else None,
        "latest_publish_delay_seconds": latest_delay_obj.publish_delay_seconds if latest_delay_obj else None,
        "automation_paused": bool(workspace.automation_paused),
        "automation_mode": workspace.automation_mode,
        "auto_reel_pipeline_enabled": bool(getattr(workspace, "auto_reel_pipeline_enabled", False)),
        "auto_24_7_enabled": bool(getattr(workspace, "auto_24_7_enabled", False)),
        "auto_approve_verified_content": bool(getattr(workspace, "auto_approve_verified_content", False)),
        "auto_prepare_ig_containers": bool(getattr(workspace, "auto_prepare_ig_containers", True)),
        "max_missed_cycles_per_tick": int(getattr(workspace, "max_missed_cycles_per_tick", 1) or 1),
        "quota": {
            "ig_quota_used": int(ig_quota.get("quota_usage") or 0),
            "ig_quota_limit": int(ig_quota.get("quota_total") or 50),
            "ig_quota_remaining": int(ig_quota.get("quota_remaining") or 0),
            "ig_quota_source": str(ig_quota.get("source") or "local_estimate"),
            "videos_created_today": videos_created_today,
            "max_videos_daily": max_videos_daily,
            "video_renders_remaining": video_renders_remaining,
            "video_failed_today": video_failed_today,
            "images_created_today": images_created_today,
            "max_images_daily": max_images_daily,
            "image_renders_remaining": image_renders_remaining,
            "image_failed_today": image_failed_today,
            "calendar_videos_created_today": calendar_videos_created_today,
            "calendar_images_created_today": calendar_images_created_today,
            "overnight_video_reserve": overnight_reserve["videos"],
            "overnight_image_reserve": overnight_reserve["images"],
            "articles_collected_today": news_collected,
            "max_articles_daily": max_articles_daily,
        },
        "worker_health": {
            "status": worker_status,
            "last_heartbeat_at": to_utc_iso(last_hb_at),
            "last_heartbeat_age_seconds": last_hb_age,
            "last_worker_id": last_hb_job.worker_id if last_hb_job else "",
            "active_leased_jobs": leased_jobs,
            "stale_leased_jobs": stale_jobs,
        },
        "source_health": {
            "total": len(all_sources),
            "enabled": enabled_sources,
            "healthy": healthy_sources,
            "failing": failing_sources,
            "sources": source_items,
        },
        "gemini_quota": {
            "requests_used_today": gemini_used_today,
            "requests_limit": gemini_limit,
            "requests_remaining": max(0, gemini_limit - gemini_used_today),
            "in_flight_reserved_today": in_flight_reserved_today,
            "limit_source": ai_budget["limit_source"],
            "ai_visual_metadata_enabled": ai_budget["ai_visual_metadata_enabled"],
            "visual_metadata_limit": ai_budget["visual_metadata_limit"],
            "visual_metadata_used": ai_budget["visual_metadata_used"],
            "by_agent": ai_budget["by_agent"],
            "reserved_for_reels": ai_budget["reserve_for_reels"],
            "reserved_for_scheduled_content": ai_budget["reserve_for_scheduled_content"],
            "next_reset_at_utc": ai_budget["next_reset_at_utc"],
            "next_reset_at_ist": ai_budget["next_reset_at_ist"],
            "failed_today": gemini_failed_today,
            "quota_errors_today": gemini_quota_errors_today,
            "service_unavailable_errors_today": gemini_503_errors_today,
            "cooldown_active": bool(gemini_cooldown),
            "cooldown_kind": str(gemini_cooldown.get("error_kind") or ""),
            "cooldown_reason": str(gemini_cooldown.get("reason") or ""),
            "cooldown_until": gemini_cooldown.get("cooldown_until"),
            "quota_exhausted": bool(gemini_used_today >= gemini_limit or gemini_quota_errors_today > 0),
        },
        "jobs_summary": {
            "pending_jobs": queued_jobs + leased_jobs,
            "queued_jobs": queued_jobs,
            "leased_jobs": leased_jobs,
            "stale_jobs": stale_jobs,
            "failed_jobs_today": failed_jobs_today,
            "recent_failures": recent_failures,
        },
        "skipped_reasons": skipped_reasons,
        "instagram_health": instagram_health,
        "morning_reel_slots": morning_slots,
        "evening_reel_slots": evening_slots,
        "slots": slot_items,
    }
