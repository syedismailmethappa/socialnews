"""
Workflow validation and PostgreSQL transaction-locked job queue service.
Uses SELECT ... FOR UPDATE SKIP LOCKED on PostgreSQL to prevent duplicate worker claims.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any
import uuid

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from apps.automation.models import AutomationJob
from apps.instagram.client import is_dry_run_enforced
from apps.publishing.scheduler import (
    IST_TZ,
    format_ist,
    inspect_publish_queue,
    is_scheduled_live_env_allowed,
    to_utc_iso,
)
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace


def validate_workflow_dag(nodes: list[dict], edges: list[dict]) -> tuple[bool, str]:
    """Verify workflow contains no cycles before saving or executing."""
    node_ids = {n.get("id") for n in nodes if n.get("id")}
    adjacency: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for edge in edges:
        src = edge.get("source")
        tgt = edge.get("target")
        if src in adjacency and tgt in adjacency:
            adjacency[src].append(tgt)

    visiting: set[str] = set()
    visited: set[str] = set()

    def has_cycle(nid: str) -> bool:
        if nid in visiting:
            return True
        if nid in visited:
            return False
        visiting.add(nid)
        for nxt in adjacency.get(nid, []):
            if has_cycle(nxt):
                return True
        visiting.remove(nid)
        visited.add(nid)
        return False

    for nid in node_ids:
        if has_cycle(nid):
            return False, f"Cyclic dependency detected involving node '{nid}'."
    return True, "Workflow graph is valid."


def claim_next_job(
    worker_id: str,
    job_types: list[str] | None = None,
    lease_seconds: int = 300,
    scheduled_post_id: str | None = None,
) -> AutomationJob | None:
    """Atomically claim a due job or recover a stale leased job."""
    from django.db import connection

    now = timezone.now()
    target_sched_id = str(scheduled_post_id or "").strip()
    with transaction.atomic():
        qs = AutomationJob.objects.filter(
            status__in=[AutomationJob.Status.QUEUED, AutomationJob.Status.LEASED],
            run_after__lte=now,
        )
        if connection.features.has_select_for_update_skip_locked:
            qs = qs.select_for_update(skip_locked=True)
        else:
            qs = qs.select_for_update()
        if job_types:
            qs = qs.filter(job_type__in=job_types)
        candidates = qs.order_by("priority", "run_after")
        for job in candidates:
            if target_sched_id:
                job_sched = str((job.payload or {}).get("scheduled_post_id") or "").strip()
                if job_sched != target_sched_id:
                    continue
            if job.job_type == AutomationJob.JobType.PUBLISH_POST:
                sched_id = str((job.payload or {}).get("scheduled_post_id") or "").strip()
                if sched_id:
                    from apps.publishing.models import ContentDraft, PublishedPost, ScheduledPost
                    sched = ScheduledPost.objects.filter(id=sched_id, workspace_id=job.workspace_id).first()
                    if sched:
                        if sched.status == ContentDraft.Status.CANCELLED:
                            from apps.publishing.daily_reels import sync_slot_after_cancel
                            job.status = AutomationJob.Status.CANCELLED
                            job.last_error = "Scheduled post was cancelled."
                            job.save(update_fields=["status", "last_error", "updated_at"])
                            sync_slot_after_cancel(sched, reason="Scheduled post was cancelled.")
                            continue
                        if sched.status == ContentDraft.Status.PUBLISHED or PublishedPost.objects.filter(draft_id=sched.draft_id).exists():
                            job.status = AutomationJob.Status.COMPLETED
                            job.last_error = ""
                            job.save(update_fields=["status", "last_error", "updated_at"])
                            continue
                        if sched.reconciliation_required:
                            job.status = AutomationJob.Status.FAILED
                            job.last_error = "Previous publish attempt requires reconciliation before retrying."
                            job.result = {
                                **(job.result if isinstance(job.result, dict) else {}),
                                "error_class": "reconciliation_required",
                                "no_retry": True,
                            }
                            job.save(update_fields=["status", "last_error", "result", "updated_at"])
                            continue
                        if sched.scheduled_for and sched.scheduled_for > now:
                            # Never claim or publish before the scheduled UTC time.
                            if job.run_after != sched.scheduled_for:
                                job.run_after = sched.scheduled_for
                                job.save(update_fields=["run_after", "updated_at"])
                            continue
            if job.status == AutomationJob.Status.LEASED and job.lease_expires_at and job.lease_expires_at > now:
                continue
            if job.attempts >= job.max_attempts:
                job.status = AutomationJob.Status.FAILED
                job.last_error = "Exceeded maximum retry attempts."
                job.save(update_fields=["status", "last_error", "updated_at"])
                continue
            if job.job_type == AutomationJob.JobType.PUBLISH_POST:
                payload = dict(job.payload or {})
                trigger_source = str(payload.get("trigger_source") or "").strip().lower()
                is_explicit_preview = (
                    payload.get("explicit_dry_run") is True
                    or trigger_source == "dry_run_test"
                )
                if is_explicit_preview:
                    # Never promote or lease explicit manual/test preview dry-run jobs to a live worker.
                    continue
                if payload.get("dry_run") is not False or payload.get("live_publish_authorized") is not True:
                    sched_id = str(payload.get("scheduled_post_id") or "").strip()
                    if sched_id:
                        from apps.publishing.models import ScheduledPost
                        from apps.publishing.scheduler import (
                            ensure_publish_job_for_scheduled_post,
                            is_scheduled_live_env_allowed,
                        )
                        if is_scheduled_live_env_allowed():
                            sched = ScheduledPost.objects.select_related(
                                "workspace", "draft", "instagram_account"
                            ).filter(id=sched_id, workspace_id=job.workspace_id).first()
                            if sched:
                                # Re-queue stale-leased dry-run jobs before syncing (dry_run never called Meta API).
                                if job.status == AutomationJob.Status.LEASED:
                                    job.status = AutomationJob.Status.QUEUED
                                    job.lease_expires_at = None
                                    job.save(update_fields=["status", "lease_expires_at", "updated_at"])
                                ensure_publish_job_for_scheduled_post(sched, now=now, sync_existing=True)
                                job.refresh_from_db(fields=["payload", "status", "run_after"])
                                payload = dict(job.payload or {})
                    if payload.get("dry_run") is not False or payload.get("live_publish_authorized") is not True:
                        from django.conf import settings

                        env_live_publishing = (
                            not bool(getattr(settings, "DRY_RUN", True))
                            and bool(getattr(settings, "ALLOW_LIVE_PUBLISHING", False))
                        )
                        # Targeted claims in safe dry-run mode (for non-explicit-preview jobs) preserve
                        # single-post targeting tests; untargeted sweeps and live-mode workers skip
                        # unpromoted dry-run jobs so they never fail with no_retry=True or starve live posts.
                        if not target_sched_id or env_live_publishing:
                            continue
            job.status = AutomationJob.Status.LEASED
            job.worker_id = worker_id
            job.attempts += 1
            job.lease_expires_at = now + timedelta(seconds=lease_seconds)
            job.heartbeat_at = now
            job.save(
                update_fields=["status", "worker_id", "attempts", "lease_expires_at", "heartbeat_at", "updated_at"]
            )
            return job
    return None


def _safe_parse_uuid(value: object) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None or value == "":
        return None
    try:
        return uuid.UUID(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return None


def resolve_ist_schedule_slot(when: datetime | None = None) -> dict[str, Any]:
    """
    Map a UTC timestamp to the intended 6:00 AM IST or 6:00 PM IST schedule slot.
    Handles delayed GitHub Actions runs (including runs arriving after midnight IST
    for the previous evening's 6:00 PM IST occurrence).
    """
    ref = when or timezone.now()
    if not timezone.is_aware(ref):
        ref = timezone.make_aware(ref, dt_timezone.utc)
    now_ist = ref.astimezone(IST_TZ)
    if now_ist.hour >= 18:
        slot_ist = now_ist.replace(hour=18, minute=0, second=0, microsecond=0)
        slot_label = "1800_ist"
    elif now_ist.hour >= 6:
        slot_ist = now_ist.replace(hour=6, minute=0, second=0, microsecond=0)
        slot_label = "0600_ist"
    else:
        prev_day = now_ist.date() - timedelta(days=1)
        slot_ist = datetime(prev_day.year, prev_day.month, prev_day.day, 18, 0, 0, tzinfo=IST_TZ)
        slot_label = "1800_ist"
    slot_utc = slot_ist.astimezone(dt_timezone.utc)
    slot_date_ist = slot_ist.strftime("%Y-%m-%d")
    return {
        "slot_key": f"{slot_date_ist}-{slot_label}",
        "slot_date_ist": slot_date_ist,
        "slot_label": slot_label,
        "slot_hour_ist": slot_ist.hour,
        "slot_utc": to_utc_iso(slot_utc),
        "slot_ist": format_ist(slot_utc),
    }


def get_cycle_prepare_lead_minutes() -> int:
    return max(10, min(120, int(getattr(settings, "CYCLE_PREPARE_LEAD_MINUTES", 35) or 35)))


def resolve_rolling_cycle_slot(
    when: datetime | None = None,
    *,
    interval_minutes: int = 120,
    start_time_ist: str = "00:00",
    lead_minutes: int = 0,
) -> dict[str, Any]:
    """
    Map a UTC timestamp to the target rolling 24/7 IST collection cycle
    (default every 120 minutes starting at 00:00 IST: all 12 cycles
    00:00, 02:00, 04:00, 06:00, 08:00, 10:00, 12:00, 14:00, 16:00, 18:00, 20:00, 22:00 IST).

    When `lead_minutes > 0` and the upcoming cycle starts within `lead_minutes`,
    advances the target to that upcoming cycle (including across midnight IST,
    e.g., 23:25–23:59 IST prepares next day's 00:00 IST cycle).
    """
    ref = when or timezone.now()
    if not timezone.is_aware(ref):
        ref = timezone.make_aware(ref, dt_timezone.utc)
    now_ist = ref.astimezone(IST_TZ)

    interval = max(60, min(360, int(interval_minutes or 120)))
    lead = max(0, min(interval - 1, int(lead_minutes or 0)))
    try:
        sh, sm = (int(x) for x in str(start_time_ist or "00:00").strip().split(":", 1))
        if not (0 <= sh <= 23 and 0 <= sm <= 59):
            sh, sm = 0, 0
    except ValueError:
        sh, sm = 0, 0

    anchor_ist = now_ist.replace(hour=sh, minute=sm, second=0, microsecond=0)
    if anchor_ist > now_ist:
        anchor_ist -= timedelta(days=1)

    elapsed_min = int((now_ist - anchor_ist).total_seconds() // 60)
    cycle_num = elapsed_min // interval
    current_slot_ist = anchor_ist + timedelta(minutes=cycle_num * interval)
    next_slot_ist = current_slot_ist + timedelta(minutes=interval)

    is_prep_window = False
    if lead > 0 and (next_slot_ist - now_ist) <= timedelta(minutes=lead):
        target_slot_ist = next_slot_ist
        upcoming_after_ist = target_slot_ist + timedelta(minutes=interval)
        is_prep_window = True
    else:
        target_slot_ist = current_slot_ist
        upcoming_after_ist = next_slot_ist

    slot_utc = target_slot_ist.astimezone(dt_timezone.utc)
    next_utc = upcoming_after_ist.astimezone(dt_timezone.utc)
    slot_date_ist = target_slot_ist.strftime("%Y-%m-%d")
    slot_label = target_slot_ist.strftime("%H%M") + "_ist"
    next_date_ist = upcoming_after_ist.strftime("%Y-%m-%d")
    next_label = upcoming_after_ist.strftime("%H%M") + "_ist"

    return {
        "slot_key": f"{slot_date_ist}-r{slot_label}",
        "slot_date_ist": slot_date_ist,
        "cycle_slot_date_ist": slot_date_ist,
        "slot_label": slot_label,
        "slot_hour_ist": target_slot_ist.hour,
        "slot_utc": to_utc_iso(slot_utc),
        "slot_ist": format_ist(slot_utc),
        "is_prep_window": is_prep_window,
        "lead_minutes": lead,
        "next_slot_key": f"{next_date_ist}-r{next_label}",
        "next_slot_utc": to_utc_iso(next_utc),
        "next_slot_ist": format_ist(next_utc),
    }


def resolve_rolling_2h_slot(
    when: datetime | None = None,
    *,
    interval_minutes: int = 120,
    start_time_ist: str = "00:00",
) -> dict[str, Any]:
    """
    Map a UTC timestamp to the current rolling 24/7 IST collection cycle
    (default every 120 minutes starting at 00:00 IST: 00:00, 02:00, ... 22:00 IST).
    """
    return resolve_rolling_cycle_slot(
        when,
        interval_minutes=interval_minutes,
        start_time_ist=start_time_ist,
        lead_minutes=0,
    )


def is_workspace_rolling_24_7(workspace: Workspace) -> bool:
    """True only when BOTH workspace opt-in (auto_24_7_enabled) and backend ROLLING_24_7_NEWS are enabled."""
    if not bool(getattr(settings, "ROLLING_24_7_NEWS", True)):
        return False
    if not bool(getattr(workspace, "auto_24_7_enabled", False)):
        return False
    return getattr(workspace, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7) != Workspace.ScheduleMode.FIXED_BATCHES


def resolve_workspace_schedule_slot(
    workspace: Workspace,
    when: datetime | None = None,
    *,
    use_lead_window: bool = True,
) -> tuple[dict[str, Any], bool]:
    """
    Single source of truth mapping a workspace + timestamp to its active schedule slot.
    Returns (slot_dict, is_rolling_24_7).
    """
    if is_workspace_rolling_24_7(workspace):
        lead = get_cycle_prepare_lead_minutes() if use_lead_window else 0
        slot = resolve_rolling_cycle_slot(
            when,
            interval_minutes=int(getattr(workspace, "cycle_interval_minutes", 120) or 120),
            start_time_ist=str(getattr(workspace, "cycle_start_time_ist", "00:00") or "00:00"),
            lead_minutes=lead,
        )
        return slot, True
    return resolve_ist_schedule_slot(when), False


def _compute_effective_daily_limit(workspace: Workspace) -> int:
    env_daily = max(1, int(getattr(settings, "DAILY_NEWS_LIMIT", 10) or 10))
    env_img_cap = max(1, int(getattr(settings, "MAX_IMAGES_DAILY", 15) or 15))
    ws_daily = max(1, int(workspace.daily_news_limit or env_daily))
    return max(1, min(ws_daily, env_daily, env_img_cap, 10))


def enqueue_daily_pipeline_for_workspace(
    workspace: Workspace,
    *,
    requested_dry_run: bool | None = True,
    language: str | None = None,
    trigger_source: str = "manual",
    schedule_slot: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> tuple[AutomationJob, bool, bool]:
    """
    Transactionally enqueue a daily collect_news -> verify_and_rank -> render_image ->
    render_carousel -> render_video -> publishing cycle for a workspace.

    Shared by both DailyPipelineTriggerView (manual user) and WorkerDailyPipelineTriggerView
    (internal scheduled trigger). Always enforces environment DRY_RUN protections.
    Returns (job, created, effective_dry_run).
    """
    run_now = now or timezone.now()
    if not timezone.is_aware(run_now):
        run_now = timezone.make_aware(run_now, dt_timezone.utc)

    rolling_24_7 = is_workspace_rolling_24_7(workspace)
    if rolling_24_7:
        lang = "ta"
    else:
        lang = str(language or (workspace.preferred_languages or ["en"])[0] or "en").strip().lower()[:8] or "en"
    is_scheduled = trigger_source == "schedule"

    # Never allow request/job payloads to override backend dry-run restrictions.
    effective_dry_run = is_dry_run_enforced(requested_dry_run)
    if is_scheduled and not is_scheduled_live_env_allowed():
        effective_dry_run = True

    # For scheduled runs, only AUTOMATIC workspaces may propagate schedule=True (and only when live env gates pass).
    allow_schedule = (not effective_dry_run) and (
        workspace.automation_mode == Workspace.AutomationMode.AUTOMATIC if is_scheduled else True
    )
    effective_limit = _compute_effective_daily_limit(workspace)

    if schedule_slot:
        # Omit dry/live suffix from scheduled slot key so retries for the same IST occurrence cannot duplicate jobs.
        idem_key = f"daily_cycle:{workspace.id}:sched:{schedule_slot['slot_key']}"
    else:
        run_tag = run_now.astimezone(dt_timezone.utc).strftime("%Y%m%d%H%M")
        idem_key = f"daily_cycle:{workspace.id}:{run_tag}:{'dry' if effective_dry_run else 'live'}"

    payload: dict[str, Any] = {
        "chain_pipeline": True,
        "rolling_24_7": rolling_24_7,
        "chain_legacy_media": not rolling_24_7,
        "dry_run": effective_dry_run,
        "language": lang,
        "limit": effective_limit,
        "schedule": allow_schedule,
        "trigger_source": trigger_source,
        "triggered_at_utc": to_utc_iso(run_now),
        "triggered_at_ist": format_ist(run_now),
    }
    if schedule_slot:
        payload["schedule_slot"] = schedule_slot["slot_key"]
        payload["scheduled_for"] = schedule_slot["slot_utc"]
        payload["scheduled_for_ist"] = schedule_slot["slot_ist"]

    with transaction.atomic():
        locked_ws = Workspace.objects.select_for_update().filter(id=workspace.id).first() or workspace
        try:
            job, created = AutomationJob.objects.get_or_create(
                idempotency_key=idem_key,
                defaults={
                    "workspace": locked_ws,
                    "job_type": AutomationJob.JobType.COLLECT_NEWS,
                    "payload": payload,
                    "status": AutomationJob.Status.QUEUED,
                    "priority": 3,
                    "run_after": run_now,
                },
            )
        except IntegrityError:
            job = AutomationJob.objects.get(idempotency_key=idem_key)
            created = False
    return job, created, effective_dry_run


def trigger_scheduled_daily_pipelines(
    *,
    requested_dry_run: bool | None = True,
    trigger_source: str = "schedule",
    workspace_ids: list[str] | None = None,
    language: str | None = None,
    scheduled_for: datetime | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Create idempotent collect_news jobs for all eligible active workspaces for the
    intended 6:00 AM IST or 6:00 PM IST schedule occurrence.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    slot_ref = scheduled_for or check_now
    lead_minutes = get_cycle_prepare_lead_minutes()
    # Default response slot uses rolling slot only if ROLLING_24_7_NEWS is on; per-workspace slot resolves below.
    default_slot = (
        resolve_rolling_cycle_slot(slot_ref, lead_minutes=lead_minutes)
        if bool(getattr(settings, "ROLLING_24_7_NEWS", True))
        else resolve_ist_schedule_slot(slot_ref)
    )

    env_dry_run_forced = is_dry_run_enforced(requested_dry_run) or (
        trigger_source == "schedule" and not is_scheduled_live_env_allowed()
    )
    if not bool(getattr(settings, "AUTOMATION_ENABLED", False)):
        return {
            "automation_enabled": False,
            "triggered": False,
            "dry_run": env_dry_run_forced,
            "slot": default_slot,
            "created_count": 0,
            "existing_count": 0,
            "skipped_count": 0,
            "jobs": [],
            "skipped": [],
            "reason": "AUTOMATION_ENABLED is disabled in backend settings.",
        }

    # Resolve optional explicit workspace allowlist (request and/or AUTOMATION_WORKSPACE_IDS setting).
    req_uuids: set[uuid.UUID] | None = None
    if workspace_ids is not None:
        req_uuids = set()
        for raw in workspace_ids:
            parsed = _safe_parse_uuid(raw)
            if parsed is None:
                raise ValueError(f"Invalid workspace UUID '{raw}'.")
            req_uuids.add(parsed)

    configured_raw = getattr(settings, "AUTOMATION_WORKSPACE_IDS", None) or []
    cfg_uuids: set[uuid.UUID] = set()
    for raw in configured_raw:
        parsed = _safe_parse_uuid(raw)
        if parsed is not None:
            cfg_uuids.add(parsed)

    qs = Workspace.objects.all().order_by("created_at", "id")
    if cfg_uuids and req_uuids is not None:
        target_ids = cfg_uuids & req_uuids
        qs = qs.filter(id__in=target_ids)
    elif cfg_uuids:
        qs = qs.filter(id__in=cfg_uuids)
    elif req_uuids is not None:
        qs = qs.filter(id__in=req_uuids)

    from apps.instagram.client import count_published_posts_today_ist, get_max_auto_posts_daily
    from apps.publishing.daily_reels import get_ist_date

    today_ist_str = get_ist_date(check_now).isoformat()
    max_auto_posts = get_max_auto_posts_daily()

    jobs_out: list[dict[str, Any]] = []
    skipped_out: list[dict[str, Any]] = []
    created_count = 0
    existing_count = 0

    for ws in qs:
        if ws.automation_paused:
            skipped_out.append({"workspace_id": str(ws.id), "workspace_name": ws.name, "reason": "workspace_paused"})
            continue
        if ws.automation_mode == Workspace.AutomationMode.MANUAL:
            skipped_out.append({"workspace_id": str(ws.id), "workspace_name": ws.name, "reason": "automation_mode_manual"})
            continue
        if not NewsSource.objects.filter(workspace=ws, enabled=True).exists():
            skipped_out.append({"workspace_id": str(ws.id), "workspace_name": ws.name, "reason": "no_enabled_news_sources"})
            continue

        ws_slot, is_rolling = resolve_workspace_schedule_slot(ws, slot_ref, use_lead_window=True)
        # Skip rolling trigger only if today's cap is reached AND the target cycle is still for today
        # (allow overnight prep window 23:25-23:59 IST to prepare tomorrow's fresh 00:00 IST cycle).
        if is_rolling and ws_slot["slot_date_ist"] == today_ist_str:
            if count_published_posts_today_ist(ws, now=check_now) >= max_auto_posts:
                skipped_out.append({"workspace_id": str(ws.id), "workspace_name": ws.name, "reason": "daily_cap_reached"})
                continue

        job, created, eff_dry = enqueue_daily_pipeline_for_workspace(
            ws,
            requested_dry_run=requested_dry_run,
            language=language,
            trigger_source=trigger_source,
            schedule_slot=ws_slot,
            now=check_now,
        )
        if created:
            created_count += 1
        else:
            existing_count += 1
        jobs_out.append(
            {
                "workspace_id": str(ws.id),
                "workspace_name": ws.name,
                "job_id": str(job.id),
                "created": created,
                "status": job.status,
                "dry_run": eff_dry,
                "schedule_slot": ws_slot["slot_key"],
                "rolling_24_7": is_rolling,
            }
        )

    slot = default_slot

    return {
        "automation_enabled": True,
        "triggered": created_count > 0 or existing_count > 0,
        "dry_run": env_dry_run_forced,
        "slot": slot,
        "created_count": created_count,
        "existing_count": existing_count,
        "skipped_count": len(skipped_out),
        "jobs": jobs_out,
        "skipped": skipped_out,
    }


def _count_job_readiness(
    job_types: list[str],
    now: datetime,
    *,
    workspace_uuids: set[uuid.UUID] | None = None,
) -> dict[str, int]:
    """Read-only counts for queued, stale-leased (retryable), and actively leased jobs."""
    base_qs = AutomationJob.objects.filter(job_type__in=job_types)
    if workspace_uuids is not None:
        base_qs = base_qs.filter(workspace_id__in=workspace_uuids)

    queued_ready = base_qs.filter(
        status=AutomationJob.Status.QUEUED,
        run_after__lte=now,
        attempts__lt=F("max_attempts"),
    ).count()
    stale_leased = base_qs.filter(
        status=AutomationJob.Status.LEASED,
        run_after__lte=now,
        attempts__lt=F("max_attempts"),
    ).filter(
        Q(lease_expires_at__isnull=True) | Q(lease_expires_at__lte=now)
    ).count()
    active_leased = base_qs.filter(
        status=AutomationJob.Status.LEASED,
        lease_expires_at__gt=now,
    ).count()
    return {
        "queued_ready": queued_ready,
        "stale_leased": stale_leased,
        "active_leased": active_leased,
    }


def get_queue_readiness(
    *,
    now: datetime | None = None,
    workspace_ids: list[str] | None = None,
) -> dict[str, Any]:
    """
    Strictly read-only queue readiness snapshot for external schedulers (e.g. Cloudflare Worker).

    Never creates, claims, leases, mutates, or completes jobs or scheduled posts.
    Never exposes credentials, tokens, or private account data.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    else:
        check_now = check_now.astimezone(dt_timezone.utc)

    req_uuids: set[uuid.UUID] | None = None
    if workspace_ids is not None:
        req_uuids = set()
        for raw in workspace_ids:
            parsed = _safe_parse_uuid(raw)
            if parsed is None:
                raise ValueError(f"Invalid workspace UUID '{raw}'.")
            req_uuids.add(parsed)

    configured_raw = getattr(settings, "AUTOMATION_WORKSPACE_IDS", None) or []
    cfg_uuids: set[uuid.UUID] = set()
    for raw in configured_raw:
        parsed = _safe_parse_uuid(raw)
        if parsed is not None:
            cfg_uuids.add(parsed)

    effective_ws_filter: set[uuid.UUID] | None
    if cfg_uuids and req_uuids is not None:
        effective_ws_filter = cfg_uuids & req_uuids
    elif cfg_uuids:
        effective_ws_filter = cfg_uuids
    elif req_uuids is not None:
        effective_ws_filter = req_uuids
    else:
        effective_ws_filter = None

    automation_enabled = bool(getattr(settings, "AUTOMATION_ENABLED", False))
    env_dry_run = bool(getattr(settings, "DRY_RUN", True))
    allow_live_publishing = bool(getattr(settings, "ALLOW_LIVE_PUBLISHING", False))
    enable_scheduled_live = bool(getattr(settings, "ENABLE_SCHEDULED_LIVE_PUBLISHING", False))
    scheduled_live_ready = bool(is_scheduled_live_env_allowed())

    # 1. Publishing queue readiness (strictly read-only inspection; no sync_due_scheduled_publish_jobs).
    pub_report = inspect_publish_queue(now=check_now, limit=50)
    pub_counts = pub_report.get("counts") or {}
    pub_items = pub_report.get("items") or []
    due_live_ready = sum(1 for item in pub_items if item.get("due") and item.get("eligible_for_live"))
    jobs_needing_live_promotion = sum(1 for item in pub_items if item.get("needs_live_promotion"))
    due_content_ready = int(pub_counts.get("content_ready") or 0)
    pub_jobs = _count_job_readiness(
        [AutomationJob.JobType.PUBLISH_POST],
        check_now,
        workspace_uuids=req_uuids,
    )
    publishing_has_due = (
        due_content_ready > 0 or pub_jobs["queued_ready"] > 0 or pub_jobs["stale_leased"] > 0
    )

    # 2. Video & image rendering readiness.
    video_jobs = _count_job_readiness(
        [AutomationJob.JobType.RENDER_VIDEO],
        check_now,
        workspace_uuids=req_uuids,
    )
    image_jobs = _count_job_readiness(
        [AutomationJob.JobType.RENDER_IMAGE, AutomationJob.JobType.RENDER_CAROUSEL],
        check_now,
        workspace_uuids=req_uuids,
    )

    # 3. Import publishing & quota helpers once (strictly read-only queries below).
    from apps.instagram.client import (
        count_published_images_today_ist,
        count_published_posts_today_ist,
        count_published_reels_today_ist,
        get_max_auto_images_daily,
        get_max_auto_posts_daily,
        get_max_auto_reels_daily,
    )
    from apps.publishing.daily_reels import get_ist_date
    from apps.publishing.models import ContentDraft, DailyReelSlot, ScheduledPost

    today_ist = get_ist_date(check_now)
    today_ist_str = today_ist.isoformat()
    cycle_lead_minutes = get_cycle_prepare_lead_minutes()
    max_auto_reels_daily = get_max_auto_reels_daily()
    max_auto_images_daily = get_max_auto_images_daily()
    max_auto_posts_daily = get_max_auto_posts_daily()

    # 4. News queue + per-workspace slot readiness:
    #    - Uses rolling_slot_key (with CYCLE_PREPARE_LEAD_MINUTES & midnight rollover)
    #      for workspaces with auto_24_7_enabled=True AND ROLLING_24_7_NEWS=True.
    #    - Preserves original twice-daily IST slot_key for non-24/7 workspaces.
    news_jobs = _count_job_readiness(
        [AutomationJob.JobType.COLLECT_NEWS, AutomationJob.JobType.VERIFY_AND_RANK],
        check_now,
        workspace_uuids=req_uuids,
    )
    legacy_slot = resolve_ist_schedule_slot(check_now)
    rolling_slot = resolve_rolling_cycle_slot(check_now, lead_minutes=cycle_lead_minutes)
    eligible_workspace_count = 0
    pending_slot_workspaces = 0
    pending_rolling_workspaces = 0
    pending_legacy_workspaces = 0
    rolling_24_7_active = False

    if automation_enabled:
        ws_qs = Workspace.objects.filter(automation_paused=False).exclude(
            automation_mode=Workspace.AutomationMode.MANUAL
        )
        if effective_ws_filter is not None:
            ws_qs = ws_qs.filter(id__in=effective_ws_filter)

        eligible_slots: list[tuple[Workspace, str, dict[str, Any], bool]] = []
        for ws in ws_qs:
            if not NewsSource.objects.filter(workspace_id=ws.id, enabled=True).exists():
                continue
            ws_slot, is_rolling = resolve_workspace_schedule_slot(ws, check_now, use_lead_window=True)
            if is_rolling:
                rolling_24_7_active = True
                # Honor daily 36-post cap for today's IST date; allow overnight prep for tomorrow's 00:00 IST cycle.
                if ws_slot["slot_date_ist"] == today_ist_str:
                    if count_published_posts_today_ist(ws, now=check_now) >= max_auto_posts_daily:
                        continue
            idem_key = f"daily_cycle:{ws.id}:sched:{ws_slot['slot_key']}"
            eligible_slots.append((ws, idem_key, ws_slot, is_rolling))

        eligible_workspace_count = len(eligible_slots)
        if eligible_slots:
            slot_keys = [item[1] for item in eligible_slots]
            existing_keys = set(
                AutomationJob.objects.filter(idempotency_key__in=slot_keys).values_list(
                    "idempotency_key", flat=True
                )
            )
            for _, idem_key, ws_slot, is_rolling in eligible_slots:
                if idem_key not in existing_keys:
                    pending_slot_workspaces += 1
                    if is_rolling:
                        pending_rolling_workspaces += 1
                        rolling_slot = ws_slot
                    else:
                        pending_legacy_workspaces += 1

    slot_needs_trigger = automation_enabled and pending_slot_workspaces > 0
    news_has_work = (
        news_jobs["queued_ready"] > 0 or news_jobs["stale_leased"] > 0 or slot_needs_trigger
    )
    active_slot_key = (
        rolling_slot["slot_key"]
        if (rolling_24_7_active and (pending_rolling_workspaces > 0 or pending_legacy_workspaces == 0))
        else legacy_slot["slot_key"]
    )

    # 5. 24/7 Daily 36-post (12 Reels + 24 Images) container & cycle prep readiness (strictly read-only).
    lead_minutes = int(getattr(settings, "CONTAINER_PREPARE_LEAD_MINUTES", 20) or 20)
    prep_cutoff = check_now + timedelta(minutes=lead_minutes)

    containers_qs = ScheduledPost.objects.filter(
        status=ContentDraft.Status.SCHEDULED,
        scheduled_for__gt=check_now,
        scheduled_for__lte=prep_cutoff,
        reconciliation_required=False,
        ig_container_id="",
        workspace__automation_paused=False,
        workspace__auto_prepare_ig_containers=True,
        draft__post_type=ContentDraft.PostType.REEL,
    )
    if effective_ws_filter is not None:
        containers_qs = containers_qs.filter(workspace_id__in=effective_ws_filter)
    containers_to_prepare = containers_qs.count()

    due_within_window_qs = ScheduledPost.objects.filter(
        status=ContentDraft.Status.SCHEDULED,
        scheduled_for__lte=check_now,
        reconciliation_required=False,
    )
    if effective_ws_filter is not None:
        due_within_window_qs = due_within_window_qs.filter(workspace_id__in=effective_ws_filter)
    due_within_window = due_within_window_qs.count()

    reel_ws_qs = Workspace.objects.filter(automation_paused=False).filter(
        Q(auto_reel_pipeline_enabled=True) | Q(auto_24_7_enabled=True)
    )
    if effective_ws_filter is not None:
        reel_ws_qs = reel_ws_qs.filter(id__in=effective_ws_filter)
    slots_needing_prep = 0
    upcoming_cycle_slots_needing_prep = 0
    published_today_total = 0
    reels_published_today = 0
    images_published_today = 0
    cap_remaining_min = max_auto_posts_daily
    upcoming_prep_cutoff = check_now + timedelta(minutes=cycle_lead_minutes)
    for rws in reel_ws_qs:
        pub_total = count_published_posts_today_ist(rws, now=check_now)
        reels_pub = count_published_reels_today_ist(rws, now=check_now)
        imgs_pub = count_published_images_today_ist(rws, now=check_now)
        published_today_total += pub_total
        reels_published_today += reels_pub
        images_published_today += imgs_pub
        cap_remaining_min = min(cap_remaining_min, max(0, max_auto_posts_daily - pub_total))
        pending_qs = DailyReelSlot.objects.filter(
            workspace=rws,
            status=DailyReelSlot.Status.PENDING,
            article__isnull=True,
        )
        slots_needing_prep += pending_qs.filter(slot_date_ist=today_ist).count()
        upcoming_cycle_slots_needing_prep += pending_qs.filter(
            scheduled_for__gte=check_now - timedelta(minutes=15),
            scheduled_for__lte=upcoming_prep_cutoff,
        ).count()

    if not automation_enabled and bool(getattr(settings, "ROLLING_24_7_NEWS", True)):
        rolling_24_7_active = reel_ws_qs.filter(auto_24_7_enabled=True).exists()

    return {
        "checked_at_utc": to_utc_iso(check_now),
        "checked_at_ist": format_ist(check_now),
        "env_dry_run": env_dry_run,
        "allow_live_publishing": allow_live_publishing,
        "enable_scheduled_live_publishing": enable_scheduled_live,
        "scheduled_live_ready": scheduled_live_ready,
        "automation_enabled": automation_enabled,
        "max_publish_per_run": int(getattr(settings, "MAX_PUBLISH_PER_RUN", 2) or 2),
        "daily_news_limit": int(getattr(settings, "DAILY_NEWS_LIMIT", 10) or 10),
        "max_videos_daily": int(getattr(settings, "MAX_VIDEOS_DAILY", 12) or 12),
        "max_auto_reels_daily": max_auto_reels_daily,
        "max_auto_images_daily": max_auto_images_daily,
        "max_auto_posts_daily": max_auto_posts_daily,
        "publishing": {
            "due_total": int(pub_counts.get("due") or 0),
            "due_content_ready": due_content_ready,
            "due_live_ready": due_live_ready,
            "jobs_needing_live_promotion": jobs_needing_live_promotion,
            "blocked": int(pub_counts.get("blocked") or 0),
            "future": int(pub_counts.get("future") or 0),
            "queued_ready": pub_jobs["queued_ready"],
            "stale_leased": pub_jobs["stale_leased"],
            "active_leased": pub_jobs["active_leased"],
            "has_due_work": publishing_has_due,
            "has_live_work": due_live_ready > 0,
            "containers_to_prepare": containers_to_prepare,
            "due_within_window": due_within_window,
        },
        "video": {
            **video_jobs,
            "has_work": video_jobs["queued_ready"] > 0 or video_jobs["stale_leased"] > 0,
        },
        "image": {
            **image_jobs,
            "has_work": image_jobs["queued_ready"] > 0 or image_jobs["stale_leased"] > 0,
        },
        "news": {
            **news_jobs,
            "slot_key": legacy_slot["slot_key"],
            "slot_label": legacy_slot["slot_label"],
            "slot_ist": legacy_slot["slot_ist"],
            "active_slot_key": active_slot_key,
            "rolling_slot_key": rolling_slot["slot_key"],
            "rolling_slot_ist": rolling_slot["slot_ist"],
            "rolling_slot_date_ist": rolling_slot["slot_date_ist"],
            "rolling_24_7_active": rolling_24_7_active,
            "cycle_prepare_lead_minutes": cycle_lead_minutes,
            "is_prep_window": bool(rolling_slot.get("is_prep_window", False)),
            "eligible_workspace_count": eligible_workspace_count,
            "pending_slot_workspaces": pending_slot_workspaces,
            "slot_needs_trigger": slot_needs_trigger,
            "has_work": news_has_work,
        },
        "daily_reels": {
            "slot_date_ist": today_ist_str,
            "max_auto_reels_daily": max_auto_reels_daily,
            "max_auto_images_daily": max_auto_images_daily,
            "max_auto_posts_daily": max_auto_posts_daily,
            "published_today_ist": published_today_total,
            "reels_published_today_ist": reels_published_today,
            "images_published_today_ist": images_published_today,
            "cap_remaining": cap_remaining_min,
            "containers_to_prepare": containers_to_prepare,
            "slots_needing_prep": slots_needing_prep,
            "upcoming_cycle_slots_needing_prep": upcoming_cycle_slots_needing_prep,
            "rolling_24_7_active": rolling_24_7_active,
        },
    }

