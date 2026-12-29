"""
Regression tests verifying that rolling 24/7 mode (auto_24_7_enabled=True):
- Produces and schedules only 1 Tamil Reel + 2 Tamil image posts per 2-hour cycle.
- Routes automatic content exclusively through the 3 designated DailyReelSlot rows.
- Disables legacy bulk image, carousel, and automatic English generation/scheduling.
- Prevents the same story from being scheduled by both rolling and legacy pipelines.
- Blocks automatic non-slot legacy publishing at preflight, container-prep, and execution.
- Preserves manually created/human-approved posts and legacy FIXED_BATCHES workspaces.

All external calls (Gemini, Wikimedia, TTS, Cloudinary, Instagram HTTP) are mocked.

Run in Django test environment:
  pytest tests/test_rolling_24_7_no_duplicate_publishing.py -v
"""
from __future__ import annotations

import importlib
import sys
import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.ai_agents.services import VideoScriptSceneSchema, VideoScriptSchema
from apps.automation.models import AutomationJob
from apps.automation.services import enqueue_daily_pipeline_for_workspace
from apps.instagram.client import (
    InstagramAPIError,
    check_rolling_24_7_publish_safeguard,
    execute_scheduled_publish,
    preflight_scheduled_publish,
    prepare_ig_container_for_scheduled_post,
)
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.daily_reels import (
    ensure_daily_reel_slots,
    execute_due_scheduled_publishes,
    prepare_cycle_content,
    prepare_daily_batch_reels,
    select_batch_articles,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace, WorkspaceMember

REPO_ROOT = str(Path(__file__).resolve().parents[2])
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

WORKER_TOKEN = "test-worker-token-rolling-no-dup-secret"


def _make_workspace(
    name: str,
    *,
    auto_24_7_enabled: bool = True,
    schedule_mode: str = Workspace.ScheduleMode.ROLLING_24_7,
    automation_mode: str = Workspace.AutomationMode.AUTOMATIC,
    preferred_languages: list[str] | None = None,
) -> tuple[User, Workspace, NewsSource, InstagramAccount]:
    owner = User.objects.create_user(
        email=f"rnodup-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name=name,
        owner=owner,
        schedule_mode=schedule_mode,
        cycle_interval_minutes=120,
        cycle_start_time_ist="00:00",
        image_post_offset_1_minutes=5,
        image_post_offset_2_minutes=10,
        auto_24_7_enabled=auto_24_7_enabled,
        auto_reel_pipeline_enabled=True,
        automation_mode=automation_mode,
        automation_paused=False,
        preferred_languages=preferred_languages if preferred_languages is not None else ["ta", "en"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    src = NewsSource.objects.create(
        workspace=ws,
        name=f"{name} RSS",
        url=f"https://example.org/{uuid.uuid4().hex[:8]}/rss.xml",
        source_type=NewsSource.SourceType.RSS,
        enabled=True,
        language="ta",
    )
    account = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"isma_{uuid.uuid4().hex[:6]}",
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
    rank_score: float = 90.0,
    content_hash: str | None = None,
    language: str = "ta",
) -> NewsArticle:
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=f"https://news.example.org/{uuid.uuid4().hex[:10]}",
        content_hash=content_hash or (uuid.uuid4().hex + uuid.uuid4().hex),
        publisher_name="Verified Wire",
        excerpt=f"சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தி சுருக்கம்: {title}" if language == "ta" else f"Verified excerpt for {title}",
        category="Tamil Nadu",
        language=language,
        published_at=when_utc,
        verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        rank_score=rank_score,
    )


def _make_asset(ws: Workspace, *, asset_type: str = MediaAsset.AssetType.IMAGE) -> MediaAsset:
    ext = "mp4" if asset_type == MediaAsset.AssetType.VIDEO else "jpg"
    mime = "video/mp4" if asset_type == MediaAsset.AssetType.VIDEO else "image/jpeg"
    res_type = "video" if asset_type == MediaAsset.AssetType.VIDEO else "image"
    return MediaAsset.objects.create(
        workspace=ws,
        title=f"Verified {asset_type} asset",
        asset_type=asset_type,
        url=f"https://res.cloudinary.com/demo/{res_type}/upload/v1/test_{uuid.uuid4().hex[:8]}.{ext}",
        storage_provider="cloudinary",
        mime_type=mime,
        license_name="Original Graphic Render",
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
        narration_script="இன்றைய சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தியின் சுருக்கம்.",
        closing_message="மேலும் செய்திகளுக்கு IsmaNEWS ஐ பின்தொடரவும்.",
        scenes=[
            VideoScriptSceneSchema(
                article_id=str(article.id),
                headline="தமிழ் முக்கிய செய்தி",
                on_screen_text="முக்கிய தகவல்",
                narration_text="சரிபார்க்கப்பட்ட முதன்மை செய்தி விவரம்.",
                visual_instruction="Original Tamil Nadu category graphic background",
                duration_seconds=7.0,
                source_credit=article.publisher_name or "Verified Wire",
            ),
            VideoScriptSceneSchema(
                article_id=str(article.id),
                headline="முக்கிய அம்சங்கள்",
                on_screen_text="செய்தி சுருக்கம்",
                narration_text="அதிகாரப்பூர்வ தகவல்கள் வெளியிடப்பட்டுள்ளன.",
                visual_instruction="Headline card with Tamil subtitles",
                duration_seconds=7.0,
                source_credit=article.publisher_name or "Verified Wire",
            ),
            VideoScriptSceneSchema(
                article_id=str(article.id),
                headline="பின்னணி விவரம்",
                on_screen_text="முழு அறிக்கை",
                narration_text="இந்த விவகாரத்தின் முக்கிய பின்னணி இங்கே.",
                visual_instruction="Branded lower-third graphic panel",
                duration_seconds=7.0,
                source_credit=article.publisher_name or "Verified Wire",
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


def _make_scheduled_post(
    ws: Workspace,
    account: InstagramAccount,
    *,
    post_type: str,
    language: str,
    scheduled_for: datetime,
    approved_by: User | None = None,
    articles: list[NewsArticle] | None = None,
    title: str = "Test Draft",
    status: str = ContentDraft.Status.SCHEDULED,
) -> tuple[ContentDraft, ScheduledPost]:
    asset_type = MediaAsset.AssetType.VIDEO if post_type == ContentDraft.PostType.REEL else MediaAsset.AssetType.IMAGE
    asset = _make_asset(ws, asset_type=asset_type)
    draft = ContentDraft.objects.create(
        workspace=ws,
        title=title,
        post_type=post_type,
        language=language,
        caption="Verified news update #IsmaNEWS",
        hashtags=["#IsmaNEWS"],
        source_attribution="Verified Wire",
        status=status,
        approved_by=approved_by,
        approved_at=scheduled_for - timedelta(minutes=10) if approved_by else None,
    )
    draft.media_assets.add(asset)
    if articles:
        draft.articles.set(articles)
    scheduled = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=account,
        scheduled_for=scheduled_for,
        status=status,
        idempotency_key=f"test_sched_{uuid.uuid4().hex}",
    )
    return draft, scheduled


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
    MAX_VIDEOS_DAILY=12,
    MAX_IMAGES_DAILY=24,
    DRY_RUN=True,
)
def test_complete_rolling_cycle_creates_only_one_tamil_reel_and_two_tamil_images():
    _, ws, src, _ = _make_workspace("IsmaNEWS Rolling Cycle", preferred_languages=["en", "ta"])
    check_now = datetime(2026, 12, 26, 18, 0, 0, tzinfo=dt_timezone.utc)  # 23:30 IST -> prepares Dec 27 00:00 IST
    dec26_slots = ensure_daily_reel_slots(ws, slot_date_ist=date(2026, 12, 26))
    DailyReelSlot.objects.filter(id__in=[s.id for s in dec26_slots]).update(status=DailyReelSlot.Status.SKIPPED)

    for i in range(5):
        _make_article(ws, src, f"தமிழ் சுழற்சி செய்தி {i + 1}", when_utc=check_now - timedelta(minutes=10 + i), rank_score=95 - i)

    # 1. Enqueue pipeline even when caller requests English — rolling 24/7 forces Tamil and disables legacy chain.
    job, created, _ = enqueue_daily_pipeline_for_workspace(
        ws,
        requested_dry_run=True,
        language="en",
        trigger_source="schedule",
        now=check_now,
    )
    assert created is True
    assert job.payload["language"] == "ta"
    assert job.payload["rolling_24_7"] is True
    assert job.payload["chain_legacy_media"] is False

    # 2. Verify news_worker processes collect_news -> verify_and_rank (ta) -> prepare_daily_reels ONLY.
    news_worker = importlib.import_module("workers.news_worker")
    claimed_jobs = [
        {
            "id": str(job.id),
            "workspace_id": str(ws.id),
            "job_type": "collect_news",
            "payload": dict(job.payload),
            "rolling_24_7": True,
            "workspace_auto_24_7_enabled": True,
            "workspace_schedule_mode": "rolling_24_7",
        },
        {
            "id": str(uuid.uuid4()),
            "workspace_id": str(ws.id),
            "job_type": "verify_and_rank",
            "payload": {
                "dry_run": True,
                "chain_pipeline": True,
                "rolling_24_7": True,
                "chain_legacy_media": False,
                "language": "ta",
                "limit": 10,
                "schedule": False,
            },
            "rolling_24_7": True,
            "workspace_auto_24_7_enabled": True,
            "workspace_schedule_mode": "rolling_24_7",
        },
        None,
    ]
    mock_client = MagicMock()
    mock_client.token = "tok"
    mock_client.claim_job.side_effect = claimed_jobs
    mock_client.execute_job.side_effect = [
        {"succeeded": True, "result": {"collected": 5}},
        {"succeeded": True, "result": {"selected_count": 5}},
    ]
    mock_client.enqueue_downstream_job.return_value = {"job_id": "verify-job-id"}
    mock_client.prepare_daily_reels.return_value = {"dry_run": True, "total_prepared": 3}

    with patch.object(news_worker, "WorkerClient", return_value=mock_client), patch.dict(
        "os.environ", {"DRY_RUN": "true", "TRIGGER_DAILY_PIPELINE": "false"}, clear=False
    ):
        news_worker.main()

    assert mock_client.prepare_daily_reels.call_count == 1
    enqueued_types = [call.args[1] for call in mock_client.enqueue_downstream_job.call_args_list]
    assert enqueued_types == ["verify_and_rank"]
    verify_payload = mock_client.enqueue_downstream_job.call_args_list[0].args[2]
    assert verify_payload["language"] == "ta"
    assert verify_payload["rolling_24_7"] is True
    assert "render_image" not in enqueued_types
    assert "render_carousel" not in enqueued_types
    assert "render_video" not in enqueued_types

    # 3. Run real prepare_cycle_content (and confirm legacy prepare_daily_batch_reels delegates cleanly).
    with patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"), patch(
        "apps.publishing.daily_reels.discover_and_apply_licensed_image",
        side_effect=AssertionError("Wikimedia network call must not execute in unit tests"),
    ), patch(
        "apps.ai_agents.services.summarize_article_with_gemini",
        side_effect=AssertionError("Real Gemini summary API must not execute in unit tests"),
    ), patch(
        "apps.publishing.daily_reels._ensure_tamil_summary",
        side_effect=_make_tamil_summary,
    ), patch(
        "apps.ai_agents.services.generate_video_script",
        side_effect=_make_tamil_video_script,
    ):
        res = prepare_daily_batch_reels(ws, batch="morning", dry_run=True, now=check_now)

    assert res["prepared_count"] == 3
    assert res["reels_prepared"] == 1
    assert res["images_prepared"] == 2

    cycle_slots = list(
        DailyReelSlot.objects.filter(
            workspace=ws,
            slot_date_ist=date(2026, 12, 27),
            cycle_index=1,
        ).order_by("slot_index")
    )
    assert len(cycle_slots) == 3
    assert [s.post_type for s in cycle_slots] == [
        ContentDraft.PostType.REEL,
        ContentDraft.PostType.IMAGE,
        ContentDraft.PostType.IMAGE,
    ]
    assert len({s.article_id for s in cycle_slots}) == 3  # 3 distinct stories

    media_jobs = list(
        AutomationJob.objects.filter(
            workspace=ws,
            job_type__in=[
                AutomationJob.JobType.RENDER_VIDEO,
                AutomationJob.JobType.RENDER_IMAGE,
                AutomationJob.JobType.RENDER_CAROUSEL,
            ],
        )
    )
    assert len(media_jobs) == 3
    assert sum(1 for j in media_jobs if j.job_type == AutomationJob.JobType.RENDER_VIDEO) == 1
    assert sum(1 for j in media_jobs if j.job_type == AutomationJob.JobType.RENDER_IMAGE) == 2
    assert sum(1 for j in media_jobs if j.job_type == AutomationJob.JobType.RENDER_CAROUSEL) == 0
    for j in media_jobs:
        assert j.payload.get("language") == "ta"
        assert j.payload.get("daily_reel_slot_id") in {str(s.id) for s in cycle_slots}
        assert not j.payload.get("chain_carousel")
        assert not j.payload.get("chain_video")


def test_image_and_video_workers_skip_legacy_carousel_nonslot_and_english_in_rolling_mode():
    image_worker = importlib.import_module("workers.image_worker")
    video_worker = importlib.import_module("workers.video_worker")

    rolling_ctx = {
        "workspace": {
            "id": "ws-1",
            "name": "IsmaNEWS",
            "auto_24_7_enabled": True,
            "schedule_mode": "rolling_24_7",
            "rolling_24_7": True,
            "preferred_languages": ["en", "ta"],
        },
        "brand_kit": {"brand_name": "IsmaNEWS"},
        "template": {},
        "articles": [{"id": "art-1", "title": "Story", "headline": "தலைப்பு", "summary": "சுருக்கம்", "text_only_approved": True}],
        "video_project": {},
        "scenes": [],
        "voice_config": {},
    }

    cases = [
        ("render_carousel", {"daily_reel_slot_id": "slot-1", "language": "ta", "dry_run": True}),
        ("render_image", {"language": "ta", "dry_run": True}),
        ("render_image", {"daily_reel_slot_id": "slot-1", "language": "en", "dry_run": True}),
    ]
    for job_type, payload in cases:
        client = MagicMock()
        client.fetch_job_context.return_value = rolling_ctx
        with patch.object(image_worker, "_require_cloudinary_config", return_value={}), patch.object(
            image_worker, "_upload_image_to_cloudinary", side_effect=AssertionError("Must not upload")
        ):
            image_worker._process_job(
                client,
                {"id": f"job-{job_type}", "job_type": job_type, "payload": payload},
            )
        assert client.register_media_asset.call_count == 0
        assert client.create_draft_and_schedule.call_count == 0
        assert client.enqueue_downstream_job.call_count == 0
        assert client.complete.call_count == 1
        assert client.complete.call_args.kwargs["succeeded"] is True
        assert client.complete.call_args.kwargs["result"]["skipped"] is True

    # Video worker skips unlinked legacy render and English slot render.
    video_cases = [
        {"language": "ta", "dry_run": True},
        {"daily_reel_slot_id": "slot-reel", "language": "en", "dry_run": True},
    ]
    for payload in video_cases:
        client = MagicMock()
        client.fetch_job_context.return_value = rolling_ctx
        with patch.object(video_worker, "_require_cloudinary_config", return_value={}), patch.object(
            video_worker, "upload_to_cloudinary", side_effect=AssertionError("Must not upload")
        ) as mock_vid_upload:
            video_worker._process_video_job(
                client,
                {"id": "job-vid", "job_type": "render_video", "payload": payload},
            )
        assert mock_vid_upload.call_count == 0
        assert client.register_media_asset.call_count == 0
        assert client.create_draft_and_schedule.call_count == 0
        assert client.enqueue_downstream_job.call_count == 0
        assert client.complete.call_count == 1
        assert client.complete.call_args.kwargs["succeeded"] is True
        assert client.complete.call_args.kwargs["result"]["skipped"] is True


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
)
def test_worker_endpoints_block_legacy_carousel_nonslot_english_and_duplicate_stories():
    owner, ws, src, account = _make_workspace("Endpoints Guard WS")
    now_utc = datetime(2026, 12, 27, 6, 0, 0, tzinfo=dt_timezone.utc)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=date(2026, 12, 27))
    img_slot = next(s for s in slots if s.post_type == ContentDraft.PostType.IMAGE)

    parent = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.VERIFY_AND_RANK,
        idempotency_key=f"parent_{uuid.uuid4().hex}",
        payload={"dry_run": True},
        status=AutomationJob.Status.LEASED,
        run_after=now_utc,
    )
    api = APIClient()
    auth = {"HTTP_AUTHORIZATION": f"Bearer {WORKER_TOKEN}"}

    # WorkerEnqueueNextView blocks carousel, non-slot image, non-slot video, and English slot image.
    r_carousel = api.post(
        f"/api/v1/automation/internal/jobs/{parent.id}/enqueue-next/",
        {"job_type": "render_carousel", "payload": {"language": "ta"}},
        format="json",
        **auth,
    )
    assert r_carousel.status_code == 200
    assert r_carousel.data["created"] is False
    assert r_carousel.data["skipped"] is True

    r_nonslot_img = api.post(
        f"/api/v1/automation/internal/jobs/{parent.id}/enqueue-next/",
        {"job_type": "render_image", "payload": {"language": "ta"}},
        format="json",
        **auth,
    )
    assert r_nonslot_img.data["created"] is False
    assert r_nonslot_img.data["skipped"] is True

    r_en_slot_img = api.post(
        f"/api/v1/automation/internal/jobs/{parent.id}/enqueue-next/",
        {"job_type": "render_image", "payload": {"daily_reel_slot_id": str(img_slot.id), "language": "en"}},
        format="json",
        **auth,
    )
    assert r_en_slot_img.data["created"] is False
    assert r_en_slot_img.data["skipped"] is True

    # Valid Tamil slot-linked render_image IS allowed and strips chain_carousel / chain_video.
    r_ok_img = api.post(
        f"/api/v1/automation/internal/jobs/{parent.id}/enqueue-next/",
        {
            "job_type": "render_image",
            "payload": {
                "daily_reel_slot_id": str(img_slot.id),
                "language": "ta",
                "chain_carousel": True,
                "chain_video": True,
            },
        },
        format="json",
        **auth,
    )
    assert r_ok_img.status_code == 200
    assert r_ok_img.data["created"] is True
    created_img_job = AutomationJob.objects.get(id=r_ok_img.data["job_id"])
    assert created_img_job.payload["chain_carousel"] is False
    assert created_img_job.payload["chain_video"] is False
    assert created_img_job.payload["language"] == "ta"

    # WorkerCreateDraftView refuses to auto-schedule non-slot, carousel, English, and duplicate-story drafts.
    art_shared = _make_article(ws, src, "Shared Story", when_utc=now_utc - timedelta(minutes=20))
    _make_scheduled_post(
        ws,
        account,
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        scheduled_for=now_utc + timedelta(hours=1),
        approved_by=owner,
        articles=[art_shared],
        title="Existing Manual Post",
    )
    asset = _make_asset(ws, asset_type=MediaAsset.AssetType.IMAGE)

    bad_payloads = [
        {"title": "Legacy Non-Slot", "post_type": "image", "language": "ta", "schedule": True, "dry_run": False, "media_asset_ids": [str(asset.id)]},
        {"title": "Legacy Empty Slot", "post_type": "image", "language": "ta", "daily_reel_slot_id": "", "schedule": True, "dry_run": False, "media_asset_ids": [str(asset.id)]},
        {"title": "Legacy Unknown Slot", "post_type": "image", "language": "ta", "daily_reel_slot_id": str(uuid.uuid4()), "schedule": True, "dry_run": False, "media_asset_ids": [str(asset.id)]},
        {"title": "Slot Carousel", "post_type": "carousel", "language": "ta", "daily_reel_slot_id": str(img_slot.id), "schedule": True, "dry_run": False, "media_asset_ids": [str(asset.id)]},
        {"title": "Slot English", "post_type": "image", "language": "en", "daily_reel_slot_id": str(img_slot.id), "schedule": True, "dry_run": False, "media_asset_ids": [str(asset.id)]},
        {"title": "Slot Dup Story", "post_type": "image", "language": "ta", "daily_reel_slot_id": str(img_slot.id), "article_ids": [str(art_shared.id)], "schedule": True, "dry_run": False, "media_asset_ids": [str(asset.id)]},
    ]
    for body in bad_payloads:
        resp = api.post(
            f"/api/v1/automation/internal/jobs/{created_img_job.id}/create-draft/",
            body,
            format="json",
            **auth,
        )
        assert resp.status_code == 201, f"{body['title']}: status={resp.status_code} data={resp.data}"
        assert resp.data["scheduled_post_id"] is None, f"{body['title']}: data={resp.data}"
        assert resp.data["status"] == ContentDraft.Status.AWAITING_REVIEW, f"{body['title']}: data={resp.data}"
        assert resp.data["auto_publish_blocked_reason"], f"{body['title']}: empty blocker reason, data={resp.data}"
    img_slot.refresh_from_db()
    assert img_slot.scheduled_post_id is None
    assert img_slot.draft_id is None

    # Confirm WorkerJobContextView defaults to Tamil and includes rolling_24_7 flag.
    ctx_resp = api.get(f"/api/v1/automation/internal/jobs/{parent.id}/context/", **auth)
    assert ctx_resp.status_code == 200
    assert ctx_resp.data["workspace"]["rolling_24_7"] is True
    assert ctx_resp.data["workspace"]["auto_24_7_enabled"] is True


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
)
def test_select_batch_articles_and_publish_safeguards_prevent_duplicates_and_legacy_autopublish():
    owner, ws, src, account = _make_workspace("Safeguard WS")
    now_utc = datetime(2026, 12, 27, 6, 0, 0, tzinfo=dt_timezone.utc)
    shared_hash = uuid.uuid4().hex + uuid.uuid4().hex

    art_sched = _make_article(ws, src, "Already Scheduled", when_utc=now_utc - timedelta(minutes=10), rank_score=99)
    art_pub = _make_article(ws, src, "Already Published", when_utc=now_utc - timedelta(minutes=12), rank_score=98, content_hash=shared_hash)
    art_pub_copy = _make_article(ws, src, "Already Published Copy", when_utc=now_utc - timedelta(minutes=14), rank_score=97, content_hash=shared_hash)
    art_fresh = _make_article(ws, src, "Fresh Story", when_utc=now_utc - timedelta(minutes=16), rank_score=90)

    # Seed scheduled legacy post (unapproved automatic) and published post.
    _, legacy_sched = _make_scheduled_post(
        ws,
        account,
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        scheduled_for=now_utc - timedelta(minutes=1),
        approved_by=None,
        articles=[art_sched],
        title="Legacy Auto Unapproved",
    )
    pub_draft, _ = _make_scheduled_post(
        ws,
        account,
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        scheduled_for=now_utc - timedelta(minutes=30),
        approved_by=owner,
        articles=[art_pub],
        title="Already Published Post",
        status=ContentDraft.Status.PUBLISHED,
    )
    PublishedPost.objects.create(
        workspace=ws,
        draft=pub_draft,
        instagram_account=account,
        post_type=ContentDraft.PostType.IMAGE,
        ig_media_id=f"ig_{uuid.uuid4().hex[:12]}",
        permalink=f"https://instagram.com/p/{uuid.uuid4().hex[:8]}/",
        published_at=now_utc - timedelta(minutes=25),
    )

    # select_batch_articles must skip scheduled, published, and duplicate-hash copy.
    selected = select_batch_articles(ws, "rolling", limit=5, now=now_utc)
    assert [a.id for a in selected] == [art_fresh.id]

    # Automatic non-slot legacy post blocked by safeguard, preflight, execute_scheduled_publish, and sweep.
    ok, reason = check_rolling_24_7_publish_safeguard(legacy_sched)
    assert ok is False
    assert "legacy pipeline" in reason.lower()

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        preflight = preflight_scheduled_publish(
            legacy_sched,
            payload_dry_run=False,
            live_publish_authorized=True,
            check_schedule_time=True,
            now=now_utc,
        )
    assert preflight["ready_for_live_publish"] is False
    assert any("legacy pipeline" in b.lower() for b in preflight["blockers"])

    with patch("apps.instagram.client.InstagramGraphClient", side_effect=AssertionError("Must not call Meta API")):
        with pytest.raises(InstagramAPIError) as exc_info:
            execute_scheduled_publish(
                legacy_sched,
                dry_run=False,
                live_publish_authorized=True,
                check_schedule_time=True,
                now=now_utc,
            )
    assert exc_info.value.error_class == "rolling_legacy_blocked"
    assert exc_info.value.recoverable is False

    sweep = execute_due_scheduled_publishes(now=now_utc)
    assert sweep["published_count"] == 0
    assert sweep["skipped_count"] >= 1
    assert any(r.get("error_class") == "rolling_legacy_blocked" for r in sweep["results"])

    # Slot-linked English Reel blocked in container prep + safeguard.
    slots = ensure_daily_reel_slots(ws, slot_date_ist=date(2026, 12, 27))
    reel_slot = next(s for s in slots if s.post_type == ContentDraft.PostType.REEL)
    _, en_slot_sched = _make_scheduled_post(
        ws,
        account,
        post_type=ContentDraft.PostType.REEL,
        language="en",
        scheduled_for=now_utc + timedelta(minutes=2),
        articles=[art_fresh],
        title="English Slot Reel",
    )
    reel_slot.scheduled_post = en_slot_sched
    reel_slot.save(update_fields=["scheduled_post", "updated_at"])

    ok_en, reason_en = check_rolling_24_7_publish_safeguard(en_slot_sched)
    assert ok_en is False
    assert "tamil-only" in reason_en.lower()
    prep_en = prepare_ig_container_for_scheduled_post(en_slot_sched, now=now_utc)
    assert prep_en["prepared"] is False
    assert "tamil-only" in prep_en["reason"].lower()

    # Slot-linked duplicate story blocked.
    img_slot = next(s for s in slots if s.post_type == ContentDraft.PostType.IMAGE)
    _, dup_slot_sched = _make_scheduled_post(
        ws,
        account,
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        scheduled_for=now_utc + timedelta(minutes=5),
        articles=[art_pub_copy],
        title="Dup Story Slot Image",
    )
    img_slot.scheduled_post = dup_slot_sched
    img_slot.save(update_fields=["scheduled_post", "updated_at"])
    ok_dup, reason_dup = check_rolling_24_7_publish_safeguard(dup_slot_sched)
    assert ok_dup is False
    assert "duplicate story" in reason_dup.lower()

    # Manually created and human-approved non-slot English post IS preserved.
    _, manual_en_sched = _make_scheduled_post(
        ws,
        account,
        post_type=ContentDraft.PostType.IMAGE,
        language="en",
        scheduled_for=now_utc + timedelta(hours=2),
        approved_by=owner,
        title="Manual Approved English Post",
    )
    assert check_rolling_24_7_publish_safeguard(manual_en_sched) == (True, "")


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=True,
)
def test_legacy_fixed_batches_workspace_remains_unaffected():
    _, legacy_ws, _, legacy_account = _make_workspace(
        "Legacy Fixed Batches WS",
        auto_24_7_enabled=False,
        schedule_mode=Workspace.ScheduleMode.FIXED_BATCHES,
        preferred_languages=["en"],
    )
    job, _, _ = enqueue_daily_pipeline_for_workspace(
        legacy_ws,
        requested_dry_run=True,
        language="en",
        trigger_source="schedule",
    )
    assert job.payload["language"] == "en"
    assert job.payload.get("rolling_24_7", False) is False

    _, non_slot_sched = _make_scheduled_post(
        legacy_ws,
        legacy_account,
        post_type=ContentDraft.PostType.IMAGE,
        language="en",
        scheduled_for=datetime(2026, 12, 27, 8, 0, 0, tzinfo=dt_timezone.utc),
        approved_by=None,
        title="Legacy Fixed Batch Post",
    )
    assert check_rolling_24_7_publish_safeguard(non_slot_sched) == (True, "")

    api = APIClient()
    r = api.post(
        f"/api/v1/automation/internal/jobs/{job.id}/enqueue-next/",
        {"job_type": "render_carousel", "payload": {"language": "en"}},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert r.status_code == 200
    assert r.data["created"] is True
