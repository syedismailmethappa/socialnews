"""
Regression tests for the Daily 10-Reel Tamil news publishing system.

Covers:
1. Idempotent creation of 10 daily IST slots (5 morning + 5 evening) with strict UTC conversion.
2. Editable slot validation (HH:MM format, duplicates, overlap, >5 per batch, >10 total).
3. Unique, non-repeated batch story selection (<=5 stories, excludes duplicates/sensitive/conflicting).
4. Single-article 9:16 Tamil VideoProject creation (never combined digest) and MAX_VIDEOS_DAILY cap.
5. Explicit opt-in auto-approval enforcement (blocks without opt-in, manual mode, sensitive, unverified,
   unauthorized photo; allows verified + rights-cleared/text-only when Owner/Admin opted in).
6. Exact scheduled-time enforcement (never publishes early), hard 10-Reels/IST-day cap,
   actual_published_at & publish_delay_seconds tracking, and DailyReelSlot sync.
7. Internal worker endpoints auth & dual live-publish gates.
8. Owner/Admin-only set_daily_reel_policy with explicit confirmation and read-only serializer protection.
9. Daily 10-Reel dashboard metrics accuracy.

Run in Django test environment:
  pytest backend/tests/test_daily_10_reel_system.py -v
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.instagram.client import (
    InstagramAPIError,
    InstagramGraphClient,
    count_published_reels_today_ist,
    execute_scheduled_publish,
)
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.daily_reels import (
    ensure_daily_reel_slots,
    evaluate_slot_auto_approval,
    execute_due_scheduled_publishes,
    get_daily_reel_dashboard,
    prepare_daily_batch_reels,
    resolve_slot_utc,
    select_batch_articles,
    sync_slot_after_render,
    validate_reel_slot_times,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-daily-10-reels-secret"


def _make_workspace_and_users(
    *,
    schedule_mode: str = Workspace.ScheduleMode.FIXED_BATCHES,
    auto_24_7_enabled: bool = False,
    automation_mode: str = Workspace.AutomationMode.AUTOMATIC,
    automation_paused: bool = False,
    auto_approve_verified_content: bool = False,
    auto_reel_pipeline_enabled: bool = False,
) -> tuple[User, User, Workspace, NewsSource]:
    owner = User.objects.create_user(
        email=f"reel-owner-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    editor = User.objects.create_user(
        email=f"reel-editor-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    is_rolling = schedule_mode == Workspace.ScheduleMode.ROLLING_24_7
    ws = Workspace.objects.create(
        name="IsmaNEWS Daily Test",
        owner=owner,
        schedule_mode=schedule_mode,
        auto_24_7_enabled=auto_24_7_enabled,
        daily_reel_target=12 if is_rolling else 10,
        daily_image_target=24 if is_rolling else 0,
        automation_mode=automation_mode,
        automation_paused=automation_paused,
        preferred_languages=["ta"],
        auto_approve_verified_content=auto_approve_verified_content,
        auto_reel_pipeline_enabled=auto_reel_pipeline_enabled,
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    WorkspaceMember.objects.create(workspace=ws, user=editor, role=WorkspaceMember.Role.EDITOR)
    src = NewsSource.objects.create(
        workspace=ws,
        name="Tamil Verified Feed",
        url=f"https://example.org/{uuid.uuid4().hex[:8]}/rss.xml",
        source_type=NewsSource.SourceType.RSS,
        enabled=True,
        language="ta",
    )
    return owner, editor, ws, src


def _make_article(
    ws: Workspace,
    src: NewsSource,
    idx: int,
    *,
    verification_status: str = NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
    editorial_status: str = NewsArticle.EditorialStatus.PENDING,
    is_sensitive: bool = False,
    is_duplicate: bool = False,
    text_only_approved: bool = True,
    image_rights_status: str = NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
    published_at: datetime | None = None,
    content_hash: str | None = None,
    rank_score: float | None = None,
) -> NewsArticle:
    url = f"https://news.example.org/story-{idx}-{uuid.uuid4().hex[:6]}"
    chash = content_hash or hashlib.sha256(url.encode("utf-8")).hexdigest()
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=f"தமிழ்நாட்டில் முக்கிய செய்தி தொகுப்பு {idx}",
        canonical_url=url,
        content_hash=chash,
        publisher_name="Verified Tamil Wire",
        excerpt=f"சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தி சுருக்கம் {idx}. அதிகாரப்பூர்வ தகவல்கள் வெளியிடப்பட்டுள்ளன.",
        category="Tamil Nadu",
        language="ta",
        published_at=published_at or timezone.now() - timedelta(hours=1),
        verification_status=verification_status,
        editorial_status=editorial_status,
        is_sensitive=is_sensitive,
        is_duplicate=is_duplicate,
        text_only_approved=text_only_approved,
        image_rights_status=image_rights_status,
        rank_score=rank_score if rank_score is not None else float(100 - idx),
    )


def _make_ig_account(ws: Workspace) -> InstagramAccount:
    acc = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"ismanews_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    acc.set_access_token("EAABsbCS1iHgBATESTDAILYREELSTOKEN123456")
    acc.save(update_fields=["encrypted_access_token", "updated_at"])
    return acc


def _make_ready_reel_draft(
    ws: Workspace,
    owner: User,
    article: NewsArticle,
    *,
    status: str = ContentDraft.Status.APPROVED,
) -> ContentDraft:
    asset = MediaAsset.objects.create(
        workspace=ws,
        title=f"Reel Asset {article.title[:20]}",
        asset_type=MediaAsset.AssetType.VIDEO,
        url=f"https://res.cloudinary.com/demo/video/upload/v1/reel_{uuid.uuid4().hex[:8]}.mp4",
        storage_provider="cloudinary",
        mime_type="video/mp4",
        license_name="Original Graphic Render",
    )
    draft = ContentDraft.objects.create(
        workspace=ws,
        title=article.title[:180],
        post_type=ContentDraft.PostType.REEL,
        language="ta",
        caption="தமிழ் செய்தி சுருக்கம்",
        hashtags=["#IsmaNEWS", "#TamilNews"],
        status=status,
        approved_by=owner if status in {ContentDraft.Status.APPROVED, ContentDraft.Status.SCHEDULED} else None,
        approved_at=timezone.now() - timedelta(minutes=5) if status in {ContentDraft.Status.APPROVED, ContentDraft.Status.SCHEDULED} else None,
    )
    draft.articles.add(article)
    draft.media_assets.add(asset)
    return draft


def test_validate_reel_slot_times_rules():
    m, e = validate_reel_slot_times(
        ["13:30", "07:30", "08:30", "09:30", "11:30"],
        ["22:30", "19:30", "20:15", "21:00", "21:45"],
    )
    assert m == ["07:30", "08:30", "09:30", "11:30", "13:30"]
    assert e == ["19:30", "20:15", "21:00", "21:45", "22:30"]

    with pytest.raises(ValueError):
        validate_reel_slot_times(["25:00"], ["19:30"])
    with pytest.raises(ValueError):
        validate_reel_slot_times(["07:30", "07:30"], ["19:30"])
    with pytest.raises(ValueError):
        validate_reel_slot_times(["07:30", "19:30"], ["19:30"])
    with pytest.raises(ValueError):
        validate_reel_slot_times(["07:00", "08:00", "09:00", "10:00", "11:00", "12:00"], ["19:30"])
    with pytest.raises(ValueError):
        validate_reel_slot_times([], [])


@pytest.mark.django_db
def test_ensure_daily_reel_slots_is_idempotent_and_uses_ist_to_utc():
    _, _, ws, _ = _make_workspace_and_users()
    target_date = date(2026, 12, 27)

    first = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    second = ensure_daily_reel_slots(ws, slot_date_ist=target_date)

    assert len(first) == 10
    assert len(second) == 10
    assert DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=target_date).count() == 10
    assert [s.slot_time_ist for s in first[:5]] == ["07:30", "08:30", "09:30", "11:30", "13:30"]
    assert [s.slot_time_ist for s in first[5:]] == ["19:30", "20:15", "21:00", "21:45", "22:30"]

    # 07:30 IST = 02:00 UTC
    slot_0730 = first[0]
    assert slot_0730.scheduled_for == datetime(2026, 12, 27, 2, 0, 0, tzinfo=dt_timezone.utc)
    assert slot_0730.scheduled_for == resolve_slot_utc(target_date, "07:30")


@pytest.mark.django_db
def test_select_batch_articles_dedupes_and_filters_unsafe_stories():
    _, _, ws, src = _make_workspace_and_users()
    target_date = date(2026, 12, 27)
    check_now = datetime(2026, 12, 27, 0, 35, 0, tzinfo=dt_timezone.utc)

    # Used in yesterday's slot -> must not repeat
    already_used = _make_article(ws, src, 0, published_at=check_now - timedelta(hours=2))
    DailyReelSlot.objects.create(
        workspace=ws,
        slot_date_ist=target_date - timedelta(days=1),
        batch=DailyReelSlot.Batch.EVENING,
        slot_index=10,
        slot_time_ist="22:30",
        scheduled_for=check_now - timedelta(hours=8),
        idempotency_key=f"used-{uuid.uuid4().hex}",
        status=DailyReelSlot.Status.PUBLISHED,
        article=already_used,
    )
    # Ineligible stories
    _make_article(ws, src, 1, is_duplicate=True, published_at=check_now - timedelta(hours=1))
    _make_article(ws, src, 2, is_sensitive=True, published_at=check_now - timedelta(hours=1))
    _make_article(
        ws,
        src,
        3,
        verification_status=NewsArticle.VerificationStatus.CONFLICTING,
        published_at=check_now - timedelta(hours=1),
    )
    _make_article(
        ws,
        src,
        4,
        verification_status=NewsArticle.VerificationStatus.UNVERIFIED,
        published_at=check_now - timedelta(hours=1),
    )
    # Two stories with same content_hash -> only one picked
    shared_hash = hashlib.sha256(b"same-story").hexdigest()
    valid_a = _make_article(ws, src, 5, content_hash=shared_hash, published_at=check_now - timedelta(hours=1))
    _make_article(ws, src, 6, content_hash=shared_hash, published_at=check_now - timedelta(hours=1))
    # Remaining unique valid stories
    valid_more = [
        _make_article(ws, src, idx, published_at=check_now - timedelta(hours=1))
        for idx in range(7, 13)
    ]

    selected = select_batch_articles(ws, DailyReelSlot.Batch.MORNING, limit=5, slot_date_ist=target_date, now=check_now)
    assert len(selected) == 5
    selected_ids = {a.id for a in selected}
    assert already_used.id not in selected_ids
    assert valid_a.id in selected_ids
    assert len({a.content_hash for a in selected}) == 5
    assert all(a.id in {valid_a.id, *(x.id for x in valid_more)} for a in selected)


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=3, DRY_RUN=True)
def test_prepare_daily_batch_reels_respects_max_videos_daily_and_creates_single_reels():
    _, _, ws, src = _make_workspace_and_users()
    check_now = datetime(2026, 12, 27, 0, 35, 0, tzinfo=dt_timezone.utc)
    target_date = date(2026, 12, 27)
    for i in range(6):
        _make_article(ws, src, i, published_at=check_now - timedelta(hours=1))

    with (
        patch("apps.ai_agents.services.summarize_article_with_gemini", side_effect=RuntimeError("skip-live-ai")),
        patch("apps.ai_agents.services.generate_video_script", side_effect=RuntimeError("skip-live-ai")),
        patch("apps.publishing.daily_reels.discover_and_apply_licensed_image"),
    ):
        res = prepare_daily_batch_reels(ws, batch=DailyReelSlot.Batch.MORNING, slot_date_ist=target_date, dry_run=True, now=check_now)

    assert res["total_slots"] == 10
    assert res["batch_slots"] == 5
    assert res["prepared_count"] == 3
    assert res["skipped_count"] == 2
    assert VideoProject.objects.filter(workspace=ws).count() == 3
    for proj in VideoProject.objects.filter(workspace=ws):
        assert proj.video_type == "single"
        assert proj.aspect_ratio == "9:16"
        assert proj.language == "ta"
        assert proj.source_articles.count() == 1
    assert AutomationJob.objects.filter(workspace=ws, job_type=AutomationJob.JobType.RENDER_VIDEO).count() == 3


@pytest.mark.django_db
def test_evaluate_slot_auto_approval_and_sync_after_render_guardrails():
    owner, _, ws, src = _make_workspace_and_users(
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        auto_approve_verified_content=False,
    )
    _make_ig_account(ws)
    art = _make_article(ws, src, 1, text_only_approved=True, image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED)

    ok, reason = evaluate_slot_auto_approval(ws, art)
    assert ok is False
    assert "opt-in" in reason.lower()

    ws.auto_approve_verified_content = True
    ws.save(update_fields=["auto_approve_verified_content", "updated_at"])

    # Unauthorized photo always blocks
    ok_bad_img, _ = evaluate_slot_auto_approval(ws, art, rendered_unauthorized_photo=True)
    assert ok_bad_img is False

    # Sensitive story always blocks
    sensitive_art = _make_article(ws, src, 2, is_sensitive=True)
    ok_sens, _ = evaluate_slot_auto_approval(ws, sensitive_art)
    assert ok_sens is False

    # Pending rights article always blocks
    pending_rights = _make_article(
        ws,
        src,
        3,
        text_only_approved=False,
        image_rights_status=NewsArticle.ImageRightsStatus.RIGHTS_PENDING,
    )
    ok_rights, _ = evaluate_slot_auto_approval(ws, pending_rights)
    assert ok_rights is False

    # Valid article + opted-in workspace => schedules strictly at slot.scheduled_for
    ok_good, _ = evaluate_slot_auto_approval(ws, art)
    assert ok_good is True

    target_date = date(2026, 12, 27)
    slot = ensure_daily_reel_slots(ws, slot_date_ist=target_date)[0]
    proj = VideoProject.objects.create(
        workspace=ws,
        title=art.title,
        video_type="single",
        language="ta",
        aspect_ratio="9:16",
        status=VideoProject.Status.COMPLETED,
    )
    slot.article = art
    slot.video_project = proj
    slot.status = DailyReelSlot.Status.RENDERING
    slot.save(update_fields=["article", "video_project", "status", "updated_at"])

    draft = _make_ready_reel_draft(ws, owner, art, status=ContentDraft.Status.AWAITING_REVIEW)
    updated_slot = sync_slot_after_render(proj, draft, dry_run=False)
    assert updated_slot is not None
    assert updated_slot.status == DailyReelSlot.Status.READY
    assert updated_slot.scheduled_post is not None
    assert updated_slot.scheduled_post.scheduled_for == slot.scheduled_for


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=10,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
)
def test_execute_scheduled_publish_enforces_not_early_daily_cap_and_records_delay():
    def _mock_http_resp(status_code: int, json_body: dict | None = None, headers: dict | None = None) -> MagicMock:
        resp = MagicMock()
        resp.status_code = status_code
        resp.headers = headers or {"Content-Type": "video/mp4", "Content-Length": "2048000"}
        resp.is_redirect = False
        resp.content = b"{}" if json_body is not None else b""
        resp.text = str(json_body) if json_body is not None else ""
        resp.json.return_value = json_body if json_body is not None else {}
        resp.close.return_value = None
        return resp

    owner, _, ws, src = _make_workspace_and_users(
        schedule_mode=Workspace.ScheduleMode.FIXED_BATCHES,
        auto_24_7_enabled=False,
        auto_approve_verified_content=True,
    )
    account = _make_ig_account(ws)
    target_date = date(2026, 12, 27)
    slot = ensure_daily_reel_slots(ws, slot_date_ist=target_date)[0]
    assert slot.slot_time_ist == "07:30"
    slot_utc = slot.scheduled_for
    assert slot_utc == resolve_slot_utc(target_date, "07:30")

    art = _make_article(ws, src, 1)
    draft = _make_ready_reel_draft(ws, owner, art, status=ContentDraft.Status.SCHEDULED)
    sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=account,
        scheduled_for=slot_utc,
        idempotency_key=f"sched-early-{uuid.uuid4().hex}",
        status=ContentDraft.Status.SCHEDULED,
    )
    slot.article = art
    slot.draft = draft
    slot.scheduled_post = sched
    slot.status = DailyReelSlot.Status.READY
    slot.save(update_fields=["article", "draft", "scheduled_post", "status", "updated_at"])

    # 1. Calling 1 minute before slot_utc MUST be rejected with error_class='not_due' (zero external calls)
    with (
        patch(
            "apps.instagram.client.requests.request",
            side_effect=AssertionError("Real Graph API call must not execute when not_due"),
        ),
        patch(
            "apps.instagram.client.requests.head",
            side_effect=AssertionError("Real HEAD request must not execute when not_due"),
        ),
    ):
        with pytest.raises(InstagramAPIError) as early_exc:
            execute_scheduled_publish(
                sched,
                dry_run=False,
                live_publish_authorized=True,
                require_explicit_approval=False,
                check_schedule_time=True,
                enforce_daily_reel_cap=True,
                now=slot_utc - timedelta(seconds=60),
            )
    assert early_exc.value.error_class == "not_due"

    # 2. Hard cap of 10 automated Reels on 2026-12-27 IST MUST block the 11th Reel
    for i in range(10):
        prior_art = _make_article(ws, src, 100 + i, published_at=slot_utc - timedelta(hours=2))
        prior_draft = _make_ready_reel_draft(ws, owner, prior_art, status=ContentDraft.Status.PUBLISHED)
        PublishedPost.objects.create(
            workspace=ws,
            draft=prior_draft,
            instagram_account=account,
            post_type=ContentDraft.PostType.REEL,
            ig_media_id=f"17990000000{i}",
            ig_container_id=f"c_cap_{i}",
            permalink=f"https://instagram.com/reel/cap{i}/",
            published_at=slot_utc - timedelta(minutes=10 + i),  # 07:11..07:20 IST on 2026-12-27
        )
    assert count_published_reels_today_ist(ws, now=slot_utc + timedelta(seconds=12)) == 10

    with (
        patch.object(
            InstagramGraphClient,
            "get_content_publishing_limit",
            return_value={
                "quota_usage": 10,
                "quota_total": 50,
                "quota_remaining": 40,
                "quota_duration_seconds": 86400,
                "source": "instagram_graph_api",
            },
        ),
        patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u),
        patch(
            "apps.instagram.client.requests.head",
            side_effect=AssertionError("Real HEAD request must not execute when daily_cap_reached"),
        ),
        patch(
            "apps.instagram.client.requests.request",
            side_effect=AssertionError("Real Graph API call must not execute when daily_cap_reached"),
        ),
    ):
        with pytest.raises(InstagramAPIError) as cap_exc:
            execute_scheduled_publish(
                sched,
                dry_run=False,
                live_publish_authorized=True,
                require_explicit_approval=False,
                check_schedule_time=True,
                enforce_daily_reel_cap=True,
                now=slot_utc + timedelta(seconds=12),
            )
    assert cap_exc.value.error_class == "daily_cap_reached"

    # 3. Clean up capped rows and verify delay recording + DailyReelSlot sync with method-aware mocks
    PublishedPost.objects.filter(workspace=ws).delete()
    publish_time = slot_utc + timedelta(seconds=18)
    graph_calls: list[tuple[str, str]] = []

    def _fake_graph_request(method: str, url: str, **kwargs):
        path = urlsplit(url).path.rstrip("/")
        m = method.upper()
        graph_calls.append((m, path))
        if m == "GET" and path.endswith(f"/{account.ig_user_id}/content_publishing_limit"):
            return _mock_http_resp(200, {"data": [{"quota_usage": 0, "config": {"quota_total": 50, "quota_duration": 86400}}]})
        if m == "POST" and path.endswith(f"/{account.ig_user_id}/media"):
            return _mock_http_resp(200, {"id": "c_ok_1"})
        if m == "GET" and path.endswith("/c_ok_1"):
            return _mock_http_resp(200, {"status_code": "FINISHED"})
        if m == "POST" and path.endswith(f"/{account.ig_user_id}/media_publish"):
            return _mock_http_resp(200, {"id": "17999999999"})
        if m == "GET" and path.endswith("/17999999999"):
            return _mock_http_resp(200, {"permalink": "https://instagram.com/reel/ok/"})
        raise AssertionError(f"Unexpected Graph API request in test: {m} {url}")

    with (
        patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u),
        patch("apps.instagram.client.requests.head", return_value=_mock_http_resp(200)),
        patch("apps.instagram.client.requests.request", side_effect=_fake_graph_request),
        patch("apps.instagram.client.timezone.now", return_value=publish_time),
    ):
        pub = execute_scheduled_publish(
            sched,
            dry_run=False,
            live_publish_authorized=True,
            require_explicit_approval=False,
            check_schedule_time=True,
            enforce_daily_reel_cap=True,
            now=publish_time,
        )
    assert pub.ig_media_id == "17999999999"
    assert sum(1 for m, p in graph_calls if m == "GET" and p.endswith("/content_publishing_limit")) == 1
    assert sum(1 for m, p in graph_calls if m == "POST" and p.endswith("/media_publish")) == 1
    sched.refresh_from_db()
    slot.refresh_from_db()
    assert sched.actual_published_at is not None
    assert sched.publish_delay_seconds == 18
    assert slot.status == DailyReelSlot.Status.PUBLISHED
    assert slot.publish_delay_seconds == 18


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    DRY_RUN=True,
    ALLOW_LIVE_PUBLISHING=False,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=False,
)
def test_internal_daily_reel_endpoints_enforce_auth_and_live_gates():
    owner, _, ws, src = _make_workspace_and_users(
        schedule_mode=Workspace.ScheduleMode.FIXED_BATCHES,
        auto_24_7_enabled=False,
        auto_approve_verified_content=True,
    )
    account = _make_ig_account(ws)
    art = _make_article(ws, src, 1)
    draft = _make_ready_reel_draft(ws, owner, art, status=ContentDraft.Status.SCHEDULED)
    sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=account,
        scheduled_for=timezone.now() - timedelta(minutes=5),
        idempotency_key=f"gate-sched-{uuid.uuid4().hex}",
        status=ContentDraft.Status.SCHEDULED,
    )

    client = APIClient()

    # 1. Unauthorized requests blocked
    assert client.post("/api/v1/automation/internal/execute-due-publish/", {}, format="json").status_code in (401, 403)
    assert client.post("/api/v1/automation/internal/prepare-daily-reels/", {}, format="json").status_code in (401, 403)

    with (
        patch(
            "apps.instagram.client.requests.request",
            side_effect=AssertionError("Real Graph API call must not execute in gate tests"),
        ),
        patch(
            "apps.instagram.client.requests.head",
            side_effect=AssertionError("Real HEAD request must not execute in gate tests"),
        ),
    ):
        # 2. Authenticated dry-run while server env gates are disabled returns 200 non-mutating
        r_dry = client.post(
            "/api/v1/automation/internal/execute-due-publish/",
            {"dry_run": True, "live_publish_authorized": False},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
        )
        assert r_dry.status_code == 200
        assert r_dry.data["scheduled_live_ready"] is False
        assert r_dry.data["published_count"] == 0
        assert r_dry.data["containers_prepared"] == 0
        assert PublishedPost.objects.count() == 0
        sched.refresh_from_db()
        assert sched.status == ContentDraft.Status.SCHEDULED

        # 3. Even with body live flags true, server DRY_RUN=True blocks live execution
        r_env_block = client.post(
            "/api/v1/automation/internal/execute-due-publish/",
            {"dry_run": False, "live_publish_authorized": True},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
        )
        assert r_env_block.status_code == 200
        assert r_env_block.data["scheduled_live_ready"] is False
        assert r_env_block.data["published_count"] == 0
        assert PublishedPost.objects.count() == 0

        res_dry = execute_due_scheduled_publishes(now=timezone.now())
        assert res_dry["scheduled_live_ready"] is False
        assert res_dry["published_count"] == 0

        # 4. When server env gates ARE enabled, missing dry_run=false or live_publish_authorized=true returns 409
        with override_settings(
            DRY_RUN=False,
            ALLOW_LIVE_PUBLISHING=True,
            ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
        ):
            r_unauth_live = client.post(
                "/api/v1/automation/internal/execute-due-publish/",
                {"dry_run": True, "live_publish_authorized": False},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
            )
            assert r_unauth_live.status_code == 409
            assert r_unauth_live.data["error_class"] == "auth_gate"
            assert PublishedPost.objects.count() == 0

            r_missing_auth = client.post(
                "/api/v1/automation/internal/execute-due-publish/",
                {"dry_run": False, "live_publish_authorized": False},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
            )
            assert r_missing_auth.status_code == 409
            assert r_missing_auth.data["error_class"] == "auth_gate"
            assert PublishedPost.objects.count() == 0


@pytest.mark.django_db
@override_settings(
    MAX_AUTO_REELS_DAILY=10,
    MAX_AUTO_IMAGES_DAILY=1,
    MAX_AUTO_POSTS_DAILY=10,
    MAX_VIDEOS_DAILY=10,
)
def test_set_daily_reel_policy_requires_owner_and_confirmation_and_dashboard_metrics():
    owner, editor, ws, src = _make_workspace_and_users(
        schedule_mode=Workspace.ScheduleMode.FIXED_BATCHES,
        auto_24_7_enabled=False,
    )
    client = APIClient()

    # Editor cannot mutate daily reel policy
    client.force_authenticate(user=editor)
    r_editor = client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {"auto_reel_pipeline_enabled": True, "confirmed": True},
        format="json",
    )
    assert r_editor.status_code == 403

    # Owner cannot enable opt-in without explicit confirmed=True
    client.force_authenticate(user=owner)
    r_unconfirmed = client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {"auto_reel_pipeline_enabled": True, "auto_approve_verified_content": True, "confirmed": False},
        format="json",
    )
    assert r_unconfirmed.status_code == 400

    # Generic PATCH must NOT bypass confirmation for read-only opt-in flags
    client.patch(
        f"/api/v1/workspaces/{ws.id}/",
        {"auto_reel_pipeline_enabled": True, "auto_approve_verified_content": True},
        format="json",
    )
    ws.refresh_from_db()
    assert ws.auto_reel_pipeline_enabled is False
    assert ws.auto_approve_verified_content is False

    # Owner with confirmed=True succeeds and updates slots in legacy fixed_batches mode
    r_ok = client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {
            "schedule_mode": Workspace.ScheduleMode.FIXED_BATCHES,
            "auto_24_7_enabled": False,
            "morning_reel_slots": ["07:30", "08:30", "09:30", "11:30", "13:30"],
            "evening_reel_slots": ["19:30", "20:15", "21:00", "21:45", "22:30"],
            "auto_reel_pipeline_enabled": True,
            "auto_approve_verified_content": True,
            "auto_prepare_ig_containers": True,
            "confirmed": True,
        },
        format="json",
    )
    assert r_ok.status_code == 200, r_ok.data
    ws.refresh_from_db()
    assert ws.schedule_mode == Workspace.ScheduleMode.FIXED_BATCHES
    assert ws.auto_24_7_enabled is False
    assert ws.auto_reel_pipeline_enabled is True
    assert ws.auto_approve_verified_content is True

    # Dashboard metrics reflect all 10 legacy Reel slots accurately
    target_date = date(2026, 12, 27)
    check_now = datetime(2026, 12, 27, 1, 0, 0, tzinfo=dt_timezone.utc)
    ensure_daily_reel_slots(ws, slot_date_ist=target_date, now=check_now)
    _make_article(ws, src, 1, published_at=check_now - timedelta(minutes=30))
    with patch(
        "apps.instagram.client.requests.request",
        side_effect=AssertionError("Real Graph API call must not execute in unit tests"),
    ):
        dash = get_daily_reel_dashboard(ws, slot_date_ist=target_date, now=check_now, include_live_ig_quota=False)
    assert dash["daily_target"] == 10
    assert dash["daily_cap_max"] == 10
    assert dash["remaining_slots"] == 10
    assert len(dash["slots"]) == 10
    assert dash["next_slot_time_ist"] == "07:30"
