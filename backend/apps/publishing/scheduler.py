"""
Scheduled Instagram publishing eligibility, job materialization, and read-only queue inspection.

Timezone contract:
- All database comparisons and timestamps are timezone-aware UTC.
- Asia/Kolkata (IST) strings are formatted strictly for display and audit logs.

Safety contract:
- Never creates live-authorized jobs unless DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True,
  and all workspace, approval, account, media, and image-rights checks pass.
- Queue inspection is strictly read-only and never leaks access tokens.
"""
from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError
from django.utils import timezone

from apps.automation.models import AutomationJob
from apps.instagram.client import (
    InstagramAPIError,
    count_published_images_today_ist,
    count_published_posts_today_ist,
    count_published_reels_today_ist,
    get_max_auto_images_daily,
    get_max_auto_posts_daily,
    get_max_auto_reels_daily,
    is_live_publish_env_allowed,
    preflight_scheduled_publish,
    validate_public_cloudinary_url,
    validate_publish_account,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.workspaces.models import Workspace

IST_TZ = ZoneInfo("Asia/Kolkata")


def is_scheduled_live_env_allowed() -> bool:
    """Scheduled automatic live publishing requires DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, and ENABLE_SCHEDULED_LIVE_PUBLISHING=True."""
    return is_live_publish_env_allowed() and bool(getattr(settings, "ENABLE_SCHEDULED_LIVE_PUBLISHING", False))


def to_utc_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    aware = dt if timezone.is_aware(dt) else timezone.make_aware(dt, dt_timezone.utc)
    return aware.astimezone(dt_timezone.utc).isoformat()


def format_ist(dt: datetime | None) -> str:
    if dt is None:
        return ""
    aware = dt if timezone.is_aware(dt) else timezone.make_aware(dt, dt_timezone.utc)
    return aware.astimezone(IST_TZ).strftime("%Y-%m-%d %H:%M:%S IST")


def _check_daily_quota_blockers(scheduled: ScheduledPost, *, now: datetime) -> list[str]:
    """Read-only daily IST quota check matching execute_scheduled_publish caps."""
    blockers: list[str] = []
    workspace = scheduled.workspace
    max_total = get_max_auto_posts_daily()
    total_today = count_published_posts_today_ist(workspace, now=now)
    if total_today >= max_total:
        blockers.append(
            f"Daily publishing cap reached ({total_today}/{max_total} posts published today IST)."
        )
        return blockers
    if scheduled.draft.post_type == ContentDraft.PostType.REEL:
        max_reels = get_max_auto_reels_daily()
        reels_today = count_published_reels_today_ist(workspace, now=now)
        if reels_today >= max_reels:
            blockers.append(
                f"Daily Reel publishing cap reached ({reels_today}/{max_reels} Reels published today IST)."
            )
    elif scheduled.draft.post_type == ContentDraft.PostType.IMAGE:
        max_images = get_max_auto_images_daily()
        imgs_today = count_published_images_today_ist(workspace, now=now)
        if imgs_today >= max_images:
            blockers.append(
                f"Daily image publishing cap reached ({imgs_today}/{max_images} images published today IST)."
            )
    return blockers


_PROMOTION_BLOCKED_PREFIX = "Live promotion blocked: "


def _can_promote_existing_dry_run_job(scheduled: ScheduledPost, existing_payload: dict[str, Any]) -> bool:
    """
    Determine whether an existing QUEUED dry-run publish_post job is eligible to be
    promoted to live once scheduled_for arrives.
    NEVER promotes explicitly requested dry-run jobs or ambiguous non-slot jobs.
    """
    if existing_payload.get("explicit_dry_run") is True:
        return False
    if str(existing_payload.get("trigger_source") or "").strip().lower() in {"manual", "dry_run_test"}:
        return False
    if existing_payload.get("dry_run") is False and existing_payload.get("live_publish_authorized") is True:
        return True
    if existing_payload.get("deferred_until_due") is True or existing_payload.get("was_deferred_slot") is True:
        return True
    # Safe recovery ONLY for unambiguous automated DailyReelSlot jobs created
    # before deferred_until_due tracking existed (or legacy jobs missing an explicit
    # boolean dry_run flag): must not be explicit_dry_run, must not come from
    # manual/dry_run_test triggers, workspace must opt into AUTOMATIC +
    # auto_approve_verified_content, and linked DailyReelSlot must be READY/CONTAINER_READY.
    if (
        existing_payload.get("explicit_dry_run") is not True
        and existing_payload.get("dry_run") is not False
        and existing_payload.get("live_publish_authorized") in (False, None)
        and scheduled.workspace.automation_mode == Workspace.AutomationMode.AUTOMATIC
        and bool(getattr(scheduled.workspace, "auto_approve_verified_content", False))
        and DailyReelSlot.objects.filter(
            scheduled_post=scheduled,
            status__in=[DailyReelSlot.Status.READY, DailyReelSlot.Status.CONTAINER_READY],
        ).exists()
    ):
        return True
    return False


def _record_promotion_state(
    job: AutomationJob,
    scheduled: ScheduledPost,
    *,
    blockers: list[str],
    is_due: bool,
    now_live: bool,
    check_now: datetime,
    explicit_dry_run: bool,
) -> list[str]:
    """
    Persist the actual live-promotion blocking reason on a due QUEUED publish_post job,
    its ScheduledPost, and its READY/CONTAINER_READY DailyReelSlot so blocked Reels are
    never silently queued with an empty error. Clears stale promotion-block messages once
    promoted to live without touching Meta/reconciliation errors.
    Returns extra changed_fields for `job`.
    """
    if explicit_dry_run or job.status != AutomationJob.Status.QUEUED:
        return []
    changed_job_fields: list[str] = []
    current_result = dict(job.result) if isinstance(job.result, dict) else {}

    if now_live:
        if job.last_error:
            job.last_error = ""
            changed_job_fields.append("last_error")
        if any(k in current_result for k in ("promotion_blockers", "promotion_blocked_at")):
            current_result.pop("promotion_blockers", None)
            current_result.pop("promotion_blocked_at", None)
            if current_result.get("error_class") == "auth_gate":
                current_result.pop("error_class", None)
            job.result = current_result
            changed_job_fields.append("result")
        if (scheduled.last_error or "").startswith(_PROMOTION_BLOCKED_PREFIX):
            scheduled.last_error = ""
            scheduled.save(update_fields=["last_error", "updated_at"])
        DailyReelSlot.objects.filter(
            scheduled_post=scheduled,
            status__in=[DailyReelSlot.Status.READY, DailyReelSlot.Status.CONTAINER_READY],
            skip_or_error_reason__startswith=_PROMOTION_BLOCKED_PREFIX,
        ).update(skip_or_error_reason="", updated_at=check_now)
        return changed_job_fields

    if not is_due or not blockers:
        return []

    block_msg = f"{_PROMOTION_BLOCKED_PREFIX}{'; '.join(blockers)}"
    new_last_err = block_msg[:1000]
    if job.last_error != new_last_err:
        job.last_error = new_last_err
        changed_job_fields.append("last_error")
    next_blockers = [str(b) for b in blockers]
    if current_result.get("promotion_blockers") != next_blockers or current_result.get("error_class") != "auth_gate":
        current_result["promotion_blockers"] = next_blockers
        current_result["promotion_blocked_at"] = to_utc_iso(check_now)
        current_result["error_class"] = "auth_gate"
        job.result = current_result
        changed_job_fields.append("result")
    if not scheduled.last_error or scheduled.last_error.startswith(_PROMOTION_BLOCKED_PREFIX):
        if scheduled.last_error != new_last_err:
            scheduled.last_error = new_last_err
            scheduled.save(update_fields=["last_error", "updated_at"])
    slot_err = block_msg[:500]
    for sl in DailyReelSlot.objects.filter(
        scheduled_post=scheduled,
        status__in=[DailyReelSlot.Status.READY, DailyReelSlot.Status.CONTAINER_READY],
    ):
        cur_reason = sl.skip_or_error_reason or ""
        if (not cur_reason or cur_reason.startswith(_PROMOTION_BLOCKED_PREFIX)) and cur_reason != slot_err:
            sl.skip_or_error_reason = slot_err
            sl.save(update_fields=["skip_or_error_reason", "updated_at"])
    return changed_job_fields


def _compute_job_payload(
    scheduled: ScheduledPost,
    *,
    now: datetime,
    allow_scheduled_live: bool,
    explicit_dry_run: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    """
    Determine safe publish_post job payload strictly from current backend state, env gates,
    editorial approval, image rights, rolling 24/7 safeguards, reconciliation, and daily quotas.
    Returns (payload_dict, blockers_list).
    """
    effective_allow_live = bool(allow_scheduled_live and not explicit_dry_run)
    preflight = preflight_scheduled_publish(
        scheduled,
        payload_dry_run=False if effective_allow_live else True,
        live_publish_authorized=effective_allow_live,
        require_explicit_approval=False,
        check_schedule_time=True,
        now=now,
    )
    blockers = list(preflight.get("blockers") or [])
    if effective_allow_live:
        blockers.extend(_check_daily_quota_blockers(scheduled, now=now))
    can_live = bool(effective_allow_live and preflight.get("ready_for_live_publish") and not blockers)
    payload: dict[str, Any] = {
        "scheduled_post_id": str(scheduled.id),
        "dry_run": not can_live,
        "live_publish_authorized": can_live,
        "scheduled_for": to_utc_iso(scheduled.scheduled_for),
    }
    if explicit_dry_run:
        payload["explicit_dry_run"] = True
        payload["deferred_until_due"] = False
    return payload, blockers


def ensure_publish_job_for_scheduled_post(
    scheduled: ScheduledPost,
    *,
    now: datetime | None = None,
    sync_existing: bool = True,
    explicit_dry_run: bool = False,
    allow_reopen: bool = False,
) -> tuple[AutomationJob | None, bool, list[str]]:
    """
    Idempotently create (or safely sync/promote when still QUEUED) the publish_post
    AutomationJob for a ScheduledPost using idempotency_key=f'pub:{scheduled.id}'.

    Never blindly flips explicitly requested dry-run jobs to live.
    Returns (job, created, blockers).
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    else:
        check_now = check_now.astimezone(dt_timezone.utc)

    if scheduled.status != ContentDraft.Status.SCHEDULED:
        return None, False, [f"Scheduled post status is '{scheduled.status}'."]
    if PublishedPost.objects.filter(draft=scheduled.draft).exists():
        return None, False, ["Draft has already been published."]
    if scheduled.reconciliation_required:
        return None, False, ["Previous publish attempt requires reconciliation before scheduling a job."]

    run_after = scheduled.scheduled_for
    if run_after is None:
        return None, False, ["Scheduled post is missing scheduled_for timestamp."]
    if not timezone.is_aware(run_after):
        run_after = timezone.make_aware(run_after, dt_timezone.utc)
    else:
        run_after = run_after.astimezone(dt_timezone.utc)

    idem_key = f"pub:{scheduled.id}"
    existing = AutomationJob.objects.filter(idempotency_key=idem_key).first()
    existing_payload = dict(existing.payload or {}) if existing else {}

    # Preserve explicitly requested dry-run jobs unconditionally.
    if existing and existing_payload.get("explicit_dry_run") is True:
        return existing, False, ["Explicitly requested dry-run job; automatic live promotion skipped."]
    if (
        existing
        and not explicit_dry_run
        and existing_payload.get("dry_run", True) is not False
        and not (allow_reopen and existing.status in {AutomationJob.Status.FAILED, AutomationJob.Status.CANCELLED})
    ):
        if not _can_promote_existing_dry_run_job(scheduled, existing_payload):
            refuse_reason = "Existing dry-run job is not marked as deferred automated slot; refusing blind promotion."
            if sync_existing and existing.status == AutomationJob.Status.QUEUED and run_after <= check_now:
                extra_fields = _record_promotion_state(
                    existing,
                    scheduled,
                    blockers=[refuse_reason],
                    is_due=True,
                    now_live=False,
                    check_now=check_now,
                    explicit_dry_run=False,
                )
                if extra_fields:
                    extra_fields.append("updated_at")
                    existing.save(update_fields=extra_fields)
            return existing, False, [refuse_reason]

    env_live = is_scheduled_live_env_allowed()
    is_due = run_after <= check_now
    allow_live_now = bool(env_live and is_due and not explicit_dry_run)
    payload, blockers = _compute_job_payload(
        scheduled,
        now=check_now,
        allow_scheduled_live=allow_live_now,
        explicit_dry_run=explicit_dry_run,
    )
    # Preserve deferred-slot provenance so a temporarily blocked due slot never forgets
    # it originated from an automated DailyReelSlot rather than a manual dry-run.
    was_deferred = bool(
        not explicit_dry_run
        and (
            existing_payload.get("deferred_until_due") is True
            or existing_payload.get("was_deferred_slot") is True
        )
    )
    # If scheduled in the future, defer live authorization until scheduled_for arrives.
    if not is_due and not explicit_dry_run:
        payload["dry_run"] = True
        payload["live_publish_authorized"] = False
        payload["deferred_until_due"] = bool(env_live)
        payload["explicit_dry_run"] = False
        if env_live or was_deferred:
            payload["was_deferred_slot"] = True
    elif not explicit_dry_run:
        payload["deferred_until_due"] = False
        payload["explicit_dry_run"] = False
        if was_deferred:
            payload["was_deferred_slot"] = True

    if existing:
        if sync_existing and existing.status == AutomationJob.Status.QUEUED:
            was_dry = bool(existing_payload.get("dry_run", True)) or not bool(
                existing_payload.get("live_publish_authorized", False)
            )
            now_live = payload.get("dry_run") is False and payload.get("live_publish_authorized") is True
            if was_dry and now_live:
                payload["promoted_to_live_at"] = to_utc_iso(check_now)
            elif existing_payload.get("promoted_to_live_at") and now_live:
                payload["promoted_to_live_at"] = existing_payload["promoted_to_live_at"]

            changed_fields: list[str] = []
            if existing.run_after != run_after:
                existing.run_after = run_after
                changed_fields.append("run_after")
            if existing.payload != payload:
                existing.payload = payload
                changed_fields.append("payload")
            changed_fields.extend(
                _record_promotion_state(
                    existing,
                    scheduled,
                    blockers=blockers,
                    is_due=is_due,
                    now_live=now_live,
                    check_now=check_now,
                    explicit_dry_run=explicit_dry_run,
                )
            )
            if changed_fields:
                changed_fields.append("updated_at")
                existing.save(update_fields=changed_fields)
        elif allow_reopen and existing.status in {AutomationJob.Status.FAILED, AutomationJob.Status.CANCELLED}:
            # Re-open a FAILED/CANCELLED job ONLY on explicit authorized retry()
            # and always rewrite payload with explicit boolean dry_run / live_publish_authorized
            # so stale or missing dry_run flags never cause permanent dry_run failures.
            existing.status = AutomationJob.Status.QUEUED
            existing.attempts = 0
            existing.run_after = run_after
            existing.last_error = ""
            existing.worker_id = ""
            existing.lease_expires_at = None
            existing.payload = payload
            existing.save(
                update_fields=[
                    "status",
                    "attempts",
                    "run_after",
                    "last_error",
                    "worker_id",
                    "lease_expires_at",
                    "payload",
                    "updated_at",
                ]
            )
        return existing, False, blockers

    try:
        job = AutomationJob.objects.create(
            workspace=scheduled.workspace,
            job_type=AutomationJob.JobType.PUBLISH_POST,
            payload=payload,
            idempotency_key=idem_key,
            status=AutomationJob.Status.QUEUED,
            priority=4,
            run_after=run_after,
        )
        now_live_created = payload.get("dry_run") is False and payload.get("live_publish_authorized") is True
        extra_created_fields = _record_promotion_state(
            job,
            scheduled,
            blockers=blockers,
            is_due=is_due,
            now_live=now_live_created,
            check_now=check_now,
            explicit_dry_run=explicit_dry_run,
        )
        if extra_created_fields:
            extra_created_fields.append("updated_at")
            job.save(update_fields=extra_created_fields)
        return job, True, blockers
    except IntegrityError:
        job = AutomationJob.objects.filter(idempotency_key=idem_key).first()
        return job, False, blockers


def skip_stale_missed_cycles(
    due_posts: list[ScheduledPost],
    *,
    now: datetime,
    max_missed_cycles_default: int = 1,
) -> tuple[list[ScheduledPost], list[tuple[ScheduledPost, str]]]:
    """
    Filter due ScheduledPost rows so multiple missed automated DailyReelSlot cycles
    are never published at once. Keeps only the newest `max_missed_cycles_per_tick`
    cycle(s) per workspace (default 1) and cancels older stale missed cycle slots,
    schedules, and queued publish_post jobs.

    Manually scheduled posts (not linked to a DailyReelSlot) are always preserved.
    Returns (eligible_posts, skipped_entries).
    """
    if not due_posts:
        return [], []

    check_now = now if timezone.is_aware(now) else timezone.make_aware(now, dt_timezone.utc)
    check_now = check_now.astimezone(dt_timezone.utc)

    slot_by_sched_id: dict[Any, DailyReelSlot] = {
        sl.scheduled_post_id: sl
        for sl in DailyReelSlot.objects.filter(scheduled_post_id__in=[s.id for s in due_posts])
    }
    if not slot_by_sched_id:
        return list(due_posts), []

    ws_cycles: dict[Any, list[tuple[Any, int]]] = {}
    for sched in due_posts:
        sl = slot_by_sched_id.get(sched.id)
        if not sl:
            continue
        key = (sl.slot_date_ist, sl.cycle_index)
        bucket = ws_cycles.setdefault(sched.workspace_id, [])
        if key not in bucket:
            bucket.append(key)

    allowed_cycles_by_ws: dict[Any, set[tuple[Any, int]]] = {}
    for ws_id, keys in ws_cycles.items():
        keys.sort(reverse=True)
        ws_obj = next((s.workspace for s in due_posts if s.workspace_id == ws_id), None)
        ws_cap = int(getattr(ws_obj, "max_missed_cycles_per_tick", max_missed_cycles_default) or max_missed_cycles_default)
        cap = max(1, min(ws_cap, 2))
        allowed_cycles_by_ws[ws_id] = set(keys[:cap])

    eligible: list[ScheduledPost] = []
    skipped: list[tuple[ScheduledPost, str]] = []
    stale_reason = "Skipped stale missed cycle to prevent publishing multiple missed batches at once."
    for sched in due_posts:
        sl = slot_by_sched_id.get(sched.id)
        if sl is not None:
            key = (sl.slot_date_ist, sl.cycle_index)
            if key not in allowed_cycles_by_ws.get(sched.workspace_id, set()):
                sl.status = DailyReelSlot.Status.SKIPPED
                sl.skip_or_error_reason = stale_reason
                sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])
                sched.status = ContentDraft.Status.CANCELLED
                sched.last_error = stale_reason
                sched.save(update_fields=["status", "last_error", "updated_at"])
                AutomationJob.objects.filter(
                    idempotency_key=f"pub:{sched.id}",
                    status=AutomationJob.Status.QUEUED,
                ).update(
                    status=AutomationJob.Status.CANCELLED,
                    last_error=stale_reason[:1000],
                    updated_at=check_now,
                )
                skipped.append((sched, stale_reason))
                continue
        eligible.append(sched)
    return eligible, skipped


def sync_due_scheduled_publish_jobs(*, now: datetime | None = None, limit: int = 100, only_scheduled_id: str | None = None) -> dict[str, int]:
    """
    Materialize and safely promote publish_post AutomationJobs for due ScheduledPost records.
    Skips stale missed automated cycles (keeping only the newest eligible cycle per workspace)
    so older missed slots are never automatically republished or starve the current cycle.
    Never creates or promotes live jobs unless all backend env, eligibility, editorial approval,
    image rights, rolling 24/7 safeguard, reconciliation, and daily quota gates pass.
    Never publishes before scheduled_for (UTC). Never flips explicit dry-run jobs.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    else:
        check_now = check_now.astimezone(dt_timezone.utc)

    qs = (
        ScheduledPost.objects.select_related("workspace", "draft", "instagram_account")
        .prefetch_related("draft__media_assets", "draft__articles")
        .filter(status=ContentDraft.Status.SCHEDULED, scheduled_for__lte=check_now)
        .order_by("scheduled_for")
    )
    if only_scheduled_id:
        qs = qs.filter(id=only_scheduled_id)
    due_posts = list(qs[: max(1, limit)])

    skipped_stale_count = 0
    if not only_scheduled_id and due_posts:
        max_missed_default = max(1, min(2, int(getattr(settings, "MAX_MISSED_CYCLES_PER_TICK", 1) or 1)))
        due_posts, skipped_stale = skip_stale_missed_cycles(
            due_posts,
            now=check_now,
            max_missed_cycles_default=max_missed_default,
        )
        skipped_stale_count = len(skipped_stale)

    stats = {
        "due_checked": len(due_posts),
        "jobs_created": 0,
        "jobs_promoted": 0,
        "jobs_live_ready": 0,
        "jobs_blocked": 0,
        "skipped_stale_cycles": skipped_stale_count,
    }
    for sched in due_posts:
        prev_job = AutomationJob.objects.filter(idempotency_key=f"pub:{sched.id}").first()
        prev_was_dry = bool(
            prev_job
            and (
                (prev_job.payload or {}).get("dry_run", True) is not False
                or (prev_job.payload or {}).get("live_publish_authorized") is not True
            )
        )
        job, created, blockers = ensure_publish_job_for_scheduled_post(sched, now=check_now, sync_existing=True)
        if created:
            stats["jobs_created"] += 1
        is_live_now = bool(
            job
            and (job.payload or {}).get("live_publish_authorized") is True
            and (job.payload or {}).get("dry_run") is False
        )
        if is_live_now:
            stats["jobs_live_ready"] += 1
            if prev_was_dry:
                stats["jobs_promoted"] += 1
        elif blockers:
            stats["jobs_blocked"] += 1
    return stats


def inspect_publish_queue(
    *,
    now: datetime | None = None,
    limit: int = 50,
    only_scheduled_id: str | None = None,
) -> dict[str, Any]:
    """
    Strictly read-only inspection of scheduled posts and queued publish jobs.
    Never claims, leases, mutates, or completes jobs. Never leaks access tokens.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    else:
        check_now = check_now.astimezone(dt_timezone.utc)

    env_dry_run = bool(getattr(settings, "DRY_RUN", True))
    allow_live_env = bool(getattr(settings, "ALLOW_LIVE_PUBLISHING", False))
    allow_sched_live_env = bool(getattr(settings, "ENABLE_SCHEDULED_LIVE_PUBLISHING", False))
    env_ready_for_sched_live = is_scheduled_live_env_allowed()

    sched_qs = (
        ScheduledPost.objects.select_related("workspace", "draft", "instagram_account")
        .prefetch_related("draft__media_assets", "draft__articles", "draft__published_records")
        .filter(status__in=[ContentDraft.Status.SCHEDULED, ContentDraft.Status.PROCESSING, ContentDraft.Status.FAILED])
        .order_by("scheduled_for")
    )
    if only_scheduled_id:
        sched_qs = sched_qs.filter(id=only_scheduled_id)
    scheduled_posts = list(sched_qs[: max(1, limit)])

    # Map existing publish_post jobs by scheduled_post_id (read-only)
    jobs_by_sched: dict[str, AutomationJob] = {}
    for job in AutomationJob.objects.filter(
        job_type=AutomationJob.JobType.PUBLISH_POST,
        status__in=[AutomationJob.Status.QUEUED, AutomationJob.Status.LEASED],
    ).order_by("priority", "run_after"):
        sid = str((job.payload or {}).get("scheduled_post_id") or "").strip()
        if sid and sid not in jobs_by_sched:
            jobs_by_sched[sid] = job

    items: list[dict[str, Any]] = []
    due_count = 0
    eligible_count = 0
    future_count = 0
    blocked_count = 0

    for sched in scheduled_posts:
        sid = str(sched.id)
        job = jobs_by_sched.get(sid)
        is_due = bool(sched.scheduled_for and sched.scheduled_for <= check_now)
        if is_due:
            due_count += 1
        else:
            future_count += 1

        preflight = preflight_scheduled_publish(
            sched,
            payload_dry_run=False if env_ready_for_sched_live else True,
            live_publish_authorized=env_ready_for_sched_live,
            require_explicit_approval=False,
            check_schedule_time=True,
            now=check_now,
        )
        blockers = list(preflight.get("blockers") or [])
        # Also report readiness blockers ignoring env flags so dry-run inspection reveals real post issues
        content_issues: list[str] = []
        if not is_due:
            content_issues.append(f"Scheduled for future ({format_ist(sched.scheduled_for)}).")
        if sched.status != ContentDraft.Status.SCHEDULED:
            content_issues.append(f"Status is '{sched.status}'.")
        if sched.reconciliation_required:
            content_issues.append("Reconciliation required before retry.")
        if sched.workspace.automation_paused:
            content_issues.append("Workspace automation is paused.")
        if sched.draft.status in {ContentDraft.Status.CANCELLED, ContentDraft.Status.DRAFT}:
            content_issues.append(f"Draft status is '{sched.draft.status}'.")
        content_issues.extend(validate_publish_account(sched.instagram_account, sched.workspace, now=check_now))
        assets = list(sched.draft.media_assets.all())
        if not assets:
            content_issues.append("No attached media asset.")
        else:
            try:
                validate_public_cloudinary_url(assets[0].url)
            except InstagramAPIError as exc:
                content_issues.append(str(exc))

        for b in blockers:
            if b not in content_issues and "DRY_RUN" not in b and "ALLOW_LIVE_PUBLISHING" not in b and "live_publish_authorized" not in b:
                content_issues.append(b)

        job_payload = dict(job.payload or {}) if job else {}
        is_explicit_dry = bool(job_payload.get("explicit_dry_run") is True)
        is_deferred = bool(job_payload.get("deferred_until_due") is True)
        if is_due and env_ready_for_sched_live:
            for qb in _check_daily_quota_blockers(sched, now=check_now):
                if qb not in content_issues:
                    content_issues.append(qb)
        if is_explicit_dry and "Explicitly requested dry-run job." not in content_issues:
            content_issues.append("Explicitly requested dry-run job.")

        is_eligible = bool(is_due and not content_issues and sched.status == ContentDraft.Status.SCHEDULED)
        job_is_dry = bool(job_payload.get("dry_run", True)) if job else True
        job_is_live_auth = bool(job_payload.get("live_publish_authorized", False)) if job else False
        can_promote_existing = bool(
            job is not None
            and job.status == AutomationJob.Status.QUEUED
            and (job_is_dry or not job_is_live_auth)
            and _can_promote_existing_dry_run_job(sched, job_payload)
        )
        needs_live_promotion = bool(
            is_eligible
            and env_ready_for_sched_live
            and can_promote_existing
        )
        if (
            is_eligible
            and env_ready_for_sched_live
            and job is not None
            and job.status == AutomationJob.Status.QUEUED
            and (job_is_dry or not job_is_live_auth)
            and not is_explicit_dry
            and not can_promote_existing
        ):
            refuse_msg = "Existing dry-run job is not marked as deferred automated slot; refusing blind promotion."
            if refuse_msg not in content_issues:
                content_issues.append(refuse_msg)
        if is_eligible:
            eligible_count += 1
        elif is_due:
            blocked_count += 1

        pub_rec = next(iter(sched.draft.published_records.all()), None)
        job_result = job.result if (job and isinstance(job.result, dict)) else {}
        promotion_blockers = list(job_result.get("promotion_blockers") or []) if job_result else []
        if not promotion_blockers and content_issues and is_due:
            promotion_blockers = list(content_issues)
        items.append(
            {
                "scheduled_post_id": sid,
                "job_id": str(job.id) if job else None,
                "job_status": job.status if job else "not_enqueued",
                "draft_id": str(sched.draft_id),
                "draft_title": sched.draft.title[:120],
                "post_type": sched.draft.post_type,
                "account_username": sched.instagram_account.username,
                "workspace_mode": sched.workspace.automation_mode,
                "status": sched.status,
                "scheduled_for": to_utc_iso(sched.scheduled_for),
                "scheduled_for_ist": format_ist(sched.scheduled_for),
                "due": is_due,
                "eligible_for_live": is_eligible and env_ready_for_sched_live,
                "content_ready": is_eligible,
                "dry_run": job_is_dry,
                "live_publish_authorized": job_is_live_auth,
                "explicit_dry_run": is_explicit_dry,
                "deferred_until_due": is_deferred,
                "needs_live_promotion": needs_live_promotion,
                "reconciliation_required": bool(sched.reconciliation_required),
                "ig_container_id": sched.ig_container_id or "",
                "last_error": (job.last_error if job else "") or sched.last_error or "",
                "promotion_blockers": promotion_blockers,
                "skip_reason": "; ".join(content_issues) if content_issues else ("" if env_ready_for_sched_live else "Environment live publishing gates are disabled."),
                "permalink": pub_rec.permalink if pub_rec else "",
            }
        )

    return {
        "checked_at": to_utc_iso(check_now),
        "checked_at_ist": format_ist(check_now),
        "env_dry_run": env_dry_run,
        "allow_live_publishing_env": allow_live_env,
        "enable_scheduled_live_publishing_env": allow_sched_live_env,
        "scheduled_live_ready": env_ready_for_sched_live,
        "max_publish_per_run": int(getattr(settings, "MAX_PUBLISH_PER_RUN", 2)),
        "counts": {
            "total": len(items),
            "due": due_count,
            "future": future_count,
            "content_ready": eligible_count,
            "blocked": blocked_count,
        },
        "items": items,
    }
