"""
Regression tests for rolling 24/7 midnight IST rendering quota rollover,
overnight capacity reservation, quota-reset deferral & retry, safeguards,
and cancelled-post synchronization with DailyReelSlot / dashboard.

Run in Django test environment:
  pytest backend/tests/test_rolling_24_7_midnight_quota.py -v
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.ai_agents.services import VideoScriptSceneSchema, VideoScriptSchema
from apps.automation.models import AutomationJob
from apps.automation.services import claim_next_job
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.daily_reels import (
    count_image_renders_for_slot_date_ist,
    count_video_renders_for_slot_date_ist,
    ensure_daily_reel_slots,
    get_daily_reel_dashboard,
    get_overnight_render_reserve,
    prepare_cycle_content,
    sync_slot_after_cancel,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject
from apps.workspaces.models import Workspace, WorkspaceMember


def _make_workspace(
    name: str,
    *,
    auto_24_7_enabled: bool = True,
    schedule_mode: str = Workspace.ScheduleMode.ROLLING_24_7,
) -> tuple[User, Workspace, NewsSource, InstagramAccount]:
    owner = User.objects.create_user(
        email=f"mq-{uuid.uuid4().hex[:8]}@example.com",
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
        auto_approve_verified_content=True,
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        automation_paused=False,
        preferred_languages=["ta"],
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
    acc = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"mq_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    return owner, ws, src, acc


def _make_article(
    ws: Workspace,
    src: NewsSource,
    idx: int,
    *,
    published_at: datetime,
    is_sensitive: bool = False,
    text_only_approved: bool = True,
    image_rights_status: str = NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
) -> NewsArticle:
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=f"சரிபார்க்கப்பட்ட தமிழ் செய்தி {idx}",
        canonical_url=f"https://news.example.org/mq-{idx}-{uuid.uuid4().hex[:6]}",
        content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        publisher_name="Verified Wire",
        excerpt="சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தி சுருக்கம்.",
        category="Tamil Nadu",
        language="ta",
        published_at=published_at,
        verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
        is_sensitive=is_sensitive,
        text_only_approved=text_only_approved,
        image_rights_status=image_rights_status,
        rank_score=float(100 - idx),
    )


def _fake_tamil_summary(article: NewsArticle) -> NewsSummary:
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


def _fake_tamil_script(
    ws: Workspace,
    articles: list[NewsArticle],
    language: str = "ta",
    target_seconds: int = 35,
) -> VideoScriptSchema:
    art = articles[0]
    credit = art.publisher_name or "Verified Wire"
    return VideoScriptSchema(
        opening_hook="முக்கிய தமிழ் செய்தி",
        narration_script="இன்றைய சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தியின் முழு சுருக்கம்.",
        closing_message="மேலும் செய்திகளுக்கு IsmaNEWS ஐ பின்தொடரவும்.",
        scenes=[
            VideoScriptSceneSchema(
                article_id=str(art.id),
                headline="தமிழ் முக்கிய செய்தி",
                on_screen_text="முக்கிய தகவல்",
                narration_text="சரிபார்க்கப்பட்ட முதன்மை செய்தி விவரம்.",
                visual_instruction="Original Tamil Nadu category graphic background",
                duration_seconds=7.0,
                source_credit=credit,
            ),
            VideoScriptSceneSchema(
                article_id=str(art.id),
                headline="முக்கிய அம்சங்கள்",
                on_screen_text="செய்தி சுருக்கம்",
                narration_text="சம்பந்தப்பட்ட அதிகாரப்பூர்வ தகவல்கள் வெளியிடப்பட்டுள்ளன.",
                visual_instruction="Headline card with Tamil subtitles",
                duration_seconds=7.0,
                source_credit=credit,
            ),
            VideoScriptSceneSchema(
                article_id=str(art.id),
                headline="பின்னணி விவரம்",
                on_screen_text="முழு அறிக்கை",
                narration_text="இந்த விவகாரத்தின் முக்கிய பின்னணி இங்கே.",
                visual_instruction="Branded lower-third graphic panel",
                duration_seconds=7.0,
                source_credit=credit,
            ),
            VideoScriptSceneSchema(
                article_id=str(art.id),
                headline="IsmaNEWS சுருக்கம்",
                on_screen_text="IsmaNEWS தமிழ் செய்திகள்",
                narration_text="நம்பகமான தமிழ் செய்திகளுக்கு இணைந்திருங்கள்.",
                visual_instruction="ISMA TAMIL NEWS outro card",
                duration_seconds=7.0,
                source_credit="IsmaNEWS",
            ),
        ],
    )


def _seed_full_steady_state_day(
    ws: Workspace,
    owner: User,
    src: NewsSource,
    slot_date: date,
) -> None:
    """
    Seed 12 Reels + 24 Images completed for `slot_date` (IST) matching steady-state rolling 24/7:
    - Cycle 1 (00:00, 00:05, 00:10 IST) was rendered the prior night at 23:25 IST (Dec 25).
    - Cycles 2..12 were rendered during `slot_date` IST (11 Reels + 22 Images on Dec 26 calendar day).
    """
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date)
    prior_night_utc = datetime(2026, 12, 25, 17, 55, 0, tzinfo=dt_timezone.utc)  # 23:25 IST Dec 25
    same_day_utc = datetime(2026, 12, 26, 6, 0, 0, tzinfo=dt_timezone.utc)  # 11:30 IST Dec 26

    for idx, slot in enumerate(slots):
        art = _make_article(ws, src, 500 + idx, published_at=same_day_utc - timedelta(hours=1))
        render_ts = prior_night_utc if slot.cycle_index == 1 else same_day_utc + timedelta(minutes=idx)
        draft = ContentDraft.objects.create(
            workspace=ws,
            title=art.title,
            post_type=slot.post_type,
            language="ta",
            caption="Test caption",
            status=ContentDraft.Status.PUBLISHED,
            approved_by=owner,
            approved_at=render_ts,
        )
        draft.articles.add(art)
        if slot.post_type == ContentDraft.PostType.REEL:
            proj = VideoProject.objects.create(
                workspace=ws,
                title=art.title,
                video_type="single",
                language="ta",
                aspect_ratio="9:16",
                status=VideoProject.Status.COMPLETED,
                design_settings={"daily_reel_slot_id": str(slot.id), "slot_date_ist": slot_date.isoformat()},
            )
            VideoProject.objects.filter(id=proj.id).update(created_at=render_ts)
            slot.video_project = proj
        else:
            img = MediaAsset.objects.create(
                workspace=ws,
                title=f"Img {idx}",
                asset_type=MediaAsset.AssetType.IMAGE,
                url=f"https://res.cloudinary.com/demo/image/upload/v1/mq_{uuid.uuid4().hex[:8]}.jpg",
                storage_provider="cloudinary",
                mime_type="image/jpeg",
                license_name="Original Graphic Render",
            )
            MediaAsset.objects.filter(id=img.id).update(created_at=render_ts)
            draft.media_assets.add(img)
        slot.article = art
        slot.draft = draft
        slot.status = DailyReelSlot.Status.PUBLISHED
        slot.save(update_fields=["article", "video_project", "draft", "status", "updated_at"])


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    CYCLE_PREPARE_LEAD_MINUTES=35,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_VIDEOS_DAILY=12,
    MAX_IMAGES_DAILY=24,
    DRY_RUN=True,
)
def test_midnight_rollover_uses_target_publish_date_and_prepares_all_three_slots():
    owner, ws, src, _ = _make_workspace("Midnight Target Date WS")
    dec26 = date(2026, 12, 26)
    dec27 = date(2026, 12, 27)
    _seed_full_steady_state_day(ws, owner, src, dec26)

    # Confirm Dec 26 publishing-day quota is completely full (12 Reels + 24 Images).
    assert count_video_renders_for_slot_date_ist(ws, dec26) == 12
    assert count_image_renders_for_slot_date_ist(ws, dec26) == 24
    # Confirm Dec 27 publishing-day quota starts fresh (0 Reels + 0 Images).
    assert count_video_renders_for_slot_date_ist(ws, dec27) == 0
    assert count_image_renders_for_slot_date_ist(ws, dec27) == 0

    prep_now = datetime(2026, 12, 26, 17, 55, 0, tzinfo=dt_timezone.utc)  # 23:25 IST Dec 26
    # Seed 1 ineligible sensitive + 1 pending-rights + 3 valid Tamil articles.
    _make_article(ws, src, 1, published_at=prep_now - timedelta(minutes=5), is_sensitive=True)
    _make_article(
        ws,
        src,
        2,
        published_at=prep_now - timedelta(minutes=6),
        text_only_approved=False,
        image_rights_status=NewsArticle.ImageRightsStatus.RIGHTS_PENDING,
    )
    valid_ids = {
        _make_article(ws, src, 10 + i, published_at=prep_now - timedelta(minutes=10 + i)).id
        for i in range(3)
    }

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch("apps.publishing.daily_reels._ensure_tamil_summary", side_effect=_fake_tamil_summary),
        patch("apps.ai_agents.services.generate_video_script", side_effect=_fake_tamil_script),
    ):
        res = prepare_cycle_content(ws, dry_run=True, now=prep_now)

    assert res["slot_date_ist"] == "2026-12-27"
    assert res["cycle_index"] == 1
    assert res["prepared_count"] == 3
    assert res["reels_prepared"] == 1
    assert res["images_prepared"] == 2
    assert res["skipped_count"] == 0
    assert res["deferred_count"] == 0
    assert res["deferred"] is False
    assert res["videos_used_for_target_date"] == 1
    assert res["images_used_for_target_date"] == 2
    assert res["calendar_videos_created_today"] == 12
    assert res["calendar_images_created_today"] == 24

    c1_slots = list(
        DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=dec27, cycle_index=1).order_by("slot_index")
    )
    assert [(s.slot_time_ist, s.post_type, s.status) for s in c1_slots] == [
        ("00:00", ContentDraft.PostType.REEL, DailyReelSlot.Status.RENDERING),
        ("00:05", ContentDraft.PostType.IMAGE, DailyReelSlot.Status.RENDERING),
        ("00:10", ContentDraft.PostType.IMAGE, DailyReelSlot.Status.RENDERING),
    ]
    assert {s.article_id for s in c1_slots} == valid_ids

    # Jobs carry target publishing date metadata.
    jobs = AutomationJob.objects.filter(
        workspace=ws,
        job_type__in=[AutomationJob.JobType.RENDER_VIDEO, AutomationJob.JobType.RENDER_IMAGE],
    )
    assert jobs.count() == 3
    assert all(j.payload["slot_date_ist"] == "2026-12-27" for j in jobs)
    assert all(j.payload["target_publish_date_ist"] == "2026-12-27" for j in jobs)

    # Dec 26 publishing day stays exactly 12 Reels + 24 Images.
    assert count_video_renders_for_slot_date_ist(ws, dec26) == 12
    assert count_image_renders_for_slot_date_ist(ws, dec26) == 24
    # Once Dec 27 Cycle 1 is assigned, overnight reserve drops to zero.
    assert get_overnight_render_reserve(ws, now=prep_now) == {"videos": 0, "images": 0}


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    CYCLE_PREPARE_LEAD_MINUTES=35,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_VIDEOS_DAILY=12,
    MAX_IMAGES_DAILY=24,
    DRY_RUN=True,
)
def test_real_calendar_limit_defers_overnight_slots_and_retries_after_ist_reset():
    _, ws, src, _ = _make_workspace("Calendar Exhausted Defer WS")
    dec26 = date(2026, 12, 26)
    dec27 = date(2026, 12, 27)

    # Exhaust Dec 26's real calendar-day render limits with unlinked manual renders on Dec 26.
    same_day_utc = datetime(2026, 12, 26, 10, 0, 0, tzinfo=dt_timezone.utc)  # 15:30 IST Dec 26
    for i in range(12):
        p = VideoProject.objects.create(
            workspace=ws,
            title=f"Manual Vid {i}",
            video_type="single",
            language="ta",
            aspect_ratio="9:16",
            status=VideoProject.Status.COMPLETED,
        )
        VideoProject.objects.filter(id=p.id).update(created_at=same_day_utc + timedelta(minutes=i))
    for i in range(24):
        m = MediaAsset.objects.create(
            workspace=ws,
            title=f"Manual Img {i}",
            asset_type=MediaAsset.AssetType.IMAGE,
            url=f"https://res.cloudinary.com/demo/image/upload/v1/man_{uuid.uuid4().hex[:8]}.jpg",
            storage_provider="cloudinary",
            mime_type="image/jpeg",
            license_name="Original Graphic Render",
        )
        MediaAsset.objects.filter(id=m.id).update(created_at=same_day_utc + timedelta(minutes=i))

    # Mark Dec 26 slots skipped so overnight rollover targets Dec 27 Cycle 1.
    dec26_slots = ensure_daily_reel_slots(ws, slot_date_ist=dec26)
    DailyReelSlot.objects.filter(id__in=[s.id for s in dec26_slots]).update(status=DailyReelSlot.Status.SKIPPED)

    prep_now = datetime(2026, 12, 26, 17, 55, 0, tzinfo=dt_timezone.utc)  # 23:25 IST Dec 26
    for i in range(3):
        _make_article(ws, src, 20 + i, published_at=prep_now - timedelta(minutes=10 + i))

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch("apps.publishing.daily_reels._ensure_tamil_summary", side_effect=_fake_tamil_summary),
        patch("apps.ai_agents.services.generate_video_script", side_effect=_fake_tamil_script),
    ):
        deferred_res = prepare_cycle_content(ws, dry_run=True, now=prep_now)

    assert deferred_res["slot_date_ist"] == "2026-12-27"
    assert deferred_res["prepared_count"] == 0
    assert deferred_res["skipped_count"] == 0
    assert deferred_res["deferred_count"] == 3
    assert deferred_res["deferred"] is True
    assert deferred_res["retry_after_utc"] is not None

    c1_slots = list(
        DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=dec27, cycle_index=1).order_by("slot_index")
    )
    assert all(s.status == DailyReelSlot.Status.PENDING for s in c1_slots)
    assert all("deferred until ist quota reset" in s.skip_or_error_reason.lower() for s in c1_slots)

    dash_before = get_daily_reel_dashboard(ws, slot_date_ist=dec27, now=prep_now, include_live_ig_quota=False)
    assert dash_before["deferred_slots"] == 3
    assert dash_before["skipped_slots"] == 0
    assert all(item["is_deferred"] is True for item in dash_before["slots"][:3])

    # After 00:00 IST quota reset (00:01 IST Dec 27 = 2026-12-26T18:31:00Z), retry succeeds cleanly!
    retry_now = datetime(2026, 12, 26, 18, 31, 0, tzinfo=dt_timezone.utc)
    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch("apps.publishing.daily_reels._ensure_tamil_summary", side_effect=_fake_tamil_summary),
        patch("apps.ai_agents.services.generate_video_script", side_effect=_fake_tamil_script),
    ):
        retry_res = prepare_cycle_content(ws, dry_run=True, now=retry_now)

    assert retry_res["slot_date_ist"] == "2026-12-27"
    assert retry_res["cycle_index"] == 1
    assert retry_res["prepared_count"] == 3
    assert retry_res["reels_prepared"] == 1
    assert retry_res["images_prepared"] == 2
    assert retry_res["deferred_count"] == 0
    assert retry_res["skipped_count"] == 0

    c1_after = list(
        DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=dec27, cycle_index=1).order_by("slot_index")
    )
    assert all(s.status == DailyReelSlot.Status.RENDERING for s in c1_after)
    assert all(s.skip_or_error_reason == "" for s in c1_after)


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24)
def test_overnight_reserve_blocks_manual_video_from_starving_tomorrow_cycle_one():
    owner, ws, src, _ = _make_workspace("Overnight Reserve WS")
    now_utc = datetime(2026, 12, 26, 12, 0, 0, tzinfo=dt_timezone.utc)  # 17:30 IST Dec 26
    for i in range(11):
        p = VideoProject.objects.create(
            workspace=ws,
            title=f"Day Video {i}",
            video_type="single",
            language="ta",
            aspect_ratio="9:16",
            status=VideoProject.Status.COMPLETED,
        )
        VideoProject.objects.filter(id=p.id).update(created_at=now_utc - timedelta(minutes=i + 1))

    reserve = get_overnight_render_reserve(ws, now=now_utc)
    assert reserve == {"videos": 1, "images": 2}

    art = _make_article(ws, src, 99, published_at=now_utc - timedelta(minutes=20))
    client = APIClient()
    client.force_authenticate(user=owner)
    with patch("django.utils.timezone.now", return_value=now_utc):
        resp = client.post(
            "/api/v1/videos/generate/",
            {"article_ids": [str(art.id)], "language": "ta"},
            format="json",
            HTTP_X_WORKSPACE_ID=str(ws.id),
        )
    assert resp.status_code == 429
    assert "overnight" in str(resp.data.get("detail", "")).lower()


@pytest.mark.django_db
def test_cancelled_scheduled_post_synchronizes_daily_reel_slot_and_dashboard():
    owner, ws, src, acc = _make_workspace("Cancel Sync WS")
    target_date = date(2026, 12, 27)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    cancel_slot = slots[0]
    published_slot = slots[1]

    now_utc = datetime(2026, 12, 26, 19, 0, 0, tzinfo=dt_timezone.utc)
    art1 = _make_article(ws, src, 1, published_at=now_utc - timedelta(hours=1))
    draft1 = ContentDraft.objects.create(
        workspace=ws,
        title=art1.title,
        post_type=ContentDraft.PostType.REEL,
        language="ta",
        caption="Reel",
        status=ContentDraft.Status.SCHEDULED,
        approved_by=owner,
        approved_at=now_utc,
    )
    sched1 = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft1,
        instagram_account=acc,
        scheduled_for=cancel_slot.scheduled_for,
        idempotency_key=f"cancel_sync_{uuid.uuid4().hex[:12]}",
        status=ContentDraft.Status.SCHEDULED,
    )
    cancel_slot.article = art1
    cancel_slot.draft = draft1
    cancel_slot.scheduled_post = sched1
    cancel_slot.status = DailyReelSlot.Status.READY
    cancel_slot.save(update_fields=["article", "draft", "scheduled_post", "status", "updated_at"])

    # Already-published slot must never be overwritten by sync_slot_after_cancel.
    art2 = _make_article(ws, src, 2, published_at=now_utc - timedelta(hours=1))
    draft2 = ContentDraft.objects.create(
        workspace=ws,
        title=art2.title,
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        caption="Image",
        status=ContentDraft.Status.PUBLISHED,
        approved_by=owner,
        approved_at=now_utc,
    )
    sched2 = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft2,
        instagram_account=acc,
        scheduled_for=published_slot.scheduled_for,
        idempotency_key=f"pub_sync_{uuid.uuid4().hex[:12]}",
        status=ContentDraft.Status.PUBLISHED,
    )
    PublishedPost.objects.create(
        workspace=ws,
        draft=draft2,
        instagram_account=acc,
        post_type=ContentDraft.PostType.IMAGE,
        ig_media_id=f"ig_pub_{uuid.uuid4().hex[:12]}",
        published_at=now_utc,
    )
    published_slot.article = art2
    published_slot.draft = draft2
    published_slot.scheduled_post = sched2
    published_slot.status = DailyReelSlot.Status.PUBLISHED
    published_slot.save(update_fields=["article", "draft", "scheduled_post", "status", "updated_at"])

    client = APIClient()
    client.force_authenticate(user=owner)
    resp = client.post(
        f"/api/v1/publishing/schedule/{sched1.id}/cancel/",
        {},
        format="json",
        HTTP_X_WORKSPACE_ID=str(ws.id),
    )
    assert resp.status_code == 200

    cancel_slot.refresh_from_db()
    assert cancel_slot.status == DailyReelSlot.Status.SKIPPED
    assert "cancelled" in cancel_slot.skip_or_error_reason.lower()

    assert sync_slot_after_cancel(sched2, reason="Should not apply") == 0
    published_slot.refresh_from_db()
    assert published_slot.status == DailyReelSlot.Status.PUBLISHED

    dash = get_daily_reel_dashboard(ws, slot_date_ist=target_date, now=now_utc, include_live_ig_quota=False)
    assert dash["skipped_slots"] == 1
    assert dash["cancelled_slots"] == 1
    assert dash["remaining_slots"] == 34  # 36 - 1 skipped - 1 published
    c_item = next(x for x in dash["slots"] if x["id"] == str(cancel_slot.id))
    assert c_item["status"] == "skipped"
    assert c_item["is_cancelled"] is True
    assert c_item["scheduled_post_status"] == "cancelled"

    # claim_next_job also synchronizes a pre-existing unsynced cancelled slot.
    unsynced_slot = slots[2]
    art3 = _make_article(ws, src, 3, published_at=now_utc - timedelta(hours=1))
    draft3 = ContentDraft.objects.create(
        workspace=ws,
        title=art3.title,
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        caption="Image 3",
        status=ContentDraft.Status.CANCELLED,
        approved_by=owner,
        approved_at=now_utc,
    )
    sched3 = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft3,
        instagram_account=acc,
        scheduled_for=unsynced_slot.scheduled_for,
        idempotency_key=f"unsync_{uuid.uuid4().hex[:12]}",
        status=ContentDraft.Status.CANCELLED,
    )
    unsynced_slot.article = art3
    unsynced_slot.draft = draft3
    unsynced_slot.scheduled_post = sched3
    unsynced_slot.status = DailyReelSlot.Status.CONTAINER_READY
    unsynced_slot.save(update_fields=["article", "draft", "scheduled_post", "status", "updated_at"])
    AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.PUBLISH_POST,
        payload={"scheduled_post_id": str(sched3.id)},
        idempotency_key=f"pub:{sched3.id}",
        status=AutomationJob.Status.QUEUED,
        run_after=now_utc - timedelta(minutes=1),
    )
    claim_next_job("test-worker", job_types=[AutomationJob.JobType.PUBLISH_POST])
    unsynced_slot.refresh_from_db()
    assert unsynced_slot.status == DailyReelSlot.Status.SKIPPED
    assert "cancelled" in unsynced_slot.skip_or_error_reason.lower()
