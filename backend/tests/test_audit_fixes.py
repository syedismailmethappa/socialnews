"""
Comprehensive regression tests for the IsmaNEWS production audit fixes:
  FIX 1: Explicit dry_run=False on authorized retries/promotions, reconciliation guards, safe image_worker default.
  FIX 2: Bengali/Devanagari/foreign-script detection in Tamil content & ta-IN-ValluvarNeural default voice.
  FIX 3: RSS COLLECT_NEWS stats aggregation (no KeyError: 'quota_limited'), IST non-duplicate counting, 304 cache handling.
  FIX 4: Render quota excludes FAILED/CANCELLED VideoProjects while exposing failure counts separately.
  FIX 5: Exponential backoff on retries, stale PUBLISH_POST reconciliation block, DailyReelSlot failure sync.
  FIX 6: Real database-backed dashboard health, source health, Gemini quota, jobs summary, and skipped reasons.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_agents.models import AIUsageLog
from apps.ai_agents.services import collect_news_for_source
from apps.automation.models import AutomationJob
from apps.automation.services import claim_next_job
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.daily_reels import (
    count_video_projects_today_ist,
    count_video_renders_for_slot_date_ist,
    get_daily_reel_dashboard,
    get_ist_date,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, ScheduledPost
from apps.publishing.scheduler import ensure_publish_job_for_scheduled_post
from apps.sources.models import NewsSource
from apps.templates.font_engine import detect_unexpected_script
from apps.videos.models import VideoProject
from apps.videos.tamil_narration import (
    DEFAULT_TAMIL_FEMALE_VOICE,
    DEFAULT_TAMIL_MALE_VOICE,
    detect_foreign_scripts,
    pick_preferred_tamil_voice_entry,
    validate_tamil_narration,
)
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

User = get_user_model()
WORKER_TOKEN = "audit-test-worker-token-123"


def _make_workspace(email: str = "audit-owner@ismanews.test"):
    user = User.objects.create_user(email=email, password="StrongPassword123!")
    ws = Workspace.objects.create(
        name="IsmaNEWS Audit WS",
        owner=user,
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        auto_24_7_enabled=True,
        auto_approve_verified_content=True,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    BrandKit.objects.create(workspace=ws, brand_name=ws.name)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))
    return user, ws, client


def _make_worker_client():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    return client


def _make_ready_scheduled_post(ws: Workspace, *, reconciliation_required: bool = False):
    now = timezone.now()
    uid = uuid.uuid4().hex[:10]
    src = NewsSource.objects.create(
        workspace=ws,
        name="Tamil Wire",
        url=f"https://example.com/feed-{uid}.xml",
        language="ta",
        enabled=True,
    )
    art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="சென்னை புதிய அறிவியல் ஆய்வு மையம் தொடக்கம்",
        canonical_url=f"https://example.com/story-{uid}",
        content_hash=f"hash-{uid}",
        publisher_name="Tamil Wire",
        language="ta",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        is_sensitive=False,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        text_only_approved=True,
        published_at=now,
    )
    ig = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"ismanews_tamil_{uid[:5]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        status=InstagramAccount.Status.CONNECTED,
        can_publish=True,
        token_expires_at=now + timedelta(days=30),
    )
    ig.set_access_token("EAABsbCS1iHgBATESTAUDITTOKEN1234567890")
    ig.save(update_fields=["encrypted_access_token", "updated_at"])
    media = MediaAsset.objects.create(
        workspace=ws,
        title="Rendered Tamil News Card",
        asset_type=MediaAsset.AssetType.IMAGE,
        asset_role=MediaAsset.AssetRole.RENDERED_IMAGE,
        is_generated_output=True,
        url=f"https://res.cloudinary.com/demo/image/upload/v1/ismanews/{uid}.png",
        storage_provider="cloudinary",
        mime_type="image/png",
        license_name="Rendered IsmaNEWS Graphic",
    )
    draft = ContentDraft.objects.create(
        workspace=ws,
        title="சென்னை செய்தி",
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        caption="சென்னை புதிய அறிவியல் ஆய்வு மையம் தொடக்கம்.",
        status=ContentDraft.Status.FAILED,
        approved_at=now,
    )
    draft.articles.add(art)
    draft.media_assets.add(media)
    sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=ig,
        scheduled_for=now - timedelta(minutes=2),
        idempotency_key=f"sched:{uid}",
        status=ContentDraft.Status.FAILED,
        reconciliation_required=reconciliation_required,
    )
    DailyReelSlot.objects.create(
        workspace=ws,
        slot_date_ist=get_ist_date(now),
        batch=DailyReelSlot.Batch.ROLLING,
        post_type=ContentDraft.PostType.IMAGE,
        cycle_index=1,
        slot_index=1,
        slot_time_ist="00:05",
        scheduled_for=sched.scheduled_for,
        idempotency_key=f"slot:{uid}",
        status=DailyReelSlot.Status.READY,
        article=art,
        draft=draft,
        scheduled_post=sched,
    )
    return sched, art, src


# ---------------------------------------------------------------------------
# FIX 1: Explicit dry_run=False on authorized retry & reconciliation guards
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
)
def test_retry_rewrites_stale_missing_dry_run_to_explicit_false():
    _, ws, client = _make_workspace("retry-fix@ismanews.test")
    sched, _art, _src = _make_ready_scheduled_post(ws)
    # Simulate legacy failed job missing explicit dry_run boolean
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.PUBLISH_POST,
        idempotency_key=f"pub:{sched.id}",
        status=AutomationJob.Status.FAILED,
        attempts=3,
        max_attempts=3,
        run_after=timezone.now() - timedelta(minutes=5),
        payload={"scheduled_post_id": str(sched.id)},
        last_error="Job payload dry_run is not explicitly false",
    )

    resp = client.post(f"/api/v1/publishing/schedule/{sched.id}/retry/")
    assert resp.status_code == 200, resp.content
    job.refresh_from_db()
    assert job.status == AutomationJob.Status.QUEUED
    assert job.attempts == 0
    assert job.last_error == ""
    assert job.payload.get("dry_run") is False
    assert job.payload.get("live_publish_authorized") is True


@pytest.mark.django_db
def test_retry_and_claim_block_reconciliation_required():
    _, ws, client = _make_workspace("recon-fix@ismanews.test")
    sched, _art, _src = _make_ready_scheduled_post(ws, reconciliation_required=True)
    resp = client.post(f"/api/v1/publishing/schedule/{sched.id}/retry/")
    assert resp.status_code == 409
    assert resp.json().get("error_class") == "reconciliation_required"

    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.PUBLISH_POST,
        idempotency_key=f"pub:{sched.id}",
        status=AutomationJob.Status.LEASED,
        lease_expires_at=timezone.now() - timedelta(seconds=30),
        run_after=timezone.now() - timedelta(minutes=2),
        payload={"scheduled_post_id": str(sched.id), "dry_run": False, "live_publish_authorized": True},
    )
    claimed = claim_next_job("worker-test", [AutomationJob.JobType.PUBLISH_POST])
    assert claimed is None
    job.refresh_from_db()
    assert job.status == AutomationJob.Status.FAILED
    assert job.result.get("error_class") == "reconciliation_required"
    assert job.result.get("no_retry") is True


@pytest.mark.django_db
def test_ensure_publish_job_preserves_explicit_dry_run():
    _, ws, _client = _make_workspace("manual-dry@ismanews.test")
    sched, _art, _src = _make_ready_scheduled_post(ws)
    sched.status = ContentDraft.Status.SCHEDULED
    sched.save(update_fields=["status"])
    job, created, _ = ensure_publish_job_for_scheduled_post(sched, explicit_dry_run=True)
    assert created is True
    assert job is not None
    assert job.payload["dry_run"] is True
    assert job.payload["explicit_dry_run"] is True


# ---------------------------------------------------------------------------
# FIX 2: Foreign-script (Bengali/Devanagari) detection & Valluvar default voice
# ---------------------------------------------------------------------------
def test_detects_bengali_and_devanagari_in_tamil_content():
    mixed_bn = "சென்னை புதிய செய்தி বাংলা அறிவிப்பு"
    hits = detect_foreign_scripts(mixed_bn, expected_lang="ta")
    assert any(h["script"] == "Bengali" for h in hits)

    is_valid, reasons, _ = validate_tamil_narration(mixed_bn, min_tamil_chars=4)
    assert is_valid is False
    assert any("Bengali" in r for r in reasons)

    font_hits = detect_unexpected_script(mixed_bn, expected_language="ta")
    assert any("Bengali" in h for h in font_hits)

    mixed_hi = "இந்தியா முக்கிய खबर இன்று"
    hi_hits = detect_foreign_scripts(mixed_hi, expected_lang="ta")
    assert any(h["script"] == "Devanagari" for h in hi_hits)


def test_default_tamil_voice_prefers_valluvar_without_silent_pallavi_fallback():
    pallavi = SimpleNamespace(language="ta", voice_id=DEFAULT_TAMIL_FEMALE_VOICE, pronunciation_map={})
    valluvar = SimpleNamespace(language="ta", voice_id=DEFAULT_TAMIL_MALE_VOICE, pronunciation_map={})
    chosen = pick_preferred_tamil_voice_entry([pallavi, valluvar])
    assert chosen is not None
    assert chosen.voice_id == DEFAULT_TAMIL_MALE_VOICE

    # Explicit metadata preference still wins
    pallavi_explicit = SimpleNamespace(
        language="ta",
        voice_id=DEFAULT_TAMIL_FEMALE_VOICE,
        pronunciation_map={"is_default": True},
    )
    assert pick_preferred_tamil_voice_entry([valluvar, pallavi_explicit]).voice_id == DEFAULT_TAMIL_FEMALE_VOICE


# ---------------------------------------------------------------------------
# FIX 3: RSS COLLECT_NEWS stats aggregation & IST non-duplicate counting
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN, MAX_ARTICLES_DAILY=5)
def test_collect_news_worker_never_raises_keyerror_on_quota_limited():
    _, ws, _ = _make_workspace("rss-fix@ismanews.test")
    src = NewsSource.objects.create(
        workspace=ws,
        name="Dinamani Test",
        url="https://example.com/rss.xml",
        language="ta",
        enabled=True,
    )
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.COLLECT_NEWS,
        idempotency_key="collect:audit-test-1",
        status=AutomationJob.Status.LEASED,
        run_after=timezone.now(),
    )
    fake_stats = {
        "collected": 0,
        "duplicates": 2,
        "skipped_outdated": 1,
        "quota_limited": 1,
        "images_backfilled": 3,
        "licensed_images_checked": 2,
        "licensed_images_found": 1,
        "licensed_images_auto_approved": 0,
        "rate_limited": 0,
        "not_modified": 0,
    }
    wclient = _make_worker_client()
    with patch("apps.automation.urls.collect_news_for_source", return_value=fake_stats):
        resp = wclient.post(f"/api/v1/automation/internal/jobs/{job.id}/execute/", {}, format="json")
    assert resp.status_code == 200, resp.content
    data = resp.json()
    assert data["succeeded"] is True
    assert data["result"]["quota_limited"] == 1
    assert data["result"]["images_backfilled"] == 3
    assert data["result"]["licensed_images_checked"] == 2
    assert data["result"]["errors"] == 0
    src.refresh_from_db()
    assert src.last_error == ""


@pytest.mark.django_db
@override_settings(MAX_ARTICLES_DAILY=2)
def test_collect_news_counts_only_non_duplicates_and_handles_304():
    _, ws, _ = _make_workspace("rss-ist@ismanews.test")
    src = NewsSource.objects.create(
        workspace=ws,
        name="BBC Tamil",
        url="https://example.com/bbc-ta.xml",
        language="ta",
        enabled=True,
    )
    now = timezone.now()
    # 1 unique + 3 duplicate rows must count as 1/2 toward MAX_ARTICLES_DAILY=2
    NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Unique story",
        canonical_url="https://example.com/u1",
        content_hash="h-u1",
        publisher_name="BBC Tamil",
        published_at=now,
        is_duplicate=False,
    )
    for i in range(3):
        NewsArticle.objects.create(
            workspace=ws,
            primary_source=src,
            title=f"Dup {i}",
            canonical_url=f"https://example.com/d{i}",
            content_hash=f"h-d{i}",
            publisher_name="BBC Tamil",
            published_at=now,
            is_duplicate=True,
        )

    fake_resp = MagicMock()
    fake_resp.status_code = 304
    fake_resp.headers = {}
    with patch("apps.ai_agents.services.safe_http_get", return_value=fake_resp):
        stats = collect_news_for_source(src)
    assert stats["quota_limited"] == 0
    assert stats["not_modified"] == 1
    src.refresh_from_db()
    assert src.last_fetched_at is not None
    assert src.last_error == ""


# ---------------------------------------------------------------------------
# FIX 4: Render quota excludes FAILED/CANCELLED VideoProjects
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_failed_video_projects_do_not_consume_daily_reel_quota():
    _, ws, _ = _make_workspace("quota-fix@ismanews.test")
    today_ist = get_ist_date()
    VideoProject.objects.create(workspace=ws, title="Completed Reel", language="ta", status=VideoProject.Status.COMPLETED)
    VideoProject.objects.create(workspace=ws, title="Failed Reel", language="ta", status=VideoProject.Status.FAILED)
    VideoProject.objects.create(workspace=ws, title="Cancelled Reel", language="ta", status=VideoProject.Status.CANCELLED)

    assert count_video_projects_today_ist(ws) == 1
    assert count_video_renders_for_slot_date_ist(ws, today_ist) == 1


# ---------------------------------------------------------------------------
# FIX 5: Backoff on retryable failure & DailyReelSlot sync on permanent failure
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_worker_complete_applies_backoff_and_syncs_failed_slot():
    _, ws, _ = _make_workspace("backoff-fix@ismanews.test")
    now = timezone.now()
    slot = DailyReelSlot.objects.create(
        workspace=ws,
        slot_date_ist=get_ist_date(now),
        batch=DailyReelSlot.Batch.ROLLING,
        post_type=ContentDraft.PostType.IMAGE,
        cycle_index=1,
        slot_index=1,
        slot_time_ist="00:05",
        scheduled_for=now + timedelta(minutes=5),
        idempotency_key=f"slot-backoff:{uuid.uuid4().hex[:8]}",
        status=DailyReelSlot.Status.RENDERING,
    )
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_IMAGE,
        idempotency_key=f"img_render:{slot.id}",
        status=AutomationJob.Status.LEASED,
        attempts=1,
        max_attempts=3,
        run_after=now,
        payload={"daily_reel_slot_id": str(slot.id), "dry_run": False},
    )
    wclient = _make_worker_client()
    # First retryable failure -> re-queued with exponential backoff
    r1 = wclient.post(
        f"/api/v1/automation/internal/jobs/{job.id}/complete/",
        {"succeeded": False, "error": "Temporary timeout"},
        format="json",
    )
    assert r1.status_code == 200
    job.refresh_from_db()
    assert job.status == AutomationJob.Status.QUEUED
    assert job.run_after > now + timedelta(seconds=20)

    # Final failure -> job FAILED and DailyReelSlot synced to FAILED (not stuck in RENDERING)
    job.attempts = 3
    job.status = AutomationJob.Status.LEASED
    job.save(update_fields=["attempts", "status"])
    r2 = wclient.post(
        f"/api/v1/automation/internal/jobs/{job.id}/complete/",
        {"succeeded": False, "error": "Tamil image text validation failed: Bengali detected"},
        format="json",
    )
    assert r2.status_code == 200
    job.refresh_from_db()
    slot.refresh_from_db()
    assert job.status == AutomationJob.Status.FAILED
    assert slot.status == DailyReelSlot.Status.FAILED
    assert "Bengali" in slot.skip_or_error_reason


# ---------------------------------------------------------------------------
# FIX 6: Dashboard exposes real database-backed health & quota telemetry
# ---------------------------------------------------------------------------
@pytest.mark.django_db
def test_dashboard_exposes_real_health_quotas_and_skipped_reasons():
    _, ws, _ = _make_workspace("dash-fix@ismanews.test")
    now = timezone.now()
    NewsSource.objects.create(
        workspace=ws,
        name="Healthy Source",
        url="https://example.com/ok.xml",
        language="ta",
        enabled=True,
        last_fetched_at=now,
    )
    NewsSource.objects.create(
        workspace=ws,
        name="Failing Source",
        url="https://example.com/fail.xml",
        language="ta",
        enabled=True,
        last_error="Publisher rate limit (HTTP 429)",
    )
    AIUsageLog.objects.create(
        workspace=ws,
        provider="gemini",
        model="gemini-2.5-flash",
        agent_name="editorial_agent",
        succeeded=True,
    )
    DailyReelSlot.objects.create(
        workspace=ws,
        slot_date_ist=get_ist_date(now),
        batch=DailyReelSlot.Batch.ROLLING,
        post_type=ContentDraft.PostType.REEL,
        cycle_index=1,
        slot_index=0,
        slot_time_ist="00:00",
        scheduled_for=now,
        idempotency_key=f"slot-dash:{uuid.uuid4().hex[:8]}",
        status=DailyReelSlot.Status.SKIPPED,
        skip_or_error_reason="No eligible unique verified article available for this cycle slot.",
    )
    dash = get_daily_reel_dashboard(ws, include_live_ig_quota=False)
    assert dash["source_health"]["enabled"] == 2
    assert dash["source_health"]["healthy"] == 1
    assert dash["source_health"]["failing"] == 1
    assert dash["gemini_quota"]["requests_used_today"] == 1
    assert dash["worker_health"]["status"] in {"healthy", "degraded", "idle"}
    assert "jobs_summary" in dash
    assert "video_renders_remaining" in dash["quota"]
    assert "image_renders_remaining" in dash["quota"]
    assert dash["skipped_reasons"][0]["count"] == 1
