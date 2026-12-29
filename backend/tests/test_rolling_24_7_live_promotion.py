"""
End-to-end regression tests for rolling 24/7 live publishing job promotion:
  rolling collection -> rendering -> scheduled slot -> container ready ->
  read-only queue readiness -> due-time live promotion -> exactly one publication.

Also verifies:
- Explicitly requested dry-run jobs are NEVER blindly promoted or executed live.
- Pre-fix stuck automated DailyReelSlot jobs (without explicit_dry_run) safely promote once due
  and all env, approval, rights, quota, rolling safeguard, and reconciliation gates pass.
- Reuses the same idempotent pub:<scheduled.id> job and any valid prepared IG container.
- Legacy automatic English image posts are blocked when rolling 24/7 mode is active.

All external APIs (Gemini, Wikimedia, TTS, Cloudinary, Meta Graph) are mocked.

Run in Django test environment:
  pytest tests/test_rolling_24_7_live_promotion.py -v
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
from apps.ai_agents.services import VideoScriptSceneSchema, VideoScriptSchema
from apps.automation.models import AutomationJob
from apps.automation.services import enqueue_daily_pipeline_for_workspace, get_queue_readiness
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.daily_reels import (
    ensure_daily_reel_slots,
    execute_due_scheduled_publishes,
    prepare_cycle_content,
    sync_slot_after_render,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.publishing.scheduler import (
    ensure_publish_job_for_scheduled_post,
    inspect_publish_queue,
    sync_due_scheduled_publish_jobs,
)
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-live-promo-secret"


def _make_response(
    status_code: int,
    payload: dict | None = None,
    *,
    content_type: str = "application/json",
) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp.headers["Content-Type"] = content_type
    resp._content = json.dumps(payload or {}).encode("utf-8") if content_type == "application/json" else b""
    resp._content_consumed = True
    return resp


def _make_workspace_setup(*, auto_24_7_enabled: bool = True, auto_approve: bool = True):
    owner = User.objects.create_user(
        email=f"livepromo-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name="IsmaNEWS Live Promo WS",
        owner=owner,
        schedule_mode=(
            Workspace.ScheduleMode.ROLLING_24_7
            if auto_24_7_enabled
            else Workspace.ScheduleMode.FIXED_BATCHES
        ),
        cycle_interval_minutes=120,
        cycle_start_time_ist="00:00",
        image_post_offset_1_minutes=5,
        image_post_offset_2_minutes=10,
        auto_24_7_enabled=auto_24_7_enabled,
        auto_reel_pipeline_enabled=True,
        auto_approve_verified_content=auto_approve,
        auto_prepare_ig_containers=True,
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        automation_paused=False,
        preferred_languages=["ta"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    src = NewsSource.objects.create(
        workspace=ws,
        name="IsmaNEWS Verified RSS",
        url=f"https://example.org/{uuid.uuid4().hex[:8]}/rss.xml",
        source_type=NewsSource.SourceType.RSS,
        enabled=True,
        language="ta",
    )
    account = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"ismanews_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    account.set_access_token("EAABsbCS1iHgBA999888777TESTSYSTEMUSERTOKEN123456")
    account.save(update_fields=["encrypted_access_token", "updated_at"])
    return owner, ws, src, account


def _make_article(
    ws: Workspace,
    src: NewsSource,
    title: str,
    *,
    when_utc: datetime,
    rank_score: float = 95.0,
    language: str = "ta",
    text_only_approved: bool = True,
    image_url: str = "",
    image_rights_status: str = NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
) -> NewsArticle:
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=f"https://news.example.org/{uuid.uuid4().hex[:10]}",
        content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        publisher_name="Verified Wire",
        excerpt=f"சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தி சுருக்கம்: {title}" if language == "ta" else f"Verified excerpt for {title}",
        category="Tamil Nadu",
        language=language,
        published_at=when_utc,
        verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
        text_only_approved=text_only_approved,
        image_url=image_url,
        image_rights_status=image_rights_status,
        rank_score=rank_score,
    )


def _make_tamil_summary(article: NewsArticle) -> NewsSummary:
    summary, _ = NewsSummary.objects.get_or_create(
        article=article,
        language="ta",
        defaults={
            "headline": f"தமிழ் தலைப்பு: {article.title}"[:200],
            "summary": article.excerpt or "சரிபார்க்கப்பட்ட தமிழ் செய்தி சுருக்கம்.",
            "instagram_description": "சரிபார்க்கப்பட்ட செய்தி சுருக்கம்.",
            "key_facts": ["முக்கிய தகவல் ஒன்று", "முக்கிய தகவல் இரண்டு"],
            "caption": "தமிழ் செய்தி சுருக்கம் #IsmaNEWS",
            "hashtags": ["#IsmaNEWS", "#TamilNews"],
            "source_urls": [article.canonical_url],
            "requires_review": False,
            "ai_model": "mock-gemini",
        },
    )
    return summary


def _make_tamil_video_script(
    workspace: Workspace,
    articles: list[NewsArticle],
    language: str = "ta",
    target_seconds: int = 35,
) -> VideoScriptSchema:
    del workspace, language, target_seconds
    article = articles[0]
    return VideoScriptSchema(
        opening_hook="முக்கிய தமிழ் செய்தி",
        narration_script="இன்றைய சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தியின் முழு சுருக்கம்.",
        closing_message="மேலும் செய்திகளுக்கு IsmaNEWS ஐ பின்தொடரவும்.",
        scenes=[
            VideoScriptSceneSchema(
                article_id=str(article.id),
                headline="தமிழ் முக்கிய செய்தி",
                on_screen_text="முக்கிய தகவல்",
                narration_text="சரிபார்க்கப்பட்ட முதன்மை செய்தி விவரம்.",
                visual_instruction="Original Tamil Nadu category graphic background",
                duration_seconds=7.0,
                source_credit="Verified Wire",
            ),
            VideoScriptSceneSchema(
                article_id=str(article.id),
                headline="முக்கிய அம்சங்கள்",
                on_screen_text="செய்தி சுருக்கம்",
                narration_text="அதிகாரப்பூர்வ தகவல்கள் வெளியிடப்பட்டுள்ளன.",
                visual_instruction="Headline card with Tamil subtitles",
                duration_seconds=7.0,
                source_credit="Verified Wire",
            ),
            VideoScriptSceneSchema(
                article_id=str(article.id),
                headline="பின்னணி விவரம்",
                on_screen_text="முழு அறிக்கை",
                narration_text="இந்த விவகாரத்தின் முக்கிய பின்னணி இங்கே.",
                visual_instruction="Branded lower-third graphic panel",
                duration_seconds=7.0,
                source_credit="Verified Wire",
            ),
            VideoScriptSceneSchema(
                article_id=str(article.id),
                headline="IsmaNEWS சுருக்கம்",
                on_screen_text="IsmaNEWS தமிழ் செய்திகள்",
                narration_text="நம்பகமான தமிழ் செய்திகளுக்கு இணைந்திருங்கள்.",
                visual_instruction="ISMA TAMIL NEWS outro card",
                duration_seconds=7.0,
                source_credit="IsmaNEWS",
            ),
        ],
    )


def _make_media_draft_for_slot(
    ws: Workspace,
    slot: DailyReelSlot,
    *,
    language: str = "ta",
    post_type: str | None = None,
    approved_by: User | None = None,
    status: str = ContentDraft.Status.DRAFT,
) -> ContentDraft:
    effective_type = post_type or slot.post_type
    is_reel = effective_type == ContentDraft.PostType.REEL
    asset = MediaAsset.objects.create(
        workspace=ws,
        title=f"Rendered {effective_type}",
        asset_type=MediaAsset.AssetType.VIDEO if is_reel else MediaAsset.AssetType.IMAGE,
        url=(
            f"https://res.cloudinary.com/demo/video/upload/v1/reel_{uuid.uuid4().hex[:8]}.mp4"
            if is_reel
            else f"https://res.cloudinary.com/demo/image/upload/v1/img_{uuid.uuid4().hex[:8]}.jpg"
        ),
        storage_provider="cloudinary",
        mime_type="video/mp4" if is_reel else "image/jpeg",
        license_name="Original Graphic Render",
    )
    draft = ContentDraft.objects.create(
        workspace=ws,
        title=f"Slot Draft {slot.slot_time_ist}",
        post_type=effective_type,
        language=language,
        caption="சரிபார்க்கப்பட்ட தமிழ் செய்தி #IsmaNEWS",
        hashtags=["#IsmaNEWS", "#TamilNews"],
        source_attribution="Verified Wire",
        status=status,
        approved_by=approved_by,
        approved_at=timezone_now_fallback(slot.scheduled_for) if approved_by else None,
    )
    draft.media_assets.add(asset)
    if slot.article_id:
        draft.articles.add(slot.article)
    return draft


def timezone_now_fallback(dt: datetime) -> datetime:
    return dt - timedelta(minutes=15)


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    CONTAINER_PREPARE_LEAD_MINUTES=20,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
    MAX_VIDEOS_DAILY=12,
    MAX_IMAGES_DAILY=24,
    MAX_PUBLISH_PER_RUN=5,
)
def test_e2e_rolling_collection_render_container_due_live_promotion_publishes_once():
    _, ws, src, account = _make_workspace_setup(auto_24_7_enabled=True, auto_approve=True)
    # 2026-12-26 18:00 UTC == 23:30 IST -> prepares Dec 27 00:00 IST cycle
    prep_now = datetime(2026, 12, 26, 18, 0, 0, tzinfo=dt_timezone.utc)
    dec26_slots = ensure_daily_reel_slots(ws, slot_date_ist=date(2026, 12, 26))
    DailyReelSlot.objects.filter(id__in=[s.id for s in dec26_slots]).update(status=DailyReelSlot.Status.SKIPPED)

    for i in range(3):
        _make_article(ws, src, f"சரிபார்க்கப்பட்ட முக்கிய செய்தி {i + 1}", when_utc=prep_now - timedelta(minutes=10 + i), rank_score=95 - i)

    # 1. Rolling collection enqueued in live mode -> forces Tamil & disables legacy chain.
    collect_job, created, effective_dry_run = enqueue_daily_pipeline_for_workspace(
        ws,
        requested_dry_run=False,
        language="en",
        trigger_source="schedule",
        now=prep_now,
    )
    assert created is True
    assert effective_dry_run is False
    assert collect_job.payload["dry_run"] is False
    assert collect_job.payload["language"] == "ta"
    assert collect_job.payload["chain_legacy_media"] is False

    # 2. Prepare rolling cycle (1 Tamil Reel + 2 Tamil Images) with dry_run=False.
    with patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"), patch(
        "apps.publishing.daily_reels.discover_and_apply_licensed_image",
        side_effect=AssertionError("Wikimedia network call must not execute"),
    ), patch(
        "apps.ai_agents.services.summarize_article_with_gemini",
        side_effect=AssertionError("Gemini summary API must not execute"),
    ), patch(
        "apps.publishing.daily_reels._ensure_tamil_summary",
        side_effect=_make_tamil_summary,
    ), patch(
        "apps.ai_agents.services.generate_video_script",
        side_effect=_make_tamil_video_script,
    ):
        prep_res = prepare_cycle_content(ws, dry_run=False, now=prep_now)

    assert prep_res["prepared_count"] == 3
    assert prep_res["reels_prepared"] == 1
    assert prep_res["images_prepared"] == 2

    reel_slot = DailyReelSlot.objects.select_related("video_project", "article").get(
        workspace=ws,
        slot_date_ist=date(2026, 12, 27),
        cycle_index=1,
        post_type=ContentDraft.PostType.REEL,
    )
    assert reel_slot.scheduled_for > prep_now

    # 3. Complete Reel render BEFORE scheduled_for -> creates deferred dry-run pub:<sched.id> job.
    reel_draft = _make_media_draft_for_slot(ws, reel_slot, language="ta", post_type=ContentDraft.PostType.REEL)
    reel_slot = sync_slot_after_render(
        reel_slot.video_project,
        reel_draft,
        slot_id=str(reel_slot.id),
        dry_run=False,
        now=prep_now,
    )
    assert reel_slot is not None
    assert reel_slot.status == DailyReelSlot.Status.READY
    sched = reel_slot.scheduled_post
    assert sched is not None

    pub_job = AutomationJob.objects.get(idempotency_key=f"pub:{sched.id}")
    original_job_id = pub_job.id
    assert pub_job.payload["dry_run"] is True
    assert pub_job.payload["live_publish_authorized"] is False
    assert pub_job.payload["deferred_until_due"] is True
    assert pub_job.payload["explicit_dry_run"] is False

    # 4. Pre-create Instagram Reel container 10 minutes before slot time (no media_publish call!).
    ig_user_id = account.ig_user_id
    graph_calls: list[tuple[str, str]] = []

    def _fake_graph_request(method: str, url: str, **kwargs):
        del kwargs
        path = urlsplit(url).path.rstrip("/")
        m = method.upper()
        graph_calls.append((m, path))
        if m == "GET" and path.endswith(f"/{ig_user_id}/content_publishing_limit"):
            return _make_response(
                200,
                {"data": [{"quota_usage": 0, "config": {"quota_total": 50, "quota_duration": 86400}}]},
            )
        if m == "POST" and path.endswith(f"/{ig_user_id}/media"):
            return _make_response(200, {"id": "container_e2e_1"})
        if m == "GET" and path.endswith("/container_e2e_1"):
            return _make_response(200, {"status_code": "FINISHED"})
        if m == "POST" and path.endswith(f"/{ig_user_id}/media_publish"):
            return _make_response(200, {"id": "ig_media_e2e_1"})
        if m == "GET" and path.endswith("/ig_media_e2e_1"):
            return _make_response(200, {"permalink": "https://www.instagram.com/reel/E2E1/"})
        raise AssertionError(f"Unexpected Graph API request: {m} {url}")

    container_now = sched.scheduled_for - timedelta(minutes=10)
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=_make_response(200, content_type="video/mp4")), \
         patch("apps.instagram.client.requests.request", side_effect=_fake_graph_request):
        prep_container_res = execute_due_scheduled_publishes(now=container_now, prepare_containers=True)

    assert prep_container_res["containers_prepared"] == 1, (
        f"Expected 1 prepared container, got {prep_container_res['containers_prepared']}; "
        f"results={prep_container_res.get('results')} reason={prep_container_res.get('reason')}"
    )
    assert prep_container_res["published_count"] == 0
    sched.refresh_from_db()
    reel_slot.refresh_from_db()
    assert sched.ig_container_id == "container_e2e_1"
    assert reel_slot.status == DailyReelSlot.Status.CONTAINER_READY
    assert not any(path.endswith("/media_publish") for _, path in graph_calls)

    # 5. At due time: read-only queue readiness reports due_live_ready=1 & jobs_needing_live_promotion=1
    #    WITHOUT mutating the queued AutomationJob.
    due_now = sched.scheduled_for + timedelta(seconds=30)
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        readiness = get_queue_readiness(now=due_now)
    assert readiness["publishing"]["due_live_ready"] == 1, f"Unexpected readiness={readiness.get('publishing')}"
    assert readiness["publishing"]["jobs_needing_live_promotion"] == 1, (
        f"Unexpected readiness={readiness.get('publishing')}"
    )
    pub_job.refresh_from_db()
    assert pub_job.payload["dry_run"] is True
    assert pub_job.status == AutomationJob.Status.QUEUED

    # 6. Execute due publish: promotes SAME pub:<sched.id> job, REUSES container_e2e_1, publishes ONCE.
    graph_calls.clear()
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=_make_response(200, content_type="video/mp4")), \
         patch("apps.instagram.client.requests.request", side_effect=_fake_graph_request):
        live_res = execute_due_scheduled_publishes(now=due_now, prepare_containers=False)
        # Re-run to verify idempotency (zero duplicate publishes or jobs)
        second_res = execute_due_scheduled_publishes(now=due_now + timedelta(minutes=1), prepare_containers=False)
        sync_stats = sync_due_scheduled_publish_jobs(now=due_now + timedelta(minutes=1), only_scheduled_id=str(sched.id))

    assert live_res["jobs_promoted"] == 1
    assert live_res["published_count"] == 1
    assert live_res["results"][0]["reused_container"] is True
    assert live_res["results"][0]["ig_container_id"] == "container_e2e_1"
    assert not any(m == "POST" and path.endswith("/media") for m, path in graph_calls)  # reused container!
    assert sum(1 for m, path in graph_calls if m == "POST" and path.endswith("/media_publish")) == 1
    assert second_res["published_count"] == 0
    assert sync_stats["jobs_created"] == 0

    # Verify DB state: exact same job promoted and completed; exactly 1 PublishedPost.
    assert AutomationJob.objects.filter(idempotency_key=f"pub:{sched.id}").count() == 1
    pub_job.refresh_from_db()
    assert pub_job.id == original_job_id
    assert pub_job.status == AutomationJob.Status.COMPLETED
    assert pub_job.payload["dry_run"] is False
    assert pub_job.payload["live_publish_authorized"] is True
    assert pub_job.payload["promoted_to_live_at"]
    assert pub_job.attempts == 1
    assert PublishedPost.objects.filter(draft=reel_draft).count() == 1
    sched.refresh_from_db()
    reel_slot.refresh_from_db()
    assert sched.status == ContentDraft.Status.PUBLISHED
    assert reel_slot.status == DailyReelSlot.Status.PUBLISHED


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
)
def test_explicit_dry_run_preserved_prefix_slot_recovers_and_english_legacy_blocked():
    owner, ws, src, account = _make_workspace_setup(auto_24_7_enabled=True, auto_approve=True)
    target_date = date(2026, 12, 27)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    img_slot_1 = next(s for s in slots if s.post_type == ContentDraft.PostType.IMAGE)
    img_slot_2 = [s for s in slots if s.post_type == ContentDraft.PostType.IMAGE][1]
    due_now = max(img_slot_1.scheduled_for, img_slot_2.scheduled_for) + timedelta(minutes=2)

    art1 = _make_article(ws, src, "Tamil Slot Story 1", when_utc=due_now - timedelta(hours=1))
    art2 = _make_article(ws, src, "Tamil Slot Story 2", when_utc=due_now - timedelta(hours=1))
    art3 = _make_article(ws, src, "English Legacy Story", when_utc=due_now - timedelta(hours=1), language="en")

    # Case A: Pre-fix stuck automated DailyReelSlot job (no deferred_until_due / no explicit_dry_run)
    img_slot_1.article = art1
    img_slot_1.save(update_fields=["article", "updated_at"])
    draft1 = _make_media_draft_for_slot(
        ws,
        img_slot_1,
        language="ta",
        status=ContentDraft.Status.SCHEDULED,
    )
    sched1 = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft1,
        instagram_account=account,
        scheduled_for=img_slot_1.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"prefix_sched_{uuid.uuid4().hex}",
    )
    img_slot_1.scheduled_post = sched1
    img_slot_1.draft = draft1
    img_slot_1.status = DailyReelSlot.Status.READY
    img_slot_1.save()
    prefix_job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.PUBLISH_POST,
        idempotency_key=f"pub:{sched1.id}",
        payload={
            "scheduled_post_id": str(sched1.id),
            "dry_run": True,
            "live_publish_authorized": False,
            "scheduled_for": sched1.scheduled_for.isoformat(),
        },
        status=AutomationJob.Status.QUEUED,
        run_after=sched1.scheduled_for,
    )

    # Case B: Explicitly requested dry-run job MUST NOT promote or publish live.
    img_slot_2.article = art2
    img_slot_2.save(update_fields=["article", "updated_at"])
    draft2 = _make_media_draft_for_slot(
        ws,
        img_slot_2,
        language="ta",
        status=ContentDraft.Status.SCHEDULED,
    )
    sched2 = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft2,
        instagram_account=account,
        scheduled_for=img_slot_2.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"expdry_sched_{uuid.uuid4().hex}",
    )
    img_slot_2.scheduled_post = sched2
    img_slot_2.draft = draft2
    img_slot_2.status = DailyReelSlot.Status.READY
    img_slot_2.save()
    expdry_job, _, _ = ensure_publish_job_for_scheduled_post(
        sched2,
        now=due_now,
        sync_existing=True,
        explicit_dry_run=True,
    )
    assert expdry_job is not None
    assert expdry_job.payload["explicit_dry_run"] is True

    # Case C: Legacy automatic English non-slot image post MUST remain blocked.
    en_asset = MediaAsset.objects.create(
        workspace=ws,
        title="Legacy EN Image",
        asset_type=MediaAsset.AssetType.IMAGE,
        url=f"https://res.cloudinary.com/demo/image/upload/v1/en_{uuid.uuid4().hex[:8]}.jpg",
        storage_provider="cloudinary",
        mime_type="image/jpeg",
        license_name="Original Graphic Render",
    )
    en_draft = ContentDraft.objects.create(
        workspace=ws,
        title="Legacy Automatic English Image",
        post_type=ContentDraft.PostType.IMAGE,
        language="en",
        caption="English news #News",
        status=ContentDraft.Status.SCHEDULED,
        approved_by=None,
    )
    en_draft.media_assets.add(en_asset)
    en_draft.articles.add(art3)
    en_sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=en_draft,
        instagram_account=account,
        scheduled_for=img_slot_1.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"legacy_en_{uuid.uuid4().hex}",
    )

    # Case D: Ambiguous non-slot dry-run job lacking explicit_dry_run AND deferred_until_due MUST NOT promote.
    ambig_draft = ContentDraft.objects.create(
        workspace=ws,
        title="Ambiguous Non-Slot Manual Draft",
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        caption="Manual post #IsmaNEWS",
        status=ContentDraft.Status.SCHEDULED,
        approved_by=owner,
        approved_at=due_now - timedelta(minutes=20),
    )
    ambig_asset = MediaAsset.objects.create(
        workspace=ws,
        title="Ambiguous Asset",
        asset_type=MediaAsset.AssetType.IMAGE,
        url=f"https://res.cloudinary.com/demo/image/upload/v1/ambig_{uuid.uuid4().hex[:8]}.jpg",
        storage_provider="cloudinary",
        mime_type="image/jpeg",
        license_name="Original Graphic Render",
    )
    ambig_draft.media_assets.add(ambig_asset)
    ambig_sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=ambig_draft,
        instagram_account=account,
        scheduled_for=img_slot_1.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"ambig_sched_{uuid.uuid4().hex}",
    )
    ambig_job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.PUBLISH_POST,
        idempotency_key=f"pub:{ambig_sched.id}",
        payload={
            "scheduled_post_id": str(ambig_sched.id),
            "dry_run": True,
            "live_publish_authorized": False,
        },
        status=AutomationJob.Status.QUEUED,
        run_after=img_slot_1.scheduled_for,
    )

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        q_report = inspect_publish_queue(now=due_now)
        by_id = {item["scheduled_post_id"]: item for item in q_report["items"]}
        item1 = by_id[str(sched1.id)]
        item2 = by_id[str(sched2.id)]
        item_ambig = by_id[str(ambig_sched.id)]
        item_en = by_id[str(en_sched.id)]
        assert item1["needs_live_promotion"] is True, f"sched1 unexpected queue item={item1}"
        assert item2["needs_live_promotion"] is False, f"sched2 unexpected queue item={item2}"
        assert item2["explicit_dry_run"] is True, f"sched2 unexpected queue item={item2}"
        assert item_ambig["needs_live_promotion"] is False, f"ambig_sched unexpected queue item={item_ambig}"
        assert item_en["eligible_for_live"] is False, f"en_sched unexpected queue item={item_en}"

        stats = sync_due_scheduled_publish_jobs(now=due_now)

    prefix_job.refresh_from_db()
    expdry_job.refresh_from_db()
    ambig_job.refresh_from_db()
    assert stats["jobs_promoted"] == 1
    assert prefix_job.payload["dry_run"] is False
    assert prefix_job.payload["live_publish_authorized"] is True
    assert expdry_job.payload["dry_run"] is True
    assert expdry_job.payload["live_publish_authorized"] is False
    assert ambig_job.payload["dry_run"] is True
    assert ambig_job.payload["live_publish_authorized"] is False

    # WorkerEnqueueNextView blocks legacy English render_image in rolling 24/7 mode.
    api = APIClient()
    r = api.post(
        f"/api/v1/automation/internal/jobs/{prefix_job.id}/enqueue-next/",
        {"job_type": "render_image", "payload": {"language": "en"}},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert r.status_code == 200
    assert r.data["created"] is False
    assert r.data["skipped"] is True

    # Ensure daily quota exhaustion blocks live promotion even when due.
    for i in range(24):
        d = ContentDraft.objects.create(
            workspace=ws,
            title=f"Quota Img {i}",
            post_type=ContentDraft.PostType.IMAGE,
            language="ta",
            caption="Quota",
            status=ContentDraft.Status.PUBLISHED,
            approved_by=owner,
            approved_at=due_now - timedelta(minutes=30),
        )
        PublishedPost.objects.create(
            workspace=ws,
            draft=d,
            instagram_account=account,
            post_type=ContentDraft.PostType.IMAGE,
            ig_media_id=f"ig_q_{uuid.uuid4().hex[:12]}",
            permalink=f"https://instagram.com/p/{uuid.uuid4().hex[:8]}/",
            published_at=due_now - timedelta(seconds=10 + i),
        )

    prefix_job.payload = {
        "scheduled_post_id": str(sched1.id),
        "dry_run": True,
        "live_publish_authorized": False,
        "deferred_until_due": True,
        "explicit_dry_run": False,
    }
    prefix_job.save(update_fields=["payload", "updated_at"])
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        _, _, quota_blockers = ensure_publish_job_for_scheduled_post(sched1, now=due_now, sync_existing=True)
    prefix_job.refresh_from_db()
    assert any("cap reached" in b.lower() for b in quota_blockers)
    assert prefix_job.payload["dry_run"] is True
    assert prefix_job.payload["live_publish_authorized"] is False
