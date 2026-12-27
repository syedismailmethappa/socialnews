"""
Regression tests for the strictly read-only queue-readiness endpoint used by the
external Cloudflare scheduler (ismanews-scheduler):
- Requires valid WORKER_SERVICE_TOKEN via IsInternalWorker
- Never creates, claims, leases, mutates, or deletes any database rows
- Correctly reports queued, stale-leased, and active-leased job counts
- Correctly reports due vs future publishing status and scheduled_live_ready
- Correctly computes twice-daily IST news slot readiness and honors
  AUTOMATION_ENABLED, paused/manual workspaces, enabled NewsSource, and allowlist
- Rejects invalid workspace_ids UUIDs with HTTP 400
- Never exposes tokens or secrets in responses

Run in Django test environment with isolated test DB:
  pytest backend/tests/test_queue_readiness.py -v
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.automation.services import get_queue_readiness, resolve_ist_schedule_slot
from apps.instagram.models import InstagramAccount
from apps.publishing.models import ContentDraft, MediaAsset, ScheduledPost
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-queue-readiness-secret"


def _make_workspace(
    name: str,
    *,
    automation_mode: str = Workspace.AutomationMode.AUTOMATIC,
    automation_paused: bool = False,
    with_enabled_source: bool = True,
) -> tuple[User, Workspace]:
    owner = User.objects.create_user(
        email=f"qr-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name=name,
        owner=owner,
        automation_mode=automation_mode,
        automation_paused=automation_paused,
        preferred_languages=["ta"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    if with_enabled_source:
        NewsSource.objects.create(
            workspace=ws,
            name=f"{name} RSS",
            url=f"https://example.org/{uuid.uuid4().hex[:8]}/rss.xml",
            source_type=NewsSource.SourceType.RSS,
            enabled=True,
            language="ta",
        )
    return owner, ws


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN, AUTOMATION_ENABLED=True, DRY_RUN=True)
def test_queue_readiness_requires_valid_worker_token():
    client = APIClient()

    r_missing = client.get("/api/v1/automation/internal/queue-readiness/")
    assert r_missing.status_code in (401, 403)

    r_wrong = client.get(
        "/api/v1/automation/internal/queue-readiness/",
        HTTP_AUTHORIZATION="Bearer wrong-token",
    )
    assert r_wrong.status_code in (401, 403)

    with override_settings(WORKER_SERVICE_TOKEN=""):
        r_empty = client.get(
            "/api/v1/automation/internal/queue-readiness/",
            HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
        )
        assert r_empty.status_code in (401, 403)

    r_ok = client.get(
        "/api/v1/automation/internal/queue-readiness/",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert r_ok.status_code == 200, r_ok.data
    assert WORKER_TOKEN not in json.dumps(r_ok.data)
    assert "publishing" in r_ok.data
    assert "video" in r_ok.data
    assert "image" in r_ok.data
    assert "news" in r_ok.data


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN, AUTOMATION_ENABLED=True, DRY_RUN=True)
def test_queue_readiness_invalid_workspace_uuid_returns_400():
    client = APIClient()
    resp = client.get(
        "/api/v1/automation/internal/queue-readiness/?workspace_ids=not-a-uuid",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert resp.status_code == 400


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    DRY_RUN=True,
    ALLOW_LIVE_PUBLISHING=False,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=False,
)
def test_queue_readiness_is_strictly_non_mutating_and_counts_jobs():
    owner, ws = _make_workspace("Readiness WS")
    now = timezone.now()

    # Queued ready video job
    video_job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        idempotency_key=f"vid-q-{uuid.uuid4().hex}",
        status=AutomationJob.Status.QUEUED,
        run_after=now - timedelta(minutes=2),
        attempts=0,
        max_attempts=3,
    )
    # Stale leased video job (retryable)
    AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        idempotency_key=f"vid-stale-{uuid.uuid4().hex}",
        status=AutomationJob.Status.LEASED,
        run_after=now - timedelta(minutes=10),
        lease_expires_at=now - timedelta(minutes=1),
        attempts=1,
        max_attempts=3,
    )
    # Actively leased video job (must NOT trigger duplicate dispatch)
    AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        idempotency_key=f"vid-active-{uuid.uuid4().hex}",
        status=AutomationJob.Status.LEASED,
        run_after=now - timedelta(minutes=5),
        lease_expires_at=now + timedelta(minutes=5),
        attempts=1,
        max_attempts=3,
    )
    # Queued image job
    AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_IMAGE,
        idempotency_key=f"img-q-{uuid.uuid4().hex}",
        status=AutomationJob.Status.QUEUED,
        run_after=now - timedelta(minutes=1),
        attempts=0,
        max_attempts=3,
    )

    jobs_before = AutomationJob.objects.count()
    sched_before = ScheduledPost.objects.count()

    client = APIClient()
    resp = client.get(
        "/api/v1/automation/internal/queue-readiness/",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert resp.status_code == 200, resp.data
    data = resp.data

    # Zero database mutations
    assert AutomationJob.objects.count() == jobs_before
    assert ScheduledPost.objects.count() == sched_before
    video_job.refresh_from_db()
    assert video_job.status == AutomationJob.Status.QUEUED
    assert video_job.attempts == 0

    assert data["video"]["queued_ready"] == 1
    assert data["video"]["stale_leased"] == 1
    assert data["video"]["active_leased"] == 1
    assert data["video"]["has_work"] is True

    assert data["image"]["queued_ready"] == 1
    assert data["image"]["has_work"] is True

    assert data["scheduled_live_ready"] is False
    assert data["publishing"]["has_due_work"] is False
    assert data["publishing"]["has_live_work"] is False


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    DRY_RUN=True,
)
def test_queue_readiness_news_slot_eligibility_and_allowlist():
    _, eligible_ws = _make_workspace("Eligible WS")
    _make_workspace("Paused WS", automation_paused=True)
    _make_workspace("Manual WS", automation_mode=Workspace.AutomationMode.MANUAL)
    _make_workspace("NoSource WS", with_enabled_source=False)
    _, allowlist_excluded_ws = _make_workspace("Other WS")

    check_time = datetime(2026, 12, 27, 0, 35, 0, tzinfo=dt_timezone.utc)  # 06:05 AM IST
    slot = resolve_ist_schedule_slot(check_time)

    # Without allowlist: only eligible_ws + allowlist_excluded_ws count (paused, manual, no-source skipped)
    r_all = get_queue_readiness(now=check_time)
    assert r_all["news"]["slot_key"] == slot["slot_key"]
    assert r_all["news"]["eligible_workspace_count"] == 2
    assert r_all["news"]["pending_slot_workspaces"] == 2
    assert r_all["news"]["slot_needs_trigger"] is True
    assert r_all["news"]["has_work"] is True

    # With AUTOMATION_WORKSPACE_IDS allowlist restricted to eligible_ws
    with override_settings(AUTOMATION_WORKSPACE_IDS=[str(eligible_ws.id)]):
        r_filtered = get_queue_readiness(now=check_time)
        assert r_filtered["news"]["eligible_workspace_count"] == 1
        assert r_filtered["news"]["pending_slot_workspaces"] == 1

        # Once the slot job exists, slot_needs_trigger flips to False (no duplicate dispatch)
        AutomationJob.objects.create(
            workspace=eligible_ws,
            job_type=AutomationJob.JobType.COLLECT_NEWS,
            idempotency_key=f"daily_cycle:{eligible_ws.id}:sched:{slot['slot_key']}",
            status=AutomationJob.Status.COMPLETED,
            run_after=check_time,
        )
        r_done = get_queue_readiness(now=check_time)
        assert r_done["news"]["pending_slot_workspaces"] == 0
        assert r_done["news"]["slot_needs_trigger"] is False
        assert r_done["news"]["has_work"] is False

    # When AUTOMATION_ENABLED is False, slot_needs_trigger is always False
    with override_settings(AUTOMATION_ENABLED=False):
        r_disabled = get_queue_readiness(now=check_time)
        assert r_disabled["automation_enabled"] is False
        assert r_disabled["news"]["slot_needs_trigger"] is False
        assert r_disabled["news"]["has_work"] is False

    # Ensure excluded workspace was not mutated
    assert not AutomationJob.objects.filter(workspace=allowlist_excluded_ws).exists()


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=False,
)
def test_queue_readiness_requires_both_live_publish_flags_for_scheduled_live_ready():
    now = timezone.now()
    r_missing_sched = get_queue_readiness(now=now)
    assert r_missing_sched["allow_live_publishing"] is True
    assert r_missing_sched["enable_scheduled_live_publishing"] is False
    assert r_missing_sched["scheduled_live_ready"] is False

    with override_settings(ENABLE_SCHEDULED_LIVE_PUBLISHING=True):
        r_both = get_queue_readiness(now=now)
        assert r_both["scheduled_live_ready"] is True


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    AUTOMATION_ENABLED=False,
)
def test_queue_readiness_detects_due_scheduled_post_without_creating_job():
    owner, ws = _make_workspace("Pub WS", with_enabled_source=False)
    raw_token = "EAABsbCS1iHgBA999888777TESTSYSTEMUSERTOKEN123456"
    account = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id="17841400000000001",
        username="ismanews_test",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    account.set_access_token(raw_token)
    account.save(update_fields=["encrypted_access_token", "updated_at"])

    asset = MediaAsset.objects.create(
        workspace=ws,
        title="Due Test Image",
        asset_type=MediaAsset.AssetType.IMAGE,
        url="https://res.cloudinary.com/demo/image/upload/v1/sample.jpg",
        storage_provider="cloudinary",
        mime_type="image/jpeg",
        license_name="CC BY 4.0 - Editorial Licensed",
    )
    draft = ContentDraft.objects.create(
        workspace=ws,
        title="Due Test Post",
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        caption="Caption",
        hashtags=["#ISMANews"],
        status=ContentDraft.Status.APPROVED,
        approved_by=owner,
        approved_at=timezone.now() - timedelta(minutes=10),
    )
    draft.media_assets.add(asset)
    ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=account,
        scheduled_for=timezone.now() - timedelta(minutes=2),
        idempotency_key=f"qr-idem-{uuid.uuid4().hex}",
        status=ContentDraft.Status.SCHEDULED,
    )

    jobs_before = AutomationJob.objects.count()
    report = get_queue_readiness()
    serialized = json.dumps(report)
    assert AutomationJob.objects.count() == jobs_before
    assert report["publishing"]["due_total"] == 1
    assert report["publishing"]["due_content_ready"] == 1
    assert report["publishing"]["due_live_ready"] == 1
    assert report["publishing"]["has_due_work"] is True
    assert report["publishing"]["has_live_work"] is True
    assert raw_token not in serialized
    assert account.encrypted_access_token not in serialized

