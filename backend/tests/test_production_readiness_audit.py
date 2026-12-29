"""
Regression tests for production-readiness audit fixes:
  1. Gemini AI daily quota enforcement uses IST day boundaries instead of UTC midnight.
  2. RSS MAX_ARTICLES_DAILY cap does not mark healthy NewsSource rows with last_error and clears stale cap notices.
  3. DailyReelDashboard classifies healthy sources cleanly and returns real DB-backed instagram_health.
  4. Image slot preparation validates clean Tamil summaries and swaps to a bounded clean replacement article.
  5. Image worker rejects Tamil cards containing untranslated English text and only sets is_ai_generated=True for AI illustrations.
  6. Analytics and Instagram APIs reject malformed X-Workspace-Id UUIDs with HTTP 403 (tenant isolation) and missing workspace IDs with HTTP 400, and block viewer OAuth mutations.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_agents.models import AIUsageLog
from apps.ai_agents.services import _call_gemini_json, collect_news_for_source
from apps.instagram.models import InstagramAccount
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.daily_reels import (
    ensure_daily_reel_slots,
    get_daily_reel_dashboard,
    get_ist_date,
    prepare_cycle_content,
)
from apps.publishing.models import ContentDraft, DailyReelSlot
from apps.sources.models import NewsSource
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

User = get_user_model()


def _make_workspace(email: str = "prod-audit@ismanews.test"):
    user = User.objects.create_user(email=email, password="StrongPassword123!")
    ws = Workspace.objects.create(
        name="IsmaNEWS Prod Audit WS",
        owner=user,
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        auto_24_7_enabled=True,
        auto_approve_verified_content=True,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
        preferred_languages=["ta"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    BrandKit.objects.create(workspace=ws, brand_name="IsmaNEWS")
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))
    return user, ws, client


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="fake-test-key", MAX_AI_REQUESTS_DAILY=1)
def test_gemini_daily_quota_uses_ist_day_boundaries():
    _, ws, _ = _make_workspace("gemini-ist@ismanews.test")
    # 2026-12-28 19:00 UTC is 2026-12-29 00:30 IST (new IST calendar day).
    # A log created at 2026-12-28 17:00 UTC (22:30 IST on Dec 28) is STILL Dec 28 UTC,
    # so a naive UTC date filter would wrongly block 2026-12-28 19:00 UTC.
    dec28_evening_utc = datetime(2026, 12, 28, 17, 0, tzinfo=dt_timezone.utc)
    dec29_ist_utc = datetime(2026, 12, 28, 19, 0, tzinfo=dt_timezone.utc)

    log = AIUsageLog.objects.create(
        workspace=ws,
        provider="gemini",
        model="gemini-2.5-flash",
        agent_name="test_agent",
        succeeded=True,
    )
    AIUsageLog.objects.filter(id=log.id).update(created_at=dec28_evening_utc)

    fake_response = SimpleNamespace(
        text='{"ok": true}',
        usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5),
    )
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_response

    with (
        patch("apps.ai_agents.services.dj_timezone.now", return_value=dec29_ist_utc),
        patch("google.genai.Client", return_value=fake_client),
    ):
        res = _call_gemini_json(ws, "test_agent", "system", "prompt")
    assert res == {"ok": True}


@pytest.mark.django_db
@override_settings(MAX_ARTICLES_DAILY=1)
def test_collect_news_quota_cap_clears_stale_error_and_leaves_source_healthy():
    _, ws, _ = _make_workspace("rss-cap@ismanews.test")
    src = NewsSource.objects.create(
        workspace=ws,
        name="Healthy Wire",
        url="https://example.com/healthy-wire.xml",
        language="ta",
        enabled=True,
        last_error="Daily RSS article cap reached (1/1 articles).",
    )
    NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="சென்னை செய்தி",
        canonical_url="https://example.com/story-cap-1",
        content_hash="cap-hash-1",
        publisher_name="Healthy Wire",
        published_at=timezone.now(),
        is_duplicate=False,
    )

    stats = collect_news_for_source(src)
    src.refresh_from_db()
    assert stats["quota_limited"] == 1
    assert src.last_error == ""


@pytest.mark.django_db
def test_dashboard_treats_legacy_cap_note_as_healthy_and_exposes_instagram_health():
    _, ws, _ = _make_workspace("dash-ig@ismanews.test")
    now = timezone.now()
    NewsSource.objects.create(
        workspace=ws,
        name="Wire With Legacy Cap Note",
        url="https://example.com/wire-cap.xml",
        language="ta",
        enabled=True,
        last_fetched_at=now,
        last_error="Daily RSS article cap reached (120/120 articles).",
    )
    InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id="1784149988776655",
        username="ismanews_official",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        status=InstagramAccount.Status.CONNECTED,
        can_publish=True,
        token_expires_at=now + timedelta(days=20),
    )

    dash = get_daily_reel_dashboard(ws, include_live_ig_quota=False)
    assert dash["source_health"]["healthy"] == 1
    assert dash["source_health"]["failing"] == 0
    assert dash["source_health"]["sources"][0]["status"] == "healthy"
    assert dash["instagram_health"]["connected"] is True
    assert dash["instagram_health"]["username"] == "ismanews_official"
    assert dash["instagram_health"]["can_publish"] is True


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True)
def test_prepare_cycle_content_skips_non_tamil_image_article_and_uses_clean_replacement():
    _, ws, _ = _make_workspace("img-repl@ismanews.test")
    prep_now = datetime(2026, 12, 28, 3, 55, tzinfo=dt_timezone.utc)  # 09:25 IST -> cycle 6 (10:00 IST)
    slot_date = get_ist_date(prep_now)
    src = NewsSource.objects.create(
        workspace=ws,
        name="Tamil Direct Wire",
        url="https://example.com/ta.xml",
        language="ta",
        enabled=True,
    )

    bad_art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="English Headline Not Translated",
        canonical_url="https://example.com/bad-english",
        content_hash="bad-eng-hash",
        publisher_name="Tamil Direct Wire",
        category="india",
        language="en",
        published_at=prep_now - timedelta(hours=1),
        rank_score=99.0,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        text_only_approved=True,
    )
    NewsSummary.objects.create(
        article=bad_art,
        language="ta",
        headline="English headline fallback",
        summary="English fallback summary with zero Tamil characters.",
    )

    good_art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="தமிழ்நாட்டில் புதிய தொழில்நுட்ப பூங்கா திறப்பு",
        canonical_url="https://example.com/good-tamil",
        content_hash="good-ta-hash",
        publisher_name="Tamil Direct Wire",
        category="tamilnadu",
        language="ta",
        published_at=prep_now - timedelta(minutes=45),
        rank_score=85.0,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        text_only_approved=True,
    )
    NewsSummary.objects.create(
        article=good_art,
        language="ta",
        headline="தமிழ்நாட்டில் புதிய தொழில்நுட்ப பூங்கா",
        summary="சென்னையில் புதிய தொழில்நுட்ப பூங்கா இன்று திறந்து வைக்கப்பட்டது. ஆயிரக்கணக்கான இளைஞர்களுக்கு வேலைவாய்ப்பு கிடைக்கும் என அறிவிக்கப்பட்டுள்ளது.",
        caption="தமிழ்நாட்டில் புதிய தொழில்நுட்ப பூங்கா திறப்பு.",
    )

    cycle_slots = [
        s
        for s in ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=prep_now)
        if s.cycle_index == 6
    ]
    # Isolate the 10:05 image slot so the cycle's Reel / second Image slots do not consume good_art.
    img_slots = [s for s in cycle_slots if s.post_type == ContentDraft.PostType.IMAGE]
    slot = next(s for s in img_slots if s.slot_time_ist == "10:05")
    other_ids = [s.id for s in cycle_slots if s.id != slot.id]
    DailyReelSlot.objects.filter(id__in=other_ids).update(status=DailyReelSlot.Status.SKIPPED)

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch("apps.ai_agents.services.summarize_article_with_gemini", return_value=None),
        patch(
            "apps.ai_agents.services.generate_video_script",
            side_effect=AssertionError("Reel script generation must not run for image-only slot test"),
        ),
    ):
        res = prepare_cycle_content(ws, cycle_index=6, slot_date_ist=slot_date, now=prep_now)

    slot.refresh_from_db()
    assert res["images_prepared"] == 1, res
    assert res["reels_prepared"] == 0, res
    assert slot.article_id == good_art.id


def test_image_worker_blocks_english_tamil_card_and_marks_text_only_non_ai(tmp_path: Path):
    import sys

    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from workers.image_worker import ImageWorkerError, _process_job

    fake_client = MagicMock()
    # Case 1: Tamil image slot with English-only headline/summary MUST raise ImageWorkerError
    fake_client.fetch_job_context.return_value = {
        "brand_kit": {"brand_name": "IsmaNEWS", "primary_color": "#0F172A", "accent_color": "#DC2626"},
        "workspace": {"schedule_mode": "rolling_24_7"},
        "articles": [
            {
                "id": "art-eng-1",
                "headline": "Breaking Markets Update",
                "summary": "Wall Street rose sharply today.",
                "publisher_name": "Wire",
                "category": "business",
                "language": "en",
                "text_only_approved": True,
            }
        ],
    }
    job = {"id": "job-ta-eng", "job_type": "render_image", "payload": {"language": "ta", "dry_run": True}}
    def _fake_render_eng(out_png: Path, **_kwargs):
        out_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    with (
        patch.dict(
            "os.environ",
            {
                "CLOUDINARY_CLOUD_NAME": "demo",
                "CLOUDINARY_API_KEY": "key",
                "CLOUDINARY_API_SECRET": "secret",
            },
        ),
        patch("workers.image_worker.render_temp_workspace", return_value=nullcontext(tmp_path)),
        patch("workers.image_worker.render_news_graphic", side_effect=_fake_render_eng),
        patch(
            "workers.image_worker._upload_image_to_cloudinary",
            return_value={"secure_url": "https://res.cloudinary.com/demo/image/upload/v1/blocked.png", "public_id": "blocked"},
        ) as mock_blocked_upload,
        patch("workers.image_worker._verify_public_url", return_value=None),
    ):
        with pytest.raises(ImageWorkerError, match="Tamil image text validation failed"):
            _process_job(fake_client, job)
    mock_blocked_upload.assert_not_called()

    # Case 2: Valid Tamil text-only graphic registers is_ai_generated=False
    fake_client.reset_mock()
    fake_client.fetch_job_context.return_value = {
        "brand_kit": {"brand_name": "IsmaNEWS", "primary_color": "#0F172A", "accent_color": "#DC2626"},
        "workspace": {"schedule_mode": "rolling_24_7"},
        "articles": [
            {
                "id": "art-ta-1",
                "headline": "தமிழ்நாட்டில் புதிய மெட்ரோ ரயில் திட்டம்",
                "summary": "சென்னையில் புதிய மெட்ரோ வழித்தடப் பணிகள் விரைவுபடுத்தப்பட்டுள்ளன.",
                "publisher_name": "தினமணி",
                "category": "tamilnadu",
                "language": "ta",
                "text_only_approved": True,
                "image_visual_type": "text_only",
            }
        ],
    }
    fake_client.register_media_asset.return_value = {"id": "media-1"}
    fake_client.create_draft_and_schedule.return_value = {"draft_id": "draft-1"}

    def _fake_render(out_png: Path, **_kwargs):
        out_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    with (
        patch.dict(
            "os.environ",
            {
                "CLOUDINARY_CLOUD_NAME": "demo",
                "CLOUDINARY_API_KEY": "key",
                "CLOUDINARY_API_SECRET": "secret",
            },
        ),
        patch("workers.image_worker.render_temp_workspace", return_value=nullcontext(tmp_path)),
        patch("workers.image_worker.render_news_graphic", side_effect=_fake_render),
        patch("workers.image_worker._upload_image_to_cloudinary", return_value={"secure_url": "https://res.cloudinary.com/demo/image/upload/v1/ok.png", "public_id": "ok"}),
        patch("workers.image_worker._verify_public_url", return_value=None),
    ):
        _process_job(fake_client, {"id": "job-ta-ok", "job_type": "render_image", "payload": {"language": "ta", "dry_run": True}})

    asset_payload = fake_client.register_media_asset.call_args.args[1]
    assert asset_payload["is_ai_generated"] is False
    assert asset_payload["is_rights_verified"] is False
    assert asset_payload["asset_role"] == "rendered_image"
    assert asset_payload["storage_provider"] == "cloudinary"
    assert asset_payload["url"] == "https://res.cloudinary.com/demo/image/upload/v1/ok.png"


@pytest.mark.django_db
@override_settings(INSTAGRAM_APP_ID="ig-app-id", INSTAGRAM_REDIRECT_URI="https://app.ismanews.test/cb")
def test_analytics_and_instagram_enforce_uuid_validation_and_write_rbac():
    owner, ws, owner_client = _make_workspace("rbac-owner@ismanews.test")
    viewer = User.objects.create_user(email="rbac-viewer@ismanews.test", password="StrongPassword123!")
    WorkspaceMember.objects.create(workspace=ws, user=viewer, role=WorkspaceMember.Role.VIEWER)

    # Malformed workspace UUID header is denied by IsWorkspaceMember with HTTP 403 (never 500),
    # matching the repository-wide tenant isolation contract in test_auth.py.
    bad_client = APIClient()
    bad_client.force_authenticate(user=owner)
    bad_client.credentials(HTTP_X_WORKSPACE_ID="not-a-uuid")
    assert bad_client.get("/api/v1/analytics/").status_code == 403
    assert bad_client.get("/api/v1/instagram/accounts/").status_code == 403
    assert bad_client.post("/api/v1/instagram/connect/", {}, format="json").status_code == 403

    # Missing workspace ID on analytics/instagram connect returns HTTP 400 at the view layer.
    no_ws_client = APIClient()
    no_ws_client.force_authenticate(user=owner)
    assert no_ws_client.get("/api/v1/analytics/").status_code == 400
    assert no_ws_client.post("/api/v1/instagram/connect/", {}, format="json").status_code == 400

    # Valid owner GET analytics returns 200 with collected_today_ist
    ok_res = owner_client.get("/api/v1/analytics/")
    assert ok_res.status_code == 200
    assert "collected_today_ist" in ok_res.json()

    # Viewer cannot mutate Instagram connection
    viewer_client = APIClient()
    viewer_client.force_authenticate(user=viewer)
    viewer_client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))
    assert viewer_client.post("/api/v1/instagram/connect/", {}, format="json").status_code == 403
