"""
Workflow validation and PostgreSQL transaction-locked job queue service.
Uses SELECT ... FOR UPDATE SKIP LOCKED on PostgreSQL to prevent duplicate worker claims.
"""
from __future__ import annotations

from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from apps.automation.models import AutomationJob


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
                            job.status = AutomationJob.Status.CANCELLED
                            job.last_error = "Scheduled post was cancelled."
                            job.save(update_fields=["status", "last_error", "updated_at"])
                            continue
                        if sched.status == ContentDraft.Status.PUBLISHED or PublishedPost.objects.filter(draft_id=sched.draft_id).exists():
                            job.status = AutomationJob.Status.COMPLETED
                            job.last_error = ""
                            job.save(update_fields=["status", "last_error", "updated_at"])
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
