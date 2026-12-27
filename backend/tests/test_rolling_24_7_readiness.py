"""
Regression tests for rolling 24/7 news queue readiness, preparation windows,
midnight/overnight IST cycle transitions, duplicate prevention, delayed cron runs,
disabled automation, daily quotas, and legacy twice-daily preservation.

Run in Django test environment:
  pytest backend/tests/test_rolling_24_7_readiness.py -v
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.automation.services import (
    get_queue_readiness,
    is_workspace_rolling_24_7,
    resolve_ist_schedule_slot,
    resolve_rolling_2h_slot,
    resolve_rolling_cycle_slot,
    resolve_workspace_schedule_slot,
    trigger_scheduled_daily_pipelines,
)
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.daily_reels import ensure_daily_reel_slots, prepare_cycle_content
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-rolling-readiness-secret"


def _make_workspace(
    name: str,
    *,
    auto_24_7_enabled: bool = True,
    schedule_mode: str = Workspace.ScheduleMode.ROLLING_24_7,
    automation_mode: str = Workspace.AutomationMode.AUTOMATIC,
    automation_paused: bool = False,
    with_enabled_source: bool = True,
) -> tuple[User, Workspace, NewsSource | None]:
    owner = User.objects.create_user(
        email=f"r247-{uuid.uuid4().hex[:8]}@example.com",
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
        automation_mode=automation_mode,
        automation_paused=automation_paused,
        preferred_languages=["ta"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    src = None
    if with_enabled_source:
        src = NewsSource.objects.create(
            workspace=ws,
            name=f"{name} RSS",
            url=f"https://example.org/{uuid.uuid4().hex[:8]}/rss.xml",
            source_type=NewsSource.SourceType.RSS,
            enabled=True,
            language="ta",
        )
    return owner, ws, src


def _seed_published_posts_today(ws: Workspace, owner: User, count: int, when_utc: datetime) -> None:
    acc = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"r247_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    for i in range(count):
        asset = MediaAsset.objects.create(
            workspace=ws,
            title=f"Asset {i}",
            asset_type=MediaAsset.AssetType.IMAGE,
            url=f"https://res.cloudinary.com/demo/image/upload/v1/p_{uuid.uuid4().hex[:8]}.jpg",
            storage_provider="cloudinary",
            mime_type="image/jpeg",
            license_name="Original Graphic Render",
        )
        draft = ContentDraft.objects.create(
            workspace=ws,
            title=f"Post {i}",
            post_type=ContentDraft.PostType.IMAGE,
            language="ta",
            caption="Test",
            status=ContentDraft.Status.PUBLISHED,
            approved_by=owner,
            approved_at=when_utc - timedelta(minutes=10),
        )
        draft.media_assets.add(asset)
        PublishedPost.objects.create(
            workspace=ws,
            draft=draft,
            instagram_account=acc,
            ig_media_id=f"ig_{uuid.uuid4().hex[:12]}",
            permalink=f"https://instagram.com/p/{uuid.uuid4().hex[:8]}/",
            published_at=when_utc - timedelta(minutes=i + 1),
        )


def test_all_12_two_hour_ist_cycles_cover_full_24h_day():
    expected_labels = [
        "0000_ist", "0200_ist", "0400_ist", "0600_ist",
        "0800_ist", "1000_ist", "1200_ist", "1400_ist",
        "1600_ist", "1800_ist", "2000_ist", "2200_ist",
    ]
    seen = []
    # Start at 2026-12-26 18:30 UTC == 2026-12-27 00:00 IST
    base_utc = datetime(2026, 12, 26, 18, 30, 0, tzinfo=dt_timezone.utc)
    for idx in range(12):
        ts = base_utc + timedelta(hours=2 * idx)
        slot = resolve_rolling_2h_slot(ts)
        seen.append(slot["slot_label"])
        assert slot["slot_date_ist"] == "2026-12-27"
        assert slot["slot_key"] == f"2026-12-27-r{expected_labels[idx]}"
    assert seen == expected_labels


def test_resolve_rolling_cycle_slot_lead_window_and_midnight_rollover():
    # 23:20 IST on Dec 26 (17:50 UTC) -> 40 min before 00:00 IST -> still 22:00 IST cycle
    before_lead = datetime(2026, 12, 26, 17, 50, 0, tzinfo=dt_timezone.utc)
    s_before = resolve_rolling_cycle_slot(before_lead, lead_minutes=35)
    assert s_before["slot_key"] == "2026-12-26-r2200_ist"
    assert s_before["is_prep_window"] is False

    # 23:25 IST on Dec 26 (17:55 UTC) -> exactly 35 min before 00:00 IST -> advances to Dec 27 00:00 IST!
    exact_lead = datetime(2026, 12, 26, 17, 55, 0, tzinfo=dt_timezone.utc)
    s_lead = resolve_rolling_cycle_slot(exact_lead, lead_minutes=35)
    assert s_lead["slot_key"] == "2026-12-27-r0000_ist"
    assert s_lead["slot_date_ist"] == "2026-12-27"
    assert s_lead["is_prep_window"] is True

    # 23:55 IST on Dec 26 (18:25 UTC) -> 5 min before midnight -> still Dec 27 00:00 IST
    near_midnight = datetime(2026, 12, 26, 18, 25, 0, tzinfo=dt_timezone.utc)
    s_mid = resolve_rolling_cycle_slot(near_midnight, lead_minutes=35)
    assert s_mid["slot_key"] == "2026-12-27-r0000_ist"
    assert s_mid["is_prep_window"] is True

    # Delayed cron at 00:45 IST on Dec 27 (19:15 UTC) -> same Dec 27 00:00 IST key (no duplicate)
    delayed = datetime(2026, 12, 26, 19, 15, 0, tzinfo=dt_timezone.utc)
    s_delayed = resolve_rolling_cycle_slot(delayed, lead_minutes=35)
    assert s_delayed["slot_key"] == "2026-12-27-r0000_ist"
    assert s_delayed["is_prep_window"] is False

    # Overnight prep window: 03:30 IST on Dec 27 (22:00 UTC on Dec 26) -> prepares 04:00 IST cycle
    overnight_prep = datetime(2026, 12, 26, 22, 0, 0, tzinfo=dt_timezone.utc)
    s_overnight = resolve_rolling_cycle_slot(overnight_prep, lead_minutes=35)
    assert s_overnight["slot_key"] == "2026-12-27-r0400_ist"
    assert s_overnight["is_prep_window"] is True


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    CYCLE_PREPARE_LEAD_MINUTES=35,
    DRY_RUN=True,
)
def test_queue_readiness_and_trigger_share_rolling_cycle_key_and_dedupe():
    _, rolling_ws, _ = _make_workspace("Rolling 24/7 WS", auto_24_7_enabled=True)
    _, legacy_ws, _ = _make_workspace("Legacy Twice-Daily WS", auto_24_7_enabled=False)
    _make_workspace("Paused 24/7 WS", auto_24_7_enabled=True, automation_paused=True)
    _make_workspace("Manual 24/7 WS", auto_24_7_enabled=True, automation_mode=Workspace.AutomationMode.MANUAL)
    _make_workspace("NoSource 24/7 WS", auto_24_7_enabled=True, with_enabled_source=False)

    # 10:30 IST on Dec 27 (05:00 UTC) -> inside 35m prep window for 12:00? No, 11:30 IST is inside 12:00.
    prep_time = datetime(2026, 12, 27, 6, 0, 0, tzinfo=dt_timezone.utc)  # 11:30 IST -> prepares 12:00 IST
    expected_rolling = resolve_rolling_cycle_slot(prep_time, lead_minutes=35)
    expected_legacy = resolve_ist_schedule_slot(prep_time)
    assert expected_rolling["slot_key"] == "2026-12-27-r1200_ist"
    assert expected_rolling["is_prep_window"] is True
    assert expected_legacy["slot_key"] == "2026-12-27-0600_ist"

    # Mixed readiness: both rolling_ws and legacy_ws eligible
    readiness = get_queue_readiness(now=prep_time)
    assert readiness["news"]["rolling_24_7_active"] is True
    assert readiness["news"]["rolling_slot_key"] == "2026-12-27-r1200_ist"
    assert readiness["news"]["active_slot_key"] == "2026-12-27-r1200_ist"
    assert readiness["news"]["is_prep_window"] is True
    assert readiness["news"]["cycle_prepare_lead_minutes"] == 35
    assert readiness["news"]["eligible_workspace_count"] == 2
    assert readiness["news"]["pending_slot_workspaces"] == 2
    assert readiness["news"]["slot_needs_trigger"] is True

    # Trigger once -> creates exact same rolling key for rolling_ws and legacy key for legacy_ws
    trigger_res = trigger_scheduled_daily_pipelines(requested_dry_run=True, trigger_source="schedule", now=prep_time)
    assert trigger_res["created_count"] == 2
    by_ws = {j["workspace_id"]: j for j in trigger_res["jobs"]}
    assert by_ws[str(rolling_ws.id)]["schedule_slot"] == "2026-12-27-r1200_ist"
    assert by_ws[str(rolling_ws.id)]["rolling_24_7"] is True
    assert by_ws[str(legacy_ws.id)]["schedule_slot"] == "2026-12-27-0600_ist"
    assert by_ws[str(legacy_ws.id)]["rolling_24_7"] is False

    # Readiness is now clear (zero duplicate dispatch)
    after = get_queue_readiness(now=prep_time)
    assert after["news"]["pending_slot_workspaces"] == 0
    assert after["news"]["slot_needs_trigger"] is False
    assert after["news"]["has_work"] is False

    # Delayed run at 12:40 IST (07:10 UTC) still maps to 12:00 IST -> idempotent, zero duplicate job
    delayed_time = datetime(2026, 12, 27, 7, 10, 0, tzinfo=dt_timezone.utc)
    after_delayed = get_queue_readiness(now=delayed_time)
    assert after_delayed["news"]["rolling_slot_key"] == "2026-12-27-r1200_ist"
    assert after_delayed["news"]["pending_slot_workspaces"] == 0
    assert after_delayed["news"]["slot_needs_trigger"] is False

    # Next prep window at 13:30 IST (08:00 UTC) -> ONLY rolling_ws triggers for 14:00 IST; legacy_ws stays done!
    next_prep = datetime(2026, 12, 27, 8, 0, 0, tzinfo=dt_timezone.utc)
    r_next = get_queue_readiness(now=next_prep)
    assert r_next["news"]["rolling_slot_key"] == "2026-12-27-r1400_ist"
    assert r_next["news"]["active_slot_key"] == "2026-12-27-r1400_ist"
    assert r_next["news"]["pending_slot_workspaces"] == 1
    assert r_next["news"]["slot_needs_trigger"] is True


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=False,
    DRY_RUN=True,
)
def test_rolling_24_7_news_setting_off_preserves_twice_daily_behavior():
    _, ws, _ = _make_workspace("Rolling Disabled Globally", auto_24_7_enabled=True)
    assert is_workspace_rolling_24_7(ws) is False
    check_time = datetime(2026, 12, 27, 8, 0, 0, tzinfo=dt_timezone.utc)  # 13:30 IST
    slot, is_rolling = resolve_workspace_schedule_slot(ws, check_time, use_lead_window=True)
    assert is_rolling is False
    assert slot["slot_key"] == "2026-12-27-0600_ist"

    r = get_queue_readiness(now=check_time)
    assert r["news"]["rolling_24_7_active"] is False
    assert r["news"]["active_slot_key"] == "2026-12-27-0600_ist"


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=False,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=True,
)
def test_disabled_automation_blocks_rolling_readiness_and_trigger():
    _make_workspace("Auto Disabled WS", auto_24_7_enabled=True)
    check_time = datetime(2026, 12, 26, 18, 0, 0, tzinfo=dt_timezone.utc)  # 23:30 IST
    r = get_queue_readiness(now=check_time)
    assert r["automation_enabled"] is False
    assert r["news"]["slot_needs_trigger"] is False
    assert r["news"]["pending_slot_workspaces"] == 0
    assert r["news"]["has_work"] is False

    res = trigger_scheduled_daily_pipelines(requested_dry_run=True, trigger_source="schedule", now=check_time)
    assert res["triggered"] is False
    assert res["created_count"] == 0


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    CYCLE_PREPARE_LEAD_MINUTES=35,
    MAX_AUTO_POSTS_DAILY=36,
    DRY_RUN=True,
)
def test_daily_quota_blocks_same_day_cycle_but_allows_midnight_next_day_prep():
    owner, ws, _ = _make_workspace("Quota Cap WS", auto_24_7_enabled=True)
    # 22:00 IST on Dec 26 (16:30 UTC) — same day Dec 26 has hit 36/36 posts
    same_day_utc = datetime(2026, 12, 26, 16, 30, 0, tzinfo=dt_timezone.utc)
    _seed_published_posts_today(ws, owner, 36, same_day_utc)

    r_capped = get_queue_readiness(now=same_day_utc)
    assert r_capped["news"]["pending_slot_workspaces"] == 0
    assert r_capped["news"]["slot_needs_trigger"] is False

    trig_capped = trigger_scheduled_daily_pipelines(requested_dry_run=True, trigger_source="schedule", now=same_day_utc)
    assert trig_capped["created_count"] == 0
    assert any(s["reason"] == "daily_cap_reached" for s in trig_capped["skipped"])

    # At 23:30 IST on Dec 26 (18:00 UTC), prep targets Dec 27 00:00 IST (fresh quota!)
    next_day_prep = datetime(2026, 12, 26, 18, 0, 0, tzinfo=dt_timezone.utc)
    r_next_day = get_queue_readiness(now=next_day_prep)
    assert r_next_day["news"]["rolling_slot_key"] == "2026-12-27-r0000_ist"
    assert r_next_day["news"]["rolling_slot_date_ist"] == "2026-12-27"
    assert r_next_day["news"]["pending_slot_workspaces"] == 1
    assert r_next_day["news"]["slot_needs_trigger"] is True


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    CYCLE_PREPARE_LEAD_MINUTES=35,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_VIDEOS_DAILY=12,
    MAX_IMAGES_DAILY=24,
    DRY_RUN=True,
)
def test_prepare_cycle_content_rolls_across_midnight_and_leaves_manual_posts_untouched():
    owner, ws, src = _make_workspace("Midnight Prep WS", auto_24_7_enabled=True)
    # Create a manually scheduled post (not linked to any DailyReelSlot)
    acc = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"manual_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    manual_draft = ContentDraft.objects.create(
        workspace=ws,
        title="Manual Editorial Post",
        post_type=ContentDraft.PostType.IMAGE,
        language="ta",
        caption="Manual post",
        status=ContentDraft.Status.SCHEDULED,
        approved_by=owner,
        approved_at=datetime(2026, 12, 26, 17, 0, 0, tzinfo=dt_timezone.utc),
    )
    manual_sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=manual_draft,
        instagram_account=acc,
        scheduled_for=datetime(2026, 12, 27, 4, 0, 0, tzinfo=dt_timezone.utc),
        status=ContentDraft.Status.SCHEDULED,
    )

    # Mark all Dec 26 slots as completed/skipped so only tomorrow's 00:00 IST cycle is pending
    dec26_slots = ensure_daily_reel_slots(ws, slot_date_ist=date(2026, 12, 26))
    DailyReelSlot.objects.filter(id__in=[s.id for s in dec26_slots]).update(status=DailyReelSlot.Status.SKIPPED)

    # Seed 3 verified stories
    check_now = datetime(2026, 12, 26, 18, 0, 0, tzinfo=dt_timezone.utc)  # 23:30 IST
    for i in range(3):
        NewsArticle.objects.create(
            workspace=ws,
            primary_source=src,
            title=f"Midnight Tamil Story {i + 1}",
            canonical_url=f"https://news.example.org/mid-{i}-{uuid.uuid4().hex[:6]}",
            content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            publisher_name="Verified Wire",
            excerpt="Verified summary",
            category="Tamil Nadu",
            language="ta",
            published_at=check_now - timedelta(minutes=15 + i),
            verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
            editorial_status=NewsArticle.EditorialStatus.PENDING,
            text_only_approved=True,
            image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
            rank_score=float(90 - i),
        )

    with patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"), patch(
        "apps.publishing.daily_reels._ensure_tamil_summary",
        side_effect=lambda a: (a.title, a.excerpt),
    ):
        res = prepare_cycle_content(ws, dry_run=True, now=check_now)

    assert res["slot_date_ist"] == "2026-12-27"
    assert res["cycle_index"] == 1
    assert res["prepared_count"] == 3
    assert res["reels_prepared"] == 1
    assert res["images_prepared"] == 2

    # Verify queue-readiness endpoint returns new fields read-only
    client = APIClient()
    resp = client.get(
        "/api/v1/automation/internal/queue-readiness/",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert resp.status_code == 200
    assert "active_slot_key" in resp.data["news"]
    assert "upcoming_cycle_slots_needing_prep" in resp.data["daily_reels"]

    # Manual scheduled post untouched
    manual_sched.refresh_from_db()
    assert manual_sched.status == ContentDraft.Status.SCHEDULED
    assert manual_sched.scheduled_for == datetime(2026, 12, 27, 4, 0, 0, tzinfo=dt_timezone.utc)
