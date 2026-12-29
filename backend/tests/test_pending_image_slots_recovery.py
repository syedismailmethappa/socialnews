"""
Focused regression tests for pending automatic image slots in rolling 24/7 mode.

Covers:
- Scanning beyond the legacy 80-article fallback truncation (120 unique articles/day)
- Excluding expired (>36h) stories even when referenced by DailyNewsSelection
- Generating valid Tamil summaries before queuing RENDER_IMAGE (never untranslated copy)
- Trying eligible alternate image-rights-approved articles when early candidates fail validation
- Stopping redundant Gemini calls on global AI quota / 429 rate-limit errors while still
  rescuing slots using eligible alternates that already have valid Tamil summaries
- Recording actual deferral/skip reasons instead of leaving slots silently pending
- Marking overdue unassigned PENDING slots (e.g., 20:10 IST) as SKIPPED with explicit reason
- Preserving image rights (text_only_fallback=False), verification safeguards, and daily quotas
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.test import override_settings

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.news.models import DailyNewsSelection, NewsArticle, NewsSummary
from apps.publishing.daily_reels import (
    ensure_daily_reel_slots,
    get_ist_date,
    prepare_cycle_content,
    select_batch_articles,
)
from apps.publishing.models import DailyReelSlot
from apps.sources.models import NewsSource
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember


def _make_workspace(
    *,
    enable_text_only_fallback: bool = False,
) -> tuple[Workspace, NewsSource]:
    user = User.objects.create_user(
        email=f"img-slots-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword123!",
    )
    ws = Workspace.objects.create(
        name="IsmaNEWS Pending Slots WS",
        owner=user,
        auto_24_7_enabled=True,
        auto_reel_pipeline_enabled=True,
        auto_approve_verified_content=True,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
        daily_reel_target=12,
        daily_image_target=24,
        auto_discover_licensed_images=False,
        auto_approve_verified_cc_images=False,
        enable_text_only_fallback=enable_text_only_fallback,
    )
    BrandKit.objects.create(workspace=ws, brand_name="IsmaNEWS")
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    src = NewsSource.objects.create(
        workspace=ws,
        name="Verified Wire",
        url="https://example.com/rss.xml",
        language="en",
        enabled=True,
    )
    return ws, src


def _make_article(
    ws: Workspace,
    src: NewsSource,
    idx: int,
    *,
    published_at: datetime,
    rank_score: float = 50.0,
    rights_status: str = NewsArticle.ImageRightsStatus.APPROVED,
    image_url: str = "https://images.example.org/licensed-photo.jpg",
    title: str | None = None,
    verification_status: str = NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
    editorial_status: str = NewsArticle.EditorialStatus.APPROVED,
    is_sensitive: bool = False,
    is_duplicate: bool = False,
    text_only_approved: bool = False,
    approved_by: User | None = None,
) -> NewsArticle:
    clean_title = title or f"Verified Story {idx} About Infrastructure"
    is_rights_approved = rights_status == NewsArticle.ImageRightsStatus.APPROVED
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=clean_title,
        canonical_url=f"https://example.com/story-{idx}-{uuid.uuid4().hex[:6]}",
        content_hash=hashlib.sha256(f"{clean_title}-{idx}-{uuid.uuid4().hex}".encode("utf-8")).hexdigest(),
        publisher_name="Verified Wire",
        excerpt=f"Factual summary text for verified story {idx}.",
        category="tamilnadu",
        language="en",
        published_at=published_at,
        rank_score=rank_score,
        verification_status=verification_status,
        editorial_status=editorial_status,
        is_sensitive=is_sensitive,
        is_duplicate=is_duplicate,
        image_url=image_url,
        image_rights_status=rights_status,
        image_license="CC BY 4.0" if is_rights_approved else "",
        image_license_type="cc_by" if is_rights_approved else "",
        image_credit="Verified Wire" if is_rights_approved else "",
        image_permission_evidence="https://example.org/license/cc-by-4.0" if is_rights_approved else "",
        image_rights_approved_by=(approved_by or ws.owner) if is_rights_approved else None,
        image_rights_approved_at=published_at if is_rights_approved else None,
        text_only_approved=text_only_approved,
    )


def _make_clean_tamil_summary(article: NewsArticle) -> NewsSummary:
    summary, _ = NewsSummary.objects.update_or_create(
        article=article,
        language="ta",
        defaults={
            "headline": f"தமிழ் செய்தி தலைப்பு: புதிய திட்டம்",
            "summary": "தமிழ்நாட்டில் புதிய வளர்ச்சித் திட்டம் குறித்து அதிகாரப்பூர்வ அறிவிப்பு வெளியாகியுள்ளது.",
            "key_facts": ["முக்கிய அதிகாரப்பூர்வ அறிவிப்பு வெளியானது."],
            "caption": "தமிழ்நாட்டின் முக்கிய செய்தி. #IsmaNEWS",
            "hashtags": ["#IsmaNEWS", "#TamilNews"],
            "source_urls": [article.canonical_url],
            "requires_review": False,
            "ai_model": "mock-gemini",
        },
    )
    return summary


@pytest.mark.django_db
def test_select_batch_articles_scans_beyond_80_and_skips_expired_daily_selection():
    ws, src = _make_workspace(enable_text_only_fallback=False)
    now_utc = datetime(2026, 12, 29, 16, 0, tzinfo=dt_timezone.utc)  # 21:30 IST
    today_ist = get_ist_date(now_utc)

    # Stale DailyNewsSelection entry older than 36h MUST be excluded.
    expired_art = _make_article(
        ws,
        src,
        999,
        published_at=now_utc - timedelta(hours=40),
        rank_score=100.0,
        rights_status=NewsArticle.ImageRightsStatus.APPROVED,
    )
    DailyNewsSelection.objects.create(
        workspace=ws,
        selection_date=today_ist,
        article=expired_art,
        rank=1,
    )

    # Top 116 articles today have unresolved image rights (must NOT be approved automatically).
    for i in range(116):
        _make_article(
            ws,
            src,
            i,
            published_at=now_utc - timedelta(minutes=i + 1),
            rank_score=float(200 - i),
            rights_status=NewsArticle.ImageRightsStatus.RIGHTS_PENDING,
            image_url="",
        )

    # 4 remaining recent image-rights-approved articles ranked past #80 (#117..#120).
    approved_pool = [
        _make_article(
            ws,
            src,
            116 + j,
            published_at=now_utc - timedelta(hours=2, minutes=j),
            rank_score=float(10 - j),
            rights_status=NewsArticle.ImageRightsStatus.APPROVED,
        )
        for j in range(4)
    ]

    stats: dict = {"skipped": []}
    selected = select_batch_articles(
        ws,
        DailyReelSlot.Batch.ROLLING,
        limit=4,
        slot_date_ist=today_ist,
        now=now_utc,
        require_cleared_rights=True,
        selection_stats=stats,
    )

    selected_ids = {a.id for a in selected}
    assert expired_art.id not in selected_ids
    assert stats.get("expired_count", 0) >= 1
    assert selected_ids == {a.id for a in approved_pool}
    assert all(not a.text_only_approved for a in selected)


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True, CYCLE_PREPARE_LEAD_MINUTES=35)
def test_prepare_cycle_content_marks_overdue_2010_skipped_and_prepares_2205_2210_tamil_summaries():
    ws, src = _make_workspace(enable_text_only_fallback=False)
    prep_now = datetime(2026, 12, 29, 16, 0, tzinfo=dt_timezone.utc)  # 21:30 IST
    slot_date = get_ist_date(prep_now)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=prep_now)

    # Simulate production: earlier slots already handled except 20:10, 22:05, 22:10 left PENDING unassigned.
    keep_pending_times = {"20:10", "22:05", "22:10"}
    for sl in slots:
        if sl.slot_time_ist not in keep_pending_times:
            sl.status = DailyReelSlot.Status.SKIPPED
            sl.skip_or_error_reason = "Already handled in test fixture."
            sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])

    # Four recent image-rights-approved articles WITHOUT Tamil summaries yet.
    candidates = [
        _make_article(
            ws,
            src,
            i,
            published_at=prep_now - timedelta(minutes=20 + i),
            rank_score=float(90 - i),
            rights_status=NewsArticle.ImageRightsStatus.APPROVED,
        )
        for i in range(4)
    ]

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch(
            "apps.ai_agents.services.summarize_article_with_gemini",
            side_effect=lambda art, language="ta": _make_clean_tamil_summary(art),
        ) as mock_gem,
    ):
        res = prepare_cycle_content(ws, dry_run=True, now=prep_now)

    assert res["slot_date_ist"] == slot_date.isoformat()
    assert res["images_prepared"] == 2
    assert res["skipped_count"] == 1
    assert mock_gem.call_count == 2

    slot_2010 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="20:10")
    slot_2205 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:05")
    slot_2210 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:10")

    assert slot_2010.status == DailyReelSlot.Status.SKIPPED
    assert "overdue" in slot_2010.skip_or_error_reason.lower()
    assert slot_2010.article_id is None

    assert slot_2205.status == DailyReelSlot.Status.RENDERING
    assert slot_2210.status == DailyReelSlot.Status.RENDERING
    assert slot_2205.article_id != slot_2210.article_id
    assert {slot_2205.article_id, slot_2210.article_id}.issubset({a.id for a in candidates})
    assert NewsSummary.objects.filter(
        article_id__in=[slot_2205.article_id, slot_2210.article_id],
        language="ta",
    ).count() == 2
    assert AutomationJob.objects.filter(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_IMAGE,
    ).count() == 2


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True, CYCLE_PREPARE_LEAD_MINUTES=35)
def test_prepare_cycle_content_retries_past_four_failed_candidates_and_prefers_existing_tamil_summary():
    ws, src = _make_workspace(enable_text_only_fallback=False)
    prep_now = datetime(2026, 12, 29, 16, 0, tzinfo=dt_timezone.utc)  # 21:30 IST
    slot_date = get_ist_date(prep_now)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=prep_now)
    for sl in slots:
        if sl.slot_time_ist != "22:05":
            sl.status = DailyReelSlot.Status.SKIPPED
            sl.skip_or_error_reason = "Fixture"
            sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])

    # 5 higher-ranked untranslated stories that fail per-article Tamil validation.
    bad_ids = set()
    for i in range(5):
        art = _make_article(
            ws,
            src,
            i,
            published_at=prep_now - timedelta(minutes=10 + i),
            rank_score=float(100 - i),
            rights_status=NewsArticle.ImageRightsStatus.APPROVED,
        )
        bad_ids.add(art.id)

    # 6th story already has a valid Tamil summary and cleared image rights.
    clean_alt = _make_article(
        ws,
        src,
        99,
        published_at=prep_now - timedelta(hours=3),
        rank_score=10.0,
        rights_status=NewsArticle.ImageRightsStatus.APPROVED,
    )
    _make_clean_tamil_summary(clean_alt)

    def _fail_per_article(art, language="ta"):
        if art.id in bad_ids:
            raise ValueError("Tamil translation failed validation: headline contains foreign script.")
        return _make_clean_tamil_summary(art)

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch("apps.ai_agents.services.summarize_article_with_gemini", side_effect=_fail_per_article),
    ):
        res = prepare_cycle_content(ws, cycle_index=12, slot_date_ist=slot_date, dry_run=True, now=prep_now)

    slot_2205 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:05")
    assert res["images_prepared"] == 1
    assert slot_2205.status == DailyReelSlot.Status.RENDERING
    assert slot_2205.article_id == clean_alt.id


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True, CYCLE_PREPARE_LEAD_MINUTES=35)
def test_prepare_cycle_content_defers_with_real_ai_quota_reason_and_rescues_cached_tamil_summary():
    ws, src = _make_workspace(enable_text_only_fallback=False)
    prep_now = datetime(2026, 12, 29, 16, 0, tzinfo=dt_timezone.utc)  # 21:30 IST
    slot_date = get_ist_date(prep_now)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=prep_now)
    for sl in slots:
        if sl.slot_time_ist not in {"22:05", "22:10"}:
            sl.status = DailyReelSlot.Status.SKIPPED
            sl.skip_or_error_reason = "Fixture"
            sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])

    # Two untranslated articles + ONE alternate that already has a valid Tamil summary.
    _make_article(ws, src, 1, published_at=prep_now - timedelta(minutes=10), rank_score=95.0)
    _make_article(ws, src, 2, published_at=prep_now - timedelta(minutes=15), rank_score=90.0)
    cached_ta = _make_article(ws, src, 3, published_at=prep_now - timedelta(minutes=20), rank_score=80.0)
    _make_clean_tamil_summary(cached_ta)

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch(
            "apps.ai_agents.services.summarize_article_with_gemini",
            side_effect=RuntimeError("Daily free-tier AI request quota reached. Remaining jobs paused."),
        ) as mock_gem,
    ):
        res = prepare_cycle_content(ws, cycle_index=12, slot_date_ist=slot_date, dry_run=True, now=prep_now)

    # Gemini must be called only ONCE before pivoting to cached Tamil summaries & deferring the second slot.
    assert mock_gem.call_count == 1
    assert res["images_prepared"] == 1
    assert res["deferred_count"] == 1
    assert res["deferred"] is True
    assert res["retry_after_utc"] is not None

    slot_2205 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:05")
    slot_2210 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:10")
    assert slot_2205.status == DailyReelSlot.Status.RENDERING
    assert slot_2205.article_id == cached_ta.id

    assert slot_2210.status == DailyReelSlot.Status.PENDING
    assert slot_2210.skip_or_error_reason.startswith("Deferred until IST quota reset")
    assert "free-tier ai request quota" in slot_2210.skip_or_error_reason.lower()
    assert slot_2210.article_id is None


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True, CYCLE_PREPARE_LEAD_MINUTES=35)
def test_prepare_cycle_content_missing_gemini_key_records_exact_skip_reason():
    ws, src = _make_workspace(enable_text_only_fallback=False)
    prep_now = datetime(2026, 12, 29, 16, 0, tzinfo=dt_timezone.utc)  # 21:30 IST
    slot_date = get_ist_date(prep_now)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=prep_now)
    for sl in slots:
        if sl.slot_time_ist != "22:05":
            sl.status = DailyReelSlot.Status.SKIPPED
            sl.skip_or_error_reason = "Fixture"
            sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])

    _make_article(ws, src, 1, published_at=prep_now - timedelta(minutes=10), rank_score=95.0)
    _make_article(ws, src, 2, published_at=prep_now - timedelta(minutes=15), rank_score=90.0)

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch(
            "apps.ai_agents.services.summarize_article_with_gemini",
            side_effect=RuntimeError("GEMINI_API_KEY is not configured on the backend."),
        ) as mock_gem,
    ):
        res = prepare_cycle_content(ws, cycle_index=12, slot_date_ist=slot_date, dry_run=True, now=prep_now)

    assert mock_gem.call_count == 1
    assert res["images_prepared"] == 0
    assert res["skipped_count"] == 1
    assert res["deferred_count"] == 0
    slot_2205 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:05")
    assert slot_2205.status == DailyReelSlot.Status.SKIPPED
    assert "GEMINI_API_KEY" in slot_2205.skip_or_error_reason
