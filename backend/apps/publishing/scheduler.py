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
    is_live_publish_env_allowed,
    preflight_scheduled_publish,
    validate_public_cloudinary_url,
    validate_publish_account,
)
from apps.publishing.models import ContentDraft, PublishedPost, ScheduledPost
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


def _compute_job_payload(scheduled: ScheduledPost, *, now: datetime, allow_scheduled_live: bool) -> tuple[dict[str, Any], list[str]]:
    """
    Determine safe publish_post job payload strictly from current backend state & env gates.
    Returns (payload_dict, blockers_list).
    """
    preflight = preflight_scheduled_publish(
        scheduled,
        payload_dry_run=False if allow_scheduled_live else True,
        live_publish_authorized=allow_scheduled_live,
        require_explicit_approval=False,
        check_schedule_time=True,
        now=now,
    )
    blockers = list(preflight.get("blockers") or [])
    can_live = bool(allow_scheduled_live and preflight.get("ready_for_live_publish") and not blockers)
    payload = {
        "scheduled_post_id": str(scheduled.id),
        "dry_run": not can_live,
        "live_publish_authorized": can_live,
        "scheduled_for": to_utc_iso(scheduled.scheduled_for),
    }
    return payload, blockers


def ensure_publish_job_for_scheduled_post(
    scheduled: ScheduledPost,
    *,
    now: datetime | None = None,
    sync_existing: bool = True,
) -> tuple[AutomationJob | None, bool, list[str]]:
    """
    Idempotently create (or safely sync when still QUEUED) the publish_post AutomationJob
    for a ScheduledPost using idempotency_key=f'pub:{scheduled.id}'.

    Returns (job, created, blockers).
    """
    check_now = now or timezone.now()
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

    # Evaluate eligibility only when due OR keep dry_run safe until due evaluation
    env_live = is_scheduled_live_env_allowed()
    is_due = run_after <= check_now
    allow_live_now = bool(env_live and is_due)
    payload, blockers = _compute_job_payload(scheduled, now=check_now, allow_scheduled_live=allow_live_now)
    # If scheduled in the future, do not set live_publish_authorized=true prematurely
    if not is_due:
        payload["dry_run"] = True
        payload["live_publish_authorized"] = False

    idem_key = f"pub:{scheduled.id}"
    existing = AutomationJob.objects.filter(idempotency_key=idem_key).first()
    if existing:
        if sync_existing and existing.status == AutomationJob.Status.QUEUED:
            changed_fields: list[str] = []
            if existing.run_after != run_after:
                existing.run_after = run_after
                changed_fields.append("run_after")
            if existing.payload != payload:
                existing.payload = payload
                changed_fields.append("payload")
            if changed_fields:
                changed_fields.append("updated_at")
                existing.save(update_fields=changed_fields)
        elif sync_existing and existing.status == AutomationJob.Status.CANCELLED:
            # Re-open a cancelled job ONLY when retrying a failed post via retry()
            pass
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
        return job, True, blockers
    except IntegrityError:
        job = AutomationJob.objects.filter(idempotency_key=idem_key).first()
        return job, False, blockers


def sync_due_scheduled_publish_jobs(*, now: datetime | None = None, limit: int = 25, only_scheduled_id: str | None = None) -> dict[str, int]:
    """
    Materialize and refresh publish_post AutomationJobs for due ScheduledPost records.
    Never creates or promotes live jobs unless all backend env & eligibility gates pass.
    Never publishes before scheduled_for (UTC).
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

    stats = {"due_checked": len(due_posts), "jobs_created": 0, "jobs_live_ready": 0, "jobs_blocked": 0}
    for sched in due_posts:
        job, created, blockers = ensure_publish_job_for_scheduled_post(sched, now=check_now, sync_existing=True)
        if created:
            stats["jobs_created"] += 1
        if job and (job.payload or {}).get("live_publish_authorized") is True and (job.payload or {}).get("dry_run") is False:
            stats["jobs_live_ready"] += 1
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

        is_eligible = bool(is_due and not content_issues and sched.status == ContentDraft.Status.SCHEDULED)
        if is_eligible:
            eligible_count += 1
        elif is_due:
            blocked_count += 1

        pub_rec = next(iter(sched.draft.published_records.all()), None)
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
                "dry_run": bool((job.payload or {}).get("dry_run", True)) if job else True,
                "live_publish_authorized": bool((job.payload or {}).get("live_publish_authorized", False)) if job else False,
                "reconciliation_required": bool(sched.reconciliation_required),
                "ig_container_id": sched.ig_container_id or "",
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
