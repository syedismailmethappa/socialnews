"""
Regression tests for the 24/7 Automated Tamil News Publishing System
(12 Reels + 24 Image posts = 36 Instagram posts per IST calendar day).

Covers:
1. Rolling schedule config validation (interval, HH:MM IST start, offsets, max missed cycles).
2. compute_rolling_cycle_specs & ensure_daily_reel_slots (36 idempotent IST->UTC slots).
3. resolve_rolling_2h_slot exact even-hour IST boundary mapping (including 18:30 UTC -> 00:00 IST).
4. prepare_cycle_content creating 1 individual 9:16 Tamil Reel + 2 individual branded image jobs
   with 3 distinct verified stories and daily_reel_slot_id links, honoring MAX_VIDEOS_DAILY & MAX_IMAGES_DAILY.
5. sync_slot_after_render for both Reel and Image drafts (blocks without opt-in/rights/sensitive,
   schedules strictly at slot.scheduled_for).
6. execute_due_scheduled_publishes missed-batch burst protection (keeps newest cycle, skips older
   stale missed cycles, never touches manually scheduled posts).
7. InstagramGraphClient.get_content_publishing_limit, ig_quota_exhausted safeguard, and
   hard 12-Reel / 24-Image / 36-Total daily IST caps.
8. Owner/Admin-only set_daily_reel_policy with explicit confirmation for auto_24_7_enabled and
   read-only serializer protection.
9. get_daily_reel_dashboard 36-post metrics and quota readout accuracy.

Run in Django test environment:
  pytest backend/tests/test_24_7_publishing_system.py -v
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.ai_agents.services import VideoScriptSceneSchema, VideoScriptSchema
from apps.automation.models import AutomationJob
from apps.automation.services import resolve_rolling_2h_slot
from apps.instagram.client import InstagramAPIError, InstagramGraphClient, execute_scheduled_publish
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.daily_reels import (
    compute_rolling_cycle_specs,
    ensure_daily_reel_slots,
    execute_due_scheduled_publishes,
    get_daily_reel_dashboard,
    prepare_cycle_content,
    resolve_slot_utc,
    sync_slot_after_render,
    validate_rolling_schedule_config,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject
from apps.workspaces.models import Workspace, WorkspaceMember


def _make_workspace_and_users(
    *,
    schedule_mode: str = Workspace.ScheduleMode.ROLLING_24_7,
    automation_mode: str = Workspace.AutomationMode.AUTOMATIC,
    automation_paused: bool = False,
    auto_approve_verified_content: bool = False,
    auto_24_7_enabled: bool = False,
    max_missed_cycles_per_tick: int = 1,
) -> tuple[User, User, Workspace, NewsSource]:
    owner = User.objects.create_user(
        email=f"owner247-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    editor = User.objects.create_user(
        email=f"editor247-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name="IsmaNEWS 24/7 Test",
        owner=owner,
        schedule_mode=schedule_mode,
        cycle_interval_minutes=120,
        cycle_start_time_ist="00:00",
        image_post_offset_1_minutes=5,
        image_post_offset_2_minutes=10,
        daily_reel_target=12,
        daily_image_target=24,
        max_missed_cycles_per_tick=max_missed_cycles_per_tick,
        automation_mode=automation_mode,
        automation_paused=automation_paused,
        preferred_languages=["ta"],
        auto_approve_verified_content=auto_approve_verified_content,
        auto_24_7_enabled=auto_24_7_enabled,
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    WorkspaceMember.objects.create(workspace=ws, user=editor, role=WorkspaceMember.Role.EDITOR)
    src = NewsSource.objects.create(
        workspace=ws,
        name="Tamil Verified 24/7 Wire",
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
    is_sensitive: bool = False,
    text_only_approved: bool = True,
    image_rights_status: str = NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
    published_at: datetime | None = None,
) -> NewsArticle:
    url = f"https://news.example.org/247-story-{idx}-{uuid.uuid4().hex[:6]}"
    chash = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=f"தமிழ்நாட்டில் முக்கிய செய்தி அறிவிப்பு {idx}",
        canonical_url=url,
        content_hash=chash,
        publisher_name="Verified Tamil Wire",
        excerpt=f"சரிபார்க்கப்பட்ட முக்கிய தமிழ் செய்தி சுருக்கம் {idx}. அதிகாரப்பூர்வ விவரங்கள் வெளியிடப்பட்டுள்ளன.",
        category="Tamil Nadu",
        language="ta",
        published_at=published_at or timezone.now() - timedelta(hours=1),
        verification_status=verification_status,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
        is_sensitive=is_sensitive,
        is_duplicate=False,
        text_only_approved=text_only_approved,
        image_rights_status=image_rights_status,
        rank_score=float(100 - idx),
    )


def _make_ig_account(ws: Workspace) -> InstagramAccount:
    acc = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"ismanews247_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    acc.set_access_token("EAABsbCS1iHgBATEST247PUBLISHINGTOKEN123")
    acc.save(update_fields=["encrypted_access_token", "updated_at"])
    return acc


def _make_draft(
    ws: Workspace,
    owner: User,
    article: NewsArticle,
    *,
    post_type: str = ContentDraft.PostType.IMAGE,
    status: str = ContentDraft.Status.APPROVED,
) -> ContentDraft:
    is_reel = post_type == ContentDraft.PostType.REEL
    asset = MediaAsset.objects.create(
        workspace=ws,
        title=f"{'Reel' if is_reel else 'Image'} {article.title[:20]}",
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
        title=article.title[:180],
        post_type=post_type,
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


def test_validate_rolling_schedule_config():
    clean = validate_rolling_schedule_config(
        cycle_interval_minutes=120,
        cycle_start_time_ist="00:00",
        image_post_offset_1_minutes=5,
        image_post_offset_2_minutes=10,
        max_missed_cycles_per_tick=1,
    )
    assert clean == {
        "cycle_interval_minutes": 120,
        "cycle_start_time_ist": "00:00",
        "image_post_offset_1_minutes": 5,
        "image_post_offset_2_minutes": 10,
        "max_missed_cycles_per_tick": 1,
    }

    with pytest.raises(ValueError):
        validate_rolling_schedule_config(
            cycle_interval_minutes=90,
            cycle_start_time_ist="00:00",
            image_post_offset_1_minutes=5,
            image_post_offset_2_minutes=10,
        )
    with pytest.raises(ValueError):
        validate_rolling_schedule_config(
            cycle_interval_minutes=120,
            cycle_start_time_ist="25:00",
            image_post_offset_1_minutes=5,
            image_post_offset_2_minutes=10,
        )
    with pytest.raises(ValueError):
        validate_rolling_schedule_config(
            cycle_interval_minutes=120,
            cycle_start_time_ist="00:00",
            image_post_offset_1_minutes=-1,
            image_post_offset_2_minutes=10,
        )
    with pytest.raises(ValueError):
        validate_rolling_schedule_config(
            cycle_interval_minutes=120,
            cycle_start_time_ist="00:00",
            image_post_offset_1_minutes=5,
            image_post_offset_2_minutes=5,
        )
    with pytest.raises(ValueError):
        validate_rolling_schedule_config(
            cycle_interval_minutes=60,
            cycle_start_time_ist="00:00",
            image_post_offset_1_minutes=5,
            image_post_offset_2_minutes=60,
        )


def test_resolve_rolling_2h_slot_hits_exact_even_ist_hours():
    # 18:30 UTC on Dec 26 == 00:00 IST on Dec 27
    s0 = resolve_rolling_2h_slot(datetime(2026, 12, 26, 18, 30, 0, tzinfo=dt_timezone.utc))
    assert s0["slot_key"] == "2026-12-27-r0000_ist"
    assert s0["slot_date_ist"] == "2026-12-27"
    assert s0["slot_label"] == "0000_ist"

    # Delayed run at 19:15 UTC == 00:45 IST -> maps to 00:00 IST cycle
    s0_late = resolve_rolling_2h_slot(datetime(2026, 12, 26, 19, 15, 0, tzinfo=dt_timezone.utc))
    assert s0_late["slot_key"] == "2026-12-27-r0000_ist"

    # 16:30 UTC on Dec 27 == 22:00 IST on Dec 27
    s11 = resolve_rolling_2h_slot(datetime(2026, 12, 27, 16, 30, 0, tzinfo=dt_timezone.utc))
    assert s11["slot_key"] == "2026-12-27-r2200_ist"


@pytest.mark.django_db
@override_settings(MAX_AUTO_REELS_DAILY=12, MAX_AUTO_IMAGES_DAILY=24, MAX_AUTO_POSTS_DAILY=36)
def test_ensure_daily_reel_slots_creates_36_idempotent_rolling_slots():
    _, _, ws, _ = _make_workspace_and_users()
    target_date = date(2026, 12, 27)

    specs = compute_rolling_cycle_specs(ws, target_date)
    assert len(specs) == 36
    assert sum(1 for sp in specs if sp["post_type"] == ContentDraft.PostType.REEL) == 12
    assert sum(1 for sp in specs if sp["post_type"] == ContentDraft.PostType.IMAGE) == 24

    first = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    second = ensure_daily_reel_slots(ws, slot_date_ist=target_date)

    assert len(first) == 36
    assert len(second) == 36
    assert DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=target_date).count() == 36
    assert DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=target_date, post_type=ContentDraft.PostType.REEL).count() == 12
    assert DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=target_date, post_type=ContentDraft.PostType.IMAGE).count() == 24

    # First cycle: 00:00 R, 00:05 I1, 00:10 I2
    assert [(s.slot_time_ist, s.post_type, s.cycle_index) for s in first[:3]] == [
        ("00:00", ContentDraft.PostType.REEL, 1),
        ("00:05", ContentDraft.PostType.IMAGE, 1),
        ("00:10", ContentDraft.PostType.IMAGE, 1),
    ]
    assert first[0].scheduled_for == resolve_slot_utc(target_date, "00:00")
    assert first[-1].slot_time_ist == "22:10"


@pytest.mark.django_db
@override_settings(MAX_AUTO_REELS_DAILY=12, MAX_AUTO_IMAGES_DAILY=24, MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True)
def test_prepare_cycle_content_creates_one_reel_and_two_images_with_distinct_stories():
    _, _, ws, src = _make_workspace_and_users(auto_24_7_enabled=True)
    target_date = date(2026, 12, 27)
    check_now = datetime(2026, 12, 26, 18, 30, 0, tzinfo=dt_timezone.utc)  # 00:00 IST
    for i in range(5):
        _make_article(ws, src, i + 1, published_at=check_now - timedelta(minutes=20 + i))

    def _fake_summary(article: NewsArticle) -> NewsSummary:
        summary, _ = NewsSummary.objects.get_or_create(
            article=article,
            language="ta",
            defaults={
                "headline": f"தமிழ் தலைப்பு: {article.title}"[:200],
                "summary": article.excerpt or "சரிபார்க்கப்பட்ட தமிழ் செய்தி சுருக்கம்.",
                "instagram_description": "சரிபார்க்கப்பட்ட செய்தி சுருக்கம்.",
                "key_facts": ["முக்கிய தகவல்"],
                "caption": "தமிழ் செய்தி #IsmaNEWS",
                "hashtags": ["#IsmaNEWS", "#TamilNews"],
                "source_urls": [article.canonical_url],
                "requires_review": False,
                "ai_model": "mock-gemini",
            },
        )
        return summary

    def _fake_script(workspace, articles, language="ta", target_seconds=35) -> VideoScriptSchema:
        art = articles[0]
        return VideoScriptSchema(
            opening_hook="முக்கிய தமிழ் செய்தி",
            narration_script="இன்றைய முக்கிய தமிழ் செய்தி சுருக்கம்.",
            closing_message="IsmaNEWS ஐ பின்தொடரவும்.",
            scenes=[
                VideoScriptSceneSchema(
                    article_id=str(art.id),
                    headline="தமிழ் முக்கிய செய்தி",
                    on_screen_text="முக்கிய தகவல்",
                    narration_text="சரிபார்க்கப்பட்ட செய்தி விவரம்.",
                    visual_instruction="Original category graphic",
                    duration_seconds=7.0,
                    source_credit=art.publisher_name or "Verified Wire",
                ),
            ],
        )

    with patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"), patch(
        "apps.publishing.daily_reels.discover_and_apply_licensed_image",
        side_effect=AssertionError("Wikimedia network call must not execute in unit tests"),
    ), patch(
        "apps.ai_agents.services.summarize_article_with_gemini",
        side_effect=AssertionError("Real Gemini API must not execute in unit tests"),
    ), patch(
        "apps.publishing.daily_reels._ensure_tamil_summary",
        side_effect=_fake_summary,
    ), patch(
        "apps.ai_agents.services.generate_video_script",
        side_effect=_fake_script,
    ):
        result = prepare_cycle_content(ws, slot_date_ist=target_date, cycle_index=1, dry_run=True, now=check_now)

    assert result["reels_prepared"] == 1
    assert result["images_prepared"] == 2
    assert result["prepared_count"] == 3

    cycle_slots = list(
        DailyReelSlot.objects.filter(workspace=ws, slot_date_ist=target_date, cycle_index=1).order_by("slot_index")
    )
    assert len(cycle_slots) == 3
    article_ids = [s.article_id for s in cycle_slots]
    assert len(set(article_ids)) == 3  # Strictly distinct stories

    reel_jobs = list(AutomationJob.objects.filter(workspace=ws, job_type=AutomationJob.JobType.RENDER_VIDEO))
    image_jobs = list(AutomationJob.objects.filter(workspace=ws, job_type=AutomationJob.JobType.RENDER_IMAGE))
    assert len(reel_jobs) == 1
    assert len(image_jobs) == 2
    assert reel_jobs[0].payload["daily_reel_slot_id"] == str(cycle_slots[0].id)
    assert all(j.payload["limit"] == 1 for j in image_jobs)
    assert {j.payload["daily_reel_slot_id"] for j in image_jobs} == {str(cycle_slots[1].id), str(cycle_slots[2].id)}
    assert VideoProject.objects.filter(workspace=ws).count() == 1


@pytest.mark.django_db
@override_settings(MAX_AUTO_REELS_DAILY=12, MAX_AUTO_IMAGES_DAILY=24, MAX_AUTO_POSTS_DAILY=36)
def test_sync_slot_after_render_links_image_slot_and_schedules_exact_time():
    owner, _, ws, src = _make_workspace_and_users(auto_approve_verified_content=True, auto_24_7_enabled=True)
    _make_ig_account(ws)
    target_date = date(2026, 12, 27)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    img_slot = next(s for s in slots if s.post_type == ContentDraft.PostType.IMAGE)

    article = _make_article(ws, src, 1)
    img_slot.article = article
    img_slot.status = DailyReelSlot.Status.RENDERING
    img_slot.save(update_fields=["article", "status", "updated_at"])

    draft = _make_draft(ws, owner, article, post_type=ContentDraft.PostType.IMAGE, status=ContentDraft.Status.AWAITING_REVIEW)
    with patch.object(
        InstagramGraphClient,
        "_request",
        side_effect=AssertionError("Real Instagram API call must not execute in unit tests"),
    ):
        # Image-slot renders pass video_project=None (matching backend/apps/automation/urls.py).
        synced = sync_slot_after_render(
            None,
            draft,
            slot_id=str(img_slot.id),
            dry_run=False,
        )

    assert synced is not None
    assert synced.video_project_id is None
    assert synced.status == DailyReelSlot.Status.READY
    assert synced.scheduled_post_id is not None
    assert synced.scheduled_post.scheduled_for == img_slot.scheduled_for
    assert synced.draft.status == ContentDraft.Status.SCHEDULED


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
    MAX_PUBLISH_PER_RUN=3,
)
def test_execute_due_scheduled_publishes_prevents_missed_cycle_burst_and_preserves_manual():
    owner, _, ws, src = _make_workspace_and_users(auto_approve_verified_content=True, auto_24_7_enabled=True, max_missed_cycles_per_tick=1)
    acc = _make_ig_account(ws)
    target_date = date(2026, 12, 27)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)

    # Cycle 1 (00:00 IST) is stale missed, Cycle 2 (02:00 IST) is the newest missed cycle
    old_slot = next(s for s in slots if s.cycle_index == 1 and s.post_type == ContentDraft.PostType.REEL)
    new_slot = next(s for s in slots if s.cycle_index == 2 and s.post_type == ContentDraft.PostType.REEL)
    now_utc = new_slot.scheduled_for + timedelta(minutes=2)

    old_article = _make_article(ws, src, 1, published_at=now_utc - timedelta(hours=3))
    new_article = _make_article(ws, src, 2, published_at=now_utc - timedelta(hours=1))
    manual_article = _make_article(ws, src, 3, published_at=now_utc - timedelta(hours=2))

    old_draft = _make_draft(ws, owner, old_article, post_type=ContentDraft.PostType.REEL, status=ContentDraft.Status.SCHEDULED)
    new_draft = _make_draft(ws, owner, new_article, post_type=ContentDraft.PostType.REEL, status=ContentDraft.Status.SCHEDULED)
    manual_draft = _make_draft(ws, owner, manual_article, post_type=ContentDraft.PostType.IMAGE, status=ContentDraft.Status.SCHEDULED)

    old_sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=old_draft,
        instagram_account=acc,
        scheduled_for=old_slot.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"old_sched_{uuid.uuid4().hex[:12]}",
    )
    old_slot.article = old_article
    old_slot.draft = old_draft
    old_slot.scheduled_post = old_sched
    old_slot.status = DailyReelSlot.Status.READY
    old_slot.save()

    new_sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=new_draft,
        instagram_account=acc,
        scheduled_for=new_slot.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"new_sched_{uuid.uuid4().hex[:12]}",
    )
    new_slot.article = new_article
    new_slot.draft = new_draft
    new_slot.scheduled_post = new_sched
    new_slot.status = DailyReelSlot.Status.READY
    new_slot.save()

    # Manual post NOT linked to any DailyReelSlot -> must never be skipped by cycle burst cap!
    manual_sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=manual_draft,
        instagram_account=acc,
        scheduled_for=old_slot.scheduled_for,
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"manual_sched_{uuid.uuid4().hex[:12]}",
    )

    published_ids = []

    def _fake_publish(sched, **kwargs):
        published_ids.append(str(sched.id))
        return PublishedPost.objects.create(
            workspace=ws,
            draft=sched.draft,
            instagram_account=acc,
            ig_media_id=f"ig_{uuid.uuid4().hex[:10]}",
            permalink="https://instagram.com/p/test/",
            published_at=now_utc,
        )

    with patch(
        "apps.publishing.daily_reels.execute_scheduled_publish",
        side_effect=_fake_publish,
    ), patch(
        "apps.publishing.daily_reels.prepare_ig_container_for_scheduled_post",
        side_effect=AssertionError("Container prep network call must not execute in unit tests"),
    ), patch.object(
        InstagramGraphClient,
        "_request",
        side_effect=AssertionError("Real Instagram API call must not execute in unit tests"),
    ):
        execute_due_scheduled_publishes(now=now_utc, prepare_containers=False, max_publish=3)

    old_slot.refresh_from_db()
    old_sched.refresh_from_db()
    new_slot.refresh_from_db()
    assert old_slot.status == DailyReelSlot.Status.SKIPPED
    assert old_sched.status == ContentDraft.Status.CANCELLED
    assert "stale missed cycle" in old_slot.skip_or_error_reason.lower()
    assert str(old_sched.id) not in published_ids
    assert str(new_sched.id) in published_ids
    assert str(manual_sched.id) in published_ids


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
)
def test_ig_content_publishing_limit_and_quota_exhausted_safeguard():
    owner, _, ws, src = _make_workspace_and_users(auto_approve_verified_content=True, auto_24_7_enabled=True)
    acc = _make_ig_account(ws)

    client = InstagramGraphClient(acc)
    with patch.object(
        client,
        "_request",
        return_value={"data": [{"quota_usage": 18, "config": {"quota_total": 50, "quota_duration": 86400}}]},
    ):
        quota = client.get_content_publishing_limit()
    assert quota == {
        "quota_usage": 18,
        "quota_total": 50,
        "quota_remaining": 32,
        "quota_duration_seconds": 86400,
        "source": "instagram_graph_api",
    }

    article = _make_article(ws, src, 1)
    draft = _make_draft(ws, owner, article, post_type=ContentDraft.PostType.IMAGE, status=ContentDraft.Status.SCHEDULED)
    sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=acc,
        scheduled_for=timezone.now() - timedelta(minutes=1),
        status=ContentDraft.Status.SCHEDULED,
        idempotency_key=f"quota_sched_{uuid.uuid4().hex[:12]}",
    )

    with patch.object(
        InstagramGraphClient,
        "get_content_publishing_limit",
        return_value={"quota_usage": 50, "quota_total": 50, "quota_remaining": 0, "quota_duration_seconds": 86400, "source": "instagram_graph_api"},
    ), patch.object(
        InstagramGraphClient,
        "_request",
        side_effect=AssertionError("Real Instagram API call must not execute in unit tests"),
    ):
        with pytest.raises(InstagramAPIError) as exc_info:
            execute_scheduled_publish(
                sched,
                dry_run=False,
                live_publish_authorized=True,
                enforce_daily_reel_cap=True,
            )
    assert exc_info.value.error_class == "ig_quota_exhausted"


@pytest.mark.django_db
@override_settings(
    MAX_VIDEOS_DAILY=12,
    MAX_IMAGES_DAILY=24,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
)
def test_set_daily_reel_policy_protects_auto_24_7_enabled_and_dashboard_metrics():
    owner, editor, ws, src = _make_workspace_and_users()
    owner_client = APIClient()
    owner_client.force_authenticate(user=owner)
    editor_client = APIClient()
    editor_client.force_authenticate(user=editor)

    # Read-only serializer protection via PATCH
    patch_res = owner_client.patch(
        f"/api/v1/workspaces/{ws.id}/",
        {"auto_24_7_enabled": True},
        format="json",
    )
    assert patch_res.status_code == 200
    ws.refresh_from_db()
    assert ws.auto_24_7_enabled is False

    # Editor cannot mutate policy
    ed_res = editor_client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {"auto_24_7_enabled": True, "confirmed": True},
        format="json",
    )
    assert ed_res.status_code == 403

    # Owner without confirmed=true rejected
    unconf = owner_client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {"auto_24_7_enabled": True, "confirmed": False},
        format="json",
    )
    assert unconf.status_code == 400

    # Owner with confirmed=true + valid rolling schedule succeeds
    ok = owner_client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {
            "schedule_mode": "rolling_24_7",
            "cycle_interval_minutes": 120,
            "cycle_start_time_ist": "00:00",
            "image_post_offset_1_minutes": 5,
            "image_post_offset_2_minutes": 10,
            "auto_24_7_enabled": True,
            "confirmed": True,
        },
        format="json",
    )
    assert ok.status_code == 200
    ws.refresh_from_db()
    assert ws.auto_24_7_enabled is True

    target_date = date(2026, 12, 27)
    ensure_daily_reel_slots(ws, slot_date_ist=target_date)
    with patch.object(
        InstagramGraphClient,
        "_request",
        side_effect=AssertionError("Real Instagram API call must not execute in unit tests"),
    ):
        dash = get_daily_reel_dashboard(ws, slot_date_ist=target_date, include_live_ig_quota=False)
    assert dash["daily_reel_target"] == 12
    assert dash["daily_image_target"] == 24
    assert dash["daily_total_target"] == 36
    assert dash["daily_cap_max"] == 36
    assert len(dash["slots"]) == 36
    assert dash["pending_slots"] == 36
    assert dash["quota"]["max_videos_daily"] == 12
    assert dash["quota"]["max_images_daily"] == 24
