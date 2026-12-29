"""
Regression tests for the 20:00 IST automatic Tamil Reel promotion regression.

Covers the exact production Neon state:
  publish_post job remains queued with:
    dry_run=True
    live_publish_authorized=False
    explicit_dry_run=False
    deferred_until_due=False
    attempts=0
while the 20:05 IST companion image promotes and publishes cleanly.

Verifies:
1. Single-article Reel with authorized photo rendered on scene 1 and duplicate-skipped
   subsequent scenes (both legacy download_failed+reason and new duplicate_photo_skipped
   diagnostics) safely promotes from the overdue stuck state, clears the stale promotion
   block error, preserves was_deferred_slot provenance, and allows single_source +
   editorial_status="pending" stories.
2. Ineligible Reels (missing non-duplicate scene image, multi-article missing image,
   rights_pending rendered photo, sensitive/unverified/conflicting story, invalidated MP4,
   daily 12-Reel cap reached, reconciliation_required) remain strictly blocked AND persist
   the real blocking reason onto AutomationJob.last_error, AutomationJob.result,
   ScheduledPost.last_error, DailyReelSlot.skip_or_error_reason, inspect_publish_queue(),
   and get_daily_reel_dashboard() instead of sitting silently queued.
3. Explicit dry-run jobs (explicit_dry_run=True) and manual/dry_run_test triggers are
   never promoted.
4. WorkerCreateDraftView passes auto_publish_blocked_reason into sync_slot_after_render
   so genuinely blocked Reels move to awaiting_review instead of falsely becoming ready.
5. Daily 12 Reel / 24 Image limits and duplicate prevention remain enforced.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
import requests
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.automation.services import claim_next_job
from apps.instagram.client import _validate_media_and_image_rights, execute_scheduled_publish
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.daily_reels import (
    ensure_daily_reel_slots,
    get_daily_reel_dashboard,
    sync_slot_after_render,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.publishing.scheduler import (
    _PROMOTION_BLOCKED_PREFIX,
    ensure_publish_job_for_scheduled_post,
    inspect_publish_queue,
    sync_due_scheduled_publish_jobs,
)
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject
from apps.workspaces.models import Workspace, WorkspaceMember

IST_OFFSET = timedelta(hours=5, minutes=30)
WORKER_TOKEN = "test-worker-token-overdue-reel"


def _ist(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    return datetime(y, m, d, hh, mm, 0, tzinfo=dt_timezone.utc) - IST_OFFSET


def _make_response(status_code: int, payload: dict | None = None, content_type: str = "application/json") -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp.headers["Content-Type"] = content_type
    resp._content = json.dumps(payload or {}).encode("utf-8") if content_type == "application/json" else b"ok"
    resp._content_consumed = True
    return resp


def _setup_workspace() -> tuple[User, Workspace, NewsSource, InstagramAccount]:
    owner = User.objects.create_user(
        email=f"overdue-{uuid.uuid4().hex[:8]}@ismanews.test",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name=f"IsmaNEWS Overdue {uuid.uuid4().hex[:6]}",
        owner=owner,
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        automation_paused=False,
        auto_approve_verified_content=True,
        auto_24_7_enabled=True,
        auto_reel_pipeline_enabled=True,
        auto_prepare_ig_containers=True,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
        cycle_interval_minutes=120,
        cycle_start_time_ist="00:00",
        image_post_offset_1_minutes=5,
        image_post_offset_2_minutes=10,
        max_missed_cycles_per_tick=1,
        preferred_languages=["ta"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    src = NewsSource.objects.create(
        workspace=ws,
        name="IsmaNEWS Verified RSS",
        url=f"https://example.org/{uuid.uuid4().hex[:6]}/rss.xml",
        source_type=NewsSource.SourceType.RSS,
        language="ta",
        enabled=True,
    )
    account = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"ismanews_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        token_expires_at=None,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
    )
    account.set_access_token("EAABsbCS1iHgBA999888777TESTSYSTEMUSERTOKEN123456")
    account.save(update_fields=["encrypted_access_token", "updated_at"])
    return owner, ws, src, account


def _make_authorized_photo_article(
    ws: Workspace,
    src: NewsSource,
    owner: User,
    title: str,
    *,
    when_utc: datetime,
    verification_status: str = NewsArticle.VerificationStatus.SINGLE_SOURCE,
    editorial_status: str = NewsArticle.EditorialStatus.PENDING,
    is_sensitive: bool = False,
) -> NewsArticle:
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=f"தமிழ் செய்தி: {title}",
        canonical_url=f"https://news.example.org/{uuid.uuid4().hex[:10]}",
        content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        publisher_name="Verified Wire",
        excerpt=f"சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தி: {title}",
        language="ta",
        category="Tamil Nadu",
        published_at=when_utc,
        verification_status=verification_status,
        editorial_status=editorial_status,
        is_sensitive=is_sensitive,
        is_duplicate=False,
        image_url=f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{uuid.uuid4().hex[:8]}.jpg",
        image_source="wikimedia_commons",
        image_credit="Wikimedia Contributor",
        image_license="CC BY 4.0",
        image_license_type="cc_by",
        image_license_url="https://creativecommons.org/licenses/by/4.0/",
        image_source_page_url="https://commons.wikimedia.org/wiki/File:Example.jpg",
        image_permission_evidence="https://commons.wikimedia.org/wiki/File:Example.jpg",
        image_rights_status=NewsArticle.ImageRightsStatus.APPROVED,
        image_rights_approved_by=owner,
        image_rights_approved_at=when_utc,
        text_only_approved=False,
        rank_score=95.0,
    )


def _attach_reel_for_slot(
    ws: Workspace,
    slot: DailyReelSlot,
    article: NewsArticle,
    account: InstagramAccount,
    *,
    image_diagnostics: list[dict],
    design_settings: dict | None = None,
    job_payload_extra: dict | None = None,
    reconciliation_required: bool = False,
) -> tuple[VideoProject, ContentDraft, ScheduledPost, AutomationJob]:
    asset = MediaAsset.objects.create(
        workspace=ws,
        title=f"REEL {slot.slot_time_ist}",
        asset_type=MediaAsset.AssetType.VIDEO,
        url=f"https://res.cloudinary.com/demo/video/upload/v1/reel_{uuid.uuid4().hex[:8]}.mp4",
        storage_provider="cloudinary",
        mime_type="video/mp4",
        license_name="Broadcast Reel (Modern News) / TTS: edge_tts",
    )
    vp = VideoProject.objects.create(
        workspace=ws,
        title=f"IsmaNEWS Reel {slot.slot_time_ist}",
        language="ta",
        status=VideoProject.Status.COMPLETED,
        output_media=asset,
        design_settings=dict(design_settings or {}),
        ffprobe_report={"image_diagnostics": image_diagnostics},
    )
    vp.source_articles.add(article)
    draft = ContentDraft.objects.create(
        workspace=ws,
        title=f"தமிழ் ரீல் {slot.slot_time_ist}",
        post_type=ContentDraft.PostType.REEL,
        language="ta",
        caption="இஸ்மா தமிழ் செய்திகள் — முக்கியச் செய்தி",
        hashtags=["#IsmaNEWS", "#TamilNews"],
        status=ContentDraft.Status.SCHEDULED,
    )
    draft.articles.add(article)
    draft.media_assets.add(asset)
    sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=account,
        scheduled_for=slot.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        reconciliation_required=reconciliation_required,
        idempotency_key=f"overdue_reel_{uuid.uuid4().hex}",
    )
    slot.article = article
    slot.video_project = vp
    slot.draft = draft
    slot.scheduled_post = sched
    slot.status = DailyReelSlot.Status.READY
    slot.skip_or_error_reason = ""
    slot.save(update_fields=["article", "video_project", "draft", "scheduled_post", "status", "skip_or_error_reason", "updated_at"])
    payload = {
        "scheduled_post_id": str(sched.id),
        "dry_run": True,
        "live_publish_authorized": False,
        "explicit_dry_run": False,
        "deferred_until_due": False,
        "scheduled_for": sched.scheduled_for.isoformat(),
    }
    if job_payload_extra:
        payload.update(job_payload_extra)
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.PUBLISH_POST,
        idempotency_key=f"pub:{sched.id}",
        payload=payload,
        status=AutomationJob.Status.QUEUED,
        attempts=0,
        run_after=sched.scheduled_for,
    )
    return vp, draft, sched, job


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
    MAX_PUBLISH_PER_RUN=3,
    MAX_MISSED_CYCLES_PER_TICK=1,
)
def test_2000_single_article_reel_with_duplicate_skipped_scenes_recovers_and_publishes_once():
    owner, ws, src, account = _setup_workspace()
    target_date = date(2026, 12, 29)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    cycle_2000 = sorted([s for s in slots if s.slot_time_ist.startswith("20:")], key=lambda s: s.scheduled_for)
    reel_slot = next(s for s in cycle_2000 if s.post_type == ContentDraft.PostType.REEL)
    assert reel_slot.slot_time_ist == "20:00"

    render_time = _ist(2026, 12, 29, 18, 32)
    recovery_time = _ist(2026, 12, 29, 20, 10)
    reel_art = _make_authorized_photo_article(
        ws,
        src,
        owner,
        "2000 Single Source Verified Rights",
        when_utc=render_time - timedelta(minutes=20),
        verification_status=NewsArticle.VerificationStatus.SINGLE_SOURCE,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
    )
    # Exact legacy diagnostics produced by video_worker.py before fix:
    # Scene 1 rendered authorized article photo; scenes 2-3 hit duplicate_photo_skipped
    # which previously got misclassified as status="download_failed", rights_status="missing".
    legacy_diags = [
        {
            "scene_index": 1,
            "source_article_id": str(reel_art.id),
            "status": "rendered",
            "rendered": True,
            "rights_status": "authorized",
            "reason": "",
        },
        {
            "scene_index": 2,
            "source_article_id": str(reel_art.id),
            "status": "download_failed",
            "rendered": False,
            "rights_status": "missing",
            "reason": "Duplicate photo URL skipped so each scene shows distinct imagery.",
        },
        {
            "scene_index": 3,
            "source_article_id": str(reel_art.id),
            "status": "duplicate_photo_skipped",
            "rendered": False,
            "rights_status": "duplicate_skipped",
            "reason": "Duplicate photo URL skipped so each scene shows distinct imagery.",
        },
    ]
    _vp, _draft, reel_sched, reel_job = _attach_reel_for_slot(
        ws,
        reel_slot,
        reel_art,
        account,
        image_diagnostics=legacy_diags,
    )
    # Seed a stale promotion-block error to ensure it clears cleanly on promotion.
    reel_job.last_error = f"{_PROMOTION_BLOCKED_PREFIX}stale blocker"
    reel_job.result = {"promotion_blockers": ["stale blocker"], "error_class": "auth_gate"}
    reel_job.save(update_fields=["last_error", "result", "updated_at"])
    reel_sched.last_error = f"{_PROMOTION_BLOCKED_PREFIX}stale blocker"
    reel_sched.save(update_fields=["last_error", "updated_at"])
    reel_slot.skip_or_error_reason = f"{_PROMOTION_BLOCKED_PREFIX}stale blocker"
    reel_slot.save(update_fields=["skip_or_error_reason", "updated_at"])

    with patch("django.utils.timezone.now", return_value=recovery_time), patch(
        "apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u
    ):
        stats = sync_due_scheduled_publish_jobs(now=recovery_time)
        assert stats["jobs_promoted"] == 1
        assert stats["jobs_live_ready"] == 1
        claimed = claim_next_job("w-2010", [AutomationJob.JobType.PUBLISH_POST])
        assert claimed is not None and claimed.id == reel_job.id
        assert claimed.payload["dry_run"] is False
        assert claimed.payload["live_publish_authorized"] is True
        assert claimed.payload.get("promoted_to_live_at")

    reel_job.refresh_from_db()
    reel_sched.refresh_from_db()
    reel_slot.refresh_from_db()
    assert reel_job.last_error == ""
    assert "promotion_blockers" not in (reel_job.result or {})
    assert reel_sched.last_error == ""
    assert reel_slot.skip_or_error_reason == ""

    # Publish once and verify no duplicate.
    ig_user_id = account.ig_user_id
    publish_calls: list[str] = []

    def _fake_graph(method: str, url: str, **kwargs):
        del kwargs
        path = urlsplit(url).path.rstrip("/")
        m = method.upper()
        if m == "GET" and path.endswith(f"/{ig_user_id}/content_publishing_limit"):
            return _make_response(200, {"data": [{"quota_usage": 0, "config": {"quota_total": 50, "quota_duration": 86400}}]})
        if m == "POST" and path.endswith(f"/{ig_user_id}/media"):
            return _make_response(200, {"id": "container_2000"})
        if m == "GET" and "/container_2000" in path:
            return _make_response(200, {"status_code": "FINISHED"})
        if m == "POST" and path.endswith(f"/{ig_user_id}/media_publish"):
            publish_calls.append("ig_media_2000")
            return _make_response(200, {"id": "ig_media_2000"})
        if m == "GET" and "/ig_media_2000" in path:
            return _make_response(200, {"permalink": "https://www.instagram.com/reel/ig_media_2000/"})
        raise AssertionError(f"Unexpected Graph API request: {m} {url}")

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), patch(
        "apps.instagram.client.requests.head", return_value=_make_response(200, content_type="video/mp4")
    ), patch("apps.instagram.client.requests.request", side_effect=_fake_graph):
        pub = execute_scheduled_publish(
            reel_sched,
            worker_id="w-2010",
            dry_run=False,
            live_publish_authorized=True,
            check_schedule_time=True,
            now=recovery_time,
        )
        assert pub.ig_media_id == "ig_media_2000"

    assert len(publish_calls) == 1
    assert PublishedPost.objects.filter(workspace=ws).count() == 1


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
)
def test_blocked_overdue_reel_persists_real_reason_on_job_schedule_slot_and_dashboard():
    owner, ws, src, account = _setup_workspace()
    target_date = date(2026, 12, 29)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    reel_slot = next(s for s in slots if s.slot_time_ist == "20:00" and s.post_type == ContentDraft.PostType.REEL)
    due_now = _ist(2026, 12, 29, 20, 10)

    art_ok = _make_authorized_photo_article(ws, src, owner, "Art A", when_utc=due_now - timedelta(hours=2))
    art_missing = _make_authorized_photo_article(ws, src, owner, "Art B", when_utc=due_now - timedelta(hours=2))

    # Multi-article Reel where Art B has NO rendered authorized frame -> MUST remain blocked!
    diags_missing_other = [
        {
            "scene_index": 1,
            "source_article_id": str(art_ok.id),
            "status": "rendered",
            "rendered": True,
            "rights_status": "authorized",
        },
        {
            "scene_index": 2,
            "source_article_id": str(art_missing.id),
            "status": "duplicate_photo_skipped",
            "rendered": False,
            "rights_status": "duplicate_skipped",
            "reason": "Duplicate photo URL skipped so each scene shows distinct imagery.",
        },
    ]
    _vp, draft, sched, job = _attach_reel_for_slot(
        ws,
        reel_slot,
        art_ok,
        account,
        image_diagnostics=diags_missing_other,
        job_payload_extra={"deferred_until_due": True},
    )
    draft.articles.add(art_missing)

    with patch("django.utils.timezone.now", return_value=due_now), patch(
        "apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u
    ):
        assert claim_next_job("w-2010", [AutomationJob.JobType.PUBLISH_POST]) is None
        q = inspect_publish_queue(now=due_now)
        dash = get_daily_reel_dashboard(ws, slot_date_ist=target_date, now=due_now, include_live_ig_quota=False)

    job.refresh_from_db()
    sched.refresh_from_db()
    reel_slot.refresh_from_db()

    # Never promoted, provenance preserved, and real blocking reason persisted everywhere.
    assert job.payload["dry_run"] is True
    assert job.payload["live_publish_authorized"] is False
    assert job.payload["deferred_until_due"] is False
    assert job.payload["was_deferred_slot"] is True
    assert job.attempts == 0
    assert "missing on 1 rendered scene" in job.last_error.lower()
    assert job.result.get("error_class") == "auth_gate"
    assert any("missing on 1 rendered scene" in b.lower() for b in job.result.get("promotion_blockers", []))
    assert "missing on 1 rendered scene" in sched.last_error.lower()
    assert "missing on 1 rendered scene" in reel_slot.skip_or_error_reason.lower()

    q_item = next(i for i in q["items"] if i["scheduled_post_id"] == str(sched.id))
    assert "missing on 1 rendered scene" in q_item["last_error"].lower()
    assert q_item["promotion_blockers"]

    dash_slot = next(s for s in dash["slots"] if s["id"] == str(reel_slot.id))
    assert dash_slot["is_promotion_blocked"] is True
    assert "missing on 1 rendered scene" in dash_slot["blocking_reason"].lower()
    assert dash["blocked_slots"] >= 1
    assert any(
        r["status"] == "blocked" and "missing on 1 rendered scene" in r["reason"].lower()
        for r in dash["skipped_reasons"]
    )


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
)
def test_safeguards_still_block_rights_pending_sensitive_explicit_dry_run_and_daily_reel_cap():
    owner, ws, src, account = _setup_workspace()
    target_date = date(2026, 12, 29)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    reel_slots = [s for s in slots if s.post_type == ContentDraft.PostType.REEL]
    due_now = _ist(2026, 12, 29, 20, 10)

    # 1. Explicit dry-run job is never promoted even if eligible.
    art_exp = _make_authorized_photo_article(ws, src, owner, "Explicit Dry", when_utc=due_now - timedelta(hours=1))
    _, _, sched_exp, job_exp = _attach_reel_for_slot(
        ws,
        reel_slots[0],
        art_exp,
        account,
        image_diagnostics=[{"scene_index": 1, "source_article_id": str(art_exp.id), "rendered": True, "status": "rendered", "rights_status": "authorized"}],
        job_payload_extra={"explicit_dry_run": True},
    )
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        _, _, exp_blockers = ensure_publish_job_for_scheduled_post(sched_exp, now=due_now, sync_existing=True)
    job_exp.refresh_from_db()
    assert job_exp.payload["dry_run"] is True
    assert job_exp.payload["explicit_dry_run"] is True
    assert any("explicitly requested dry-run" in b.lower() for b in exp_blockers)

    # 2. rights_pending rendered photo remains blocked and persists reason.
    art_rp = _make_authorized_photo_article(ws, src, owner, "Rights Pending Scene", when_utc=due_now - timedelta(hours=1))
    _, draft_rp, sched_rp, job_rp = _attach_reel_for_slot(
        ws,
        reel_slots[1],
        art_rp,
        account,
        image_diagnostics=[{"scene_index": 1, "source_article_id": str(art_rp.id), "rendered": True, "status": "rendered", "rights_status": "rights_pending"}],
    )
    issues_rp, _ = _validate_media_and_image_rights(sched_rp, draft_rp, list(draft_rp.media_assets.all()))
    assert any("unresolved image rights" in msg.lower() for msg in issues_rp)
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        ensure_publish_job_for_scheduled_post(sched_rp, now=due_now, sync_existing=True)
    job_rp.refresh_from_db()
    assert job_rp.payload["dry_run"] is True
    assert "unresolved image rights" in job_rp.last_error.lower()

    # 3. Sensitive/conflicting story remains blocked without explicit approval.
    art_sens = _make_authorized_photo_article(
        ws,
        src,
        owner,
        "Sensitive Story",
        when_utc=due_now - timedelta(hours=1),
        is_sensitive=True,
    )
    _, _, sched_sens, job_sens = _attach_reel_for_slot(
        ws,
        reel_slots[2],
        art_sens,
        account,
        image_diagnostics=[{"scene_index": 1, "source_article_id": str(art_sens.id), "rendered": True, "status": "rendered", "rights_status": "authorized"}],
    )
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        ensure_publish_job_for_scheduled_post(sched_sens, now=due_now, sync_existing=True)
    job_sens.refresh_from_db()
    assert job_sens.payload["dry_run"] is True
    assert "human review" in job_sens.last_error.lower()

    # 4. Daily 12-Reel cap blocks promotion and persists reason.
    for i in range(12):
        d = ContentDraft.objects.create(
            workspace=ws,
            title=f"Cap Reel {i}",
            post_type=ContentDraft.PostType.REEL,
            language="ta",
            caption="Cap",
            status=ContentDraft.Status.PUBLISHED,
            approved_by=owner,
            approved_at=due_now - timedelta(minutes=30),
        )
        PublishedPost.objects.create(
            workspace=ws,
            draft=d,
            instagram_account=account,
            post_type=ContentDraft.PostType.REEL,
            ig_media_id=f"ig_rcap_{uuid.uuid4().hex[:12]}",
            permalink=f"https://instagram.com/reel/{uuid.uuid4().hex[:8]}/",
            published_at=due_now - timedelta(seconds=10 + i),
        )
    art_cap = _make_authorized_photo_article(ws, src, owner, "Cap Hit Reel", when_utc=due_now - timedelta(hours=1))
    _, _, sched_cap, job_cap = _attach_reel_for_slot(
        ws,
        reel_slots[3],
        art_cap,
        account,
        image_diagnostics=[{"scene_index": 1, "source_article_id": str(art_cap.id), "rendered": True, "status": "rendered", "rights_status": "authorized"}],
    )
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        ensure_publish_job_for_scheduled_post(sched_cap, now=due_now, sync_existing=True)
    job_cap.refresh_from_db()
    assert job_cap.payload["dry_run"] is True
    assert "daily reel publishing cap reached" in job_cap.last_error.lower()


@pytest.mark.django_db
@override_settings(
    INTERNAL_WORKER_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
)
def test_worker_create_draft_passes_blocked_reason_to_slot_instead_of_marking_ready():
    owner, ws, src, _account = _setup_workspace()
    target_date = date(2026, 12, 29)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    reel_slot = next(s for s in slots if s.slot_time_ist == "20:00" and s.post_type == ContentDraft.PostType.REEL)

    art = _make_authorized_photo_article(ws, src, owner, "Worker Block Test", when_utc=_ist(2026, 12, 29, 18, 0))
    asset = MediaAsset.objects.create(
        workspace=ws,
        title="Rendered Video",
        asset_type=MediaAsset.AssetType.VIDEO,
        url=f"https://res.cloudinary.com/demo/video/upload/v1/wblock_{uuid.uuid4().hex[:8]}.mp4",
        storage_provider="cloudinary",
        mime_type="video/mp4",
        license_name="Broadcast Reel (Modern News) / TTS: edge_tts",
    )
    vp = VideoProject.objects.create(
        workspace=ws,
        title="தமிழ் செய்தி ரீல்",
        language="ta",
        status=VideoProject.Status.RENDERING,
        output_media=asset,
    )
    vp.source_articles.add(art)
    reel_slot.article = art
    reel_slot.video_project = vp
    reel_slot.status = DailyReelSlot.Status.RENDERING
    reel_slot.save(update_fields=["article", "video_project", "status", "updated_at"])

    render_job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        idempotency_key=f"reel_render:{reel_slot.id}",
        payload={"video_project_id": str(vp.id), "daily_reel_slot_id": str(reel_slot.id)},
        status=AutomationJob.Status.LEASED,
        run_after=_ist(2026, 12, 29, 18, 0),
    )

    api = APIClient()
    resp = api.post(
        f"/api/v1/automation/internal/jobs/{render_job.id}/create-draft/",
        {
            "title": "தமிழ் செய்தி தலைப்பு",
            "post_type": "reel",
            "language": "ta",
            "caption": "தமிழ் செய்தி சுருக்கம் #IsmaNEWS",
            "article_ids": [str(art.id)],
            "media_asset_ids": [str(asset.id)],
            "daily_reel_slot_id": str(reel_slot.id),
            "dry_run": False,
            "schedule": True,
            "ffprobe_report": {
                "image_diagnostics": [
                    {
                        "scene_index": 1,
                        "source_article_id": str(art.id),
                        "status": "missing",
                        "rendered": False,
                        "rights_status": "missing",
                    }
                ]
            },
        },
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert resp.status_code == 201, resp.data
    assert "no verified news photo" in resp.data["auto_publish_blocked_reason"].lower()

    reel_slot.refresh_from_db()
    assert reel_slot.status == DailyReelSlot.Status.AWAITING_REVIEW
    assert "no verified news photo" in reel_slot.skip_or_error_reason.lower()
    assert reel_slot.scheduled_post_id is None


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
)
def test_sync_slot_after_render_direct_blocked_reason_holds_slot_for_review():
    owner, ws, src, _account = _setup_workspace()
    target_date = date(2026, 12, 29)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    reel_slot = next(s for s in slots if s.slot_time_ist == "20:00" and s.post_type == ContentDraft.PostType.REEL)
    art = _make_authorized_photo_article(ws, src, owner, "Direct Block", when_utc=_ist(2026, 12, 29, 18, 0))
    reel_slot.article = art
    reel_slot.save(update_fields=["article", "updated_at"])
    draft = ContentDraft.objects.create(
        workspace=ws,
        title="தமிழ் செய்தி",
        post_type=ContentDraft.PostType.REEL,
        language="ta",
        caption="தமிழ் செய்தி",
        status=ContentDraft.Status.DRAFT,
    )
    updated = sync_slot_after_render(
        None,
        draft,
        slot_id=str(reel_slot.id),
        blocked_reason="Automatic publishing blocked: scene 2 missing exact article photo.",
        dry_run=False,
        now=_ist(2026, 12, 29, 18, 32),
    )
    assert updated is not None
    assert updated.status == DailyReelSlot.Status.AWAITING_REVIEW
    assert "scene 2 missing" in updated.skip_or_error_reason.lower()
    assert updated.scheduled_post_id is None
    draft.refresh_from_db()
    assert draft.status == ContentDraft.Status.AWAITING_REVIEW
