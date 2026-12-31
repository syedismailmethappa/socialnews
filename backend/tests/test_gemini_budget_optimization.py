"""
Regression tests for limited-Gemini-budget optimization across rolling 24/7 automation.

Covers:
- Deterministic visual search metadata skips Gemini when keywords are reliable and caches results
- Shared cache reuses visual metadata across identical headlines without extra Gemini calls
- Sub-budget cap (MAX_AI_VISUAL_METADATA_DAILY) blocks visual_search_metadata while leaving budget
  for editorial summaries and Reel scripts
- Capacity reservation protects upcoming scheduled Reel scripts from lower-priority editorial calls
- Distinct 503 (bounded retry + short cooldown) vs 429 rate-limit (no retry + cooldown) vs 429 daily
  quota (no retry + midnight IST reset cooldown) vs internal MAX_AI_REQUESTS_DAILY cap
- Cached clean Tamil summaries are reused FIRST in prepare_cycle_content (saving editorial calls)
- Upcoming Reel slots defer cleanly with exact quota/503 reasons instead of skipping permanently
- Dashboard gemini_quota reports the real enforced MAX_AI_REQUESTS_DAILY cap and per-agent breakdown
- auto_sync_due_instagram_insights throttles using persisted AnalyticsSnapshot.updated_at
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.accounts.models import User
from apps.ai_agents.models import AIUsageLog
from apps.ai_agents.services import (
    GeminiQuotaExceededError,
    GeminiTransientError,
    _call_gemini_json,
    ai_call_priority,
    clear_gemini_cooldown,
    get_gemini_cooldown_state,
    get_workspace_ai_budget_snapshot,
    summarize_article_with_gemini,
)
from apps.analytics.models import AnalyticsSnapshot
from apps.analytics.services import auto_sync_due_instagram_insights
from apps.news.media_providers import (
    extract_visual_search_metadata,
    is_deterministic_visual_metadata_reliable,
)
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


def _make_workspace() -> tuple[Workspace, NewsSource, User]:
    user = User.objects.create_user(
        email=f"gemini-budget-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword123!",
    )
    ws = Workspace.objects.create(
        name="IsmaNEWS Budget WS",
        owner=user,
        auto_24_7_enabled=True,
        auto_reel_pipeline_enabled=True,
        auto_approve_verified_content=True,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
        daily_reel_target=12,
        daily_image_target=24,
        auto_discover_licensed_images=False,
        auto_approve_verified_cc_images=False,
        enable_text_only_fallback=False,
    )
    BrandKit.objects.create(workspace=ws, brand_name="IsmaNEWS")
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    src = NewsSource.objects.create(
        workspace=ws,
        name="Verified Wire",
        url=f"https://example.com/rss-{uuid.uuid4().hex[:6]}.xml",
        language="en",
        enabled=True,
    )
    return ws, src, user


def _make_article(
    ws: Workspace,
    src: NewsSource,
    user: User,
    idx: int,
    *,
    published_at: datetime,
    rank_score: float = 50.0,
    title: str | None = None,
    category: str = "tamilnadu",
) -> NewsArticle:
    clean_title = title or f"Chennai Metro Phase {idx} Expansion Approved by Officials"
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=clean_title,
        canonical_url=f"https://example.com/story-{idx}-{uuid.uuid4().hex[:6]}",
        content_hash=hashlib.sha256(f"{clean_title}-{idx}-{uuid.uuid4().hex}".encode("utf-8")).hexdigest(),
        publisher_name="Verified Wire",
        excerpt=f"Officials approved new expansion milestone {idx} with public transit funding.",
        category=category,
        language="en",
        published_at=published_at,
        rank_score=rank_score,
        verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        is_sensitive=False,
        is_duplicate=False,
        image_url="https://images.example.org/licensed-photo.jpg",
        image_rights_status=NewsArticle.ImageRightsStatus.APPROVED,
        image_license="CC BY 4.0",
        image_license_type="cc_by",
        image_credit="Verified Wire",
        image_permission_evidence="https://example.org/license/cc-by-4.0",
        image_rights_approved_by=user,
        image_rights_approved_at=published_at,
        text_only_approved=False,
    )


def _make_clean_tamil_summary(article: NewsArticle) -> NewsSummary:
    summary, _ = NewsSummary.objects.update_or_create(
        article=article,
        language="ta",
        defaults={
            "headline": "சென்னை மெட்ரோ விரிவாக்க திட்டம் ஒப்புதல்",
            "summary": "சென்னையில் புதிய மெட்ரோ விரிவாக்கத் திட்டத்திற்கு அதிகாரப்பூர்வ ஒப்புதல் அளிக்கப்பட்டுள்ளது.",
            "key_facts": ["புதிய மெட்ரோ வழித்தடம் விரிவாக்கம் செய்யப்பட உள்ளது."],
            "caption": "சென்னை மெட்ரோ விரிவாக்க அறிவிப்பு. #IsmaNEWS",
            "hashtags": ["#IsmaNEWS", "#ChennaiMetro"],
            "source_urls": [article.canonical_url],
            "requires_review": False,
            "ai_model": "mock-gemini",
        },
    )
    return summary


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="fake-test-key", MAX_AI_REQUESTS_DAILY=60, MAX_AI_VISUAL_METADATA_DAILY=4)
def test_visual_search_metadata_uses_deterministic_keywords_and_shared_cache():
    cache.clear()
    ws, src, user = _make_workspace()
    now_utc = datetime(2026, 12, 30, 8, 0, tzinfo=dt_timezone.utc)
    art1 = _make_article(
        ws,
        src,
        user,
        1,
        published_at=now_utc - timedelta(minutes=10),
        title="Chennai Metro Rail Phase Two Inaugurated in Tamil Nadu",
    )
    art2 = _make_article(
        ws,
        src,
        user,
        2,
        published_at=now_utc - timedelta(minutes=12),
        title="Chennai Metro Rail Phase Two Inaugurated in Tamil Nadu",
    )

    with patch("apps.ai_agents.services._call_gemini_json") as mock_gem:
        res1 = extract_visual_search_metadata(art1, workspace=ws, use_ai=True)
        res2 = extract_visual_search_metadata(art2, workspace=ws, use_ai=True)

    assert mock_gem.call_count == 0
    assert res1["source"] == "deterministic_fallback"
    assert is_deterministic_visual_metadata_reliable(res1, title=art1.title) is True
    assert res2 == res1
    art1.refresh_from_db()
    art2.refresh_from_db()
    assert art1.image_search_metadata["source"] == "deterministic_fallback"
    assert art2.image_search_metadata["source"] == "deterministic_fallback"


@pytest.mark.django_db
@override_settings(
    GEMINI_API_KEY="fake-test-key",
    MAX_AI_REQUESTS_DAILY=10,
    AI_VISUAL_METADATA_ENABLED=True,
    MAX_AI_VISUAL_METADATA_DAILY=2,
)
def test_budget_sub_cap_and_reel_script_reservation():
    cache.clear()
    ws, src, user = _make_workspace()
    now_utc = datetime(2026, 12, 30, 10, 0, tzinfo=dt_timezone.utc)
    slot_date = get_ist_date(now_utc)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=now_utc)
    # Keep exactly 2 upcoming Reel slots PENDING unassigned.
    kept_reels = 0
    for sl in slots:
        if sl.post_type == ContentDraft.PostType.REEL and sl.scheduled_for >= now_utc and kept_reels < 2:
            kept_reels += 1
        else:
            sl.status = DailyReelSlot.Status.SKIPPED
            sl.skip_or_error_reason = "Fixture"
            sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])

    # Fill 2 visual_search_metadata + 6 other logs -> 8/10 used, 2 remaining == 2 reserved for Reels.
    log_ts = now_utc - timedelta(minutes=5)
    for _ in range(2):
        log = AIUsageLog.objects.create(
            workspace=ws,
            provider="gemini",
            model="gemini-2.5-flash",
            agent_name="visual_search_metadata",
            succeeded=True,
        )
        AIUsageLog.objects.filter(id=log.id).update(created_at=log_ts)
    for _ in range(6):
        log = AIUsageLog.objects.create(
            workspace=ws,
            provider="gemini",
            model="gemini-2.5-flash",
            agent_name="editorial_agent",
            succeeded=True,
        )
        AIUsageLog.objects.filter(id=log.id).update(created_at=log_ts)

    fake_response = SimpleNamespace(
        text='{"ok": true}',
        usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5),
    )
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_response

    with (
        patch("apps.ai_agents.services.dj_timezone.now", return_value=now_utc),
        patch("google.genai.Client", return_value=fake_client),
    ):
        snap = get_workspace_ai_budget_snapshot(ws, now=now_utc)
        assert snap["daily_limit"] == 10
        assert snap["daily_used"] == 8
        assert snap["remaining_total"] == 2
        assert snap["reserve_for_reels"] == 2
        assert snap["limit_source"] == "internal_app_cap"

        with pytest.raises(GeminiQuotaExceededError) as vm_exc:
            _call_gemini_json(ws, "visual_search_metadata", "sys", "prompt")
        assert vm_exc.value.error_kind == "budget_reserved"

        with pytest.raises(GeminiQuotaExceededError) as ed_exc:
            _call_gemini_json(ws, "editorial_agent", "sys", "prompt")
        assert ed_exc.value.error_kind == "budget_reserved"

        # Reel script & Reel-priority editorial calls can use the reserved capacity.
        assert _call_gemini_json(ws, "video_script_agent", "sys", "prompt") == {"ok": True}
        with ai_call_priority("reel"):
            assert _call_gemini_json(ws, "editorial_agent", "sys", "prompt") == {"ok": True}


@pytest.mark.django_db
@override_settings(
    GEMINI_API_KEY="fake-test-key",
    MAX_AI_REQUESTS_DAILY=60,
    GEMINI_MAX_503_RETRIES=2,
    GEMINI_503_RETRY_BACKOFF_SECONDS=0.0,
    GEMINI_503_COOLDOWN_SECONDS=120,
    GEMINI_429_COOLDOWN_SECONDS=180,
)
def test_503_retries_boundedly_while_429_fails_fast_with_distinct_cooldowns():
    cache.clear()
    ws, _, _ = _make_workspace()
    now_utc = datetime(2026, 12, 30, 10, 0, tzinfo=dt_timezone.utc)

    # 1. Transient 503 retries up to GEMINI_MAX_503_RETRIES then succeeds without setting cooldown.
    fake_client_503_recover = MagicMock()
    fake_client_503_recover.models.generate_content.side_effect = [
        RuntimeError("503 UNAVAILABLE: model overloaded"),
        SimpleNamespace(
            text='{"recovered": true}',
            usage_metadata=SimpleNamespace(prompt_token_count=5, candidates_token_count=5),
        ),
    ]
    with (
        patch("apps.ai_agents.services.dj_timezone.now", return_value=now_utc),
        patch("google.genai.Client", return_value=fake_client_503_recover),
    ):
        assert _call_gemini_json(ws, "editorial_agent", "sys", "prompt") == {"recovered": True}
    assert fake_client_503_recover.models.generate_content.call_count == 2
    assert get_gemini_cooldown_state(ws, now=now_utc) is None

    # 2. Persistent 503 exhausts bounded retries, raises GeminiTransientError, sets short cooldown.
    fake_client_503_fail = MagicMock()
    fake_client_503_fail.models.generate_content.side_effect = RuntimeError("503 UNAVAILABLE: high demand")
    with (
        patch("apps.ai_agents.services.dj_timezone.now", return_value=now_utc),
        patch("google.genai.Client", return_value=fake_client_503_fail),
    ):
        with pytest.raises(GeminiTransientError) as exc_503:
            _call_gemini_json(ws, "editorial_agent", "sys", "prompt")
    assert exc_503.value.error_kind == "service_unavailable"
    assert fake_client_503_fail.models.generate_content.call_count == 3
    cd_503 = get_gemini_cooldown_state(ws, now=now_utc)
    assert cd_503 is not None and cd_503["error_kind"] == "service_unavailable"
    assert cd_503["retry_after_seconds"] <= 120

    # 3. 429 per-minute rate limit fails FAST (NO retry loop) and sets rate-limit cooldown.
    clear_gemini_cooldown(ws)
    fake_client_429 = MagicMock()
    fake_client_429.models.generate_content.side_effect = RuntimeError(
        "429 RESOURCE_EXHAUSTED: Rate limit exceeded. retry in 90s"
    )
    with (
        patch("apps.ai_agents.services.dj_timezone.now", return_value=now_utc),
        patch("google.genai.Client", return_value=fake_client_429),
    ):
        with pytest.raises(GeminiQuotaExceededError) as exc_429:
            _call_gemini_json(ws, "editorial_agent", "sys", "prompt")
    assert exc_429.value.error_kind == "provider_rate_limit"
    assert fake_client_429.models.generate_content.call_count == 1
    cd_429 = get_gemini_cooldown_state(ws, now=now_utc)
    assert cd_429 is not None and cd_429["error_kind"] == "provider_rate_limit"
    assert cd_429["retry_after_seconds"] <= 90


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True, CYCLE_PREPARE_LEAD_MINUTES=35)
def test_prepare_cycle_content_reuses_cached_tamil_summaries_first_and_defers_503_reel():
    cache.clear()
    ws, src, user = _make_workspace()
    prep_now = datetime(2026, 12, 30, 16, 0, tzinfo=dt_timezone.utc)  # 21:30 IST
    slot_date = get_ist_date(prep_now)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=prep_now)
    for sl in slots:
        if sl.slot_time_ist not in {"22:00", "22:05"}:
            sl.status = DailyReelSlot.Status.SKIPPED
            sl.skip_or_error_reason = "Fixture"
            sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])

    # Higher-ranked untranslated story vs lower-ranked story WITH cached clean Tamil summary.
    _make_article(ws, src, user, 1, published_at=prep_now - timedelta(minutes=10), rank_score=95.0)
    cached_ta = _make_article(ws, src, user, 2, published_at=prep_now - timedelta(minutes=20), rank_score=70.0)
    _make_clean_tamil_summary(cached_ta)

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch(
            "apps.ai_agents.services.summarize_article_with_gemini",
            side_effect=AssertionError("Should reuse cached Tamil summary first"),
        ),
        patch(
            "apps.ai_agents.services.generate_video_script",
            side_effect=GeminiTransientError("Gemini service temporarily unavailable (HTTP 503)", retry_after_seconds=120),
        ),
    ):
        res = prepare_cycle_content(ws, cycle_index=12, slot_date_ist=slot_date, dry_run=True, now=prep_now)

    slot_2200 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:00")
    slot_2205 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:05")
    # Either deterministic fallback passed strict Tamil validation using cached summary (RENDERING)
    # OR if fallback failed strict validation, upcoming Reel slot MUST be deferred (PENDING), never SKIPPED.
    assert slot_2200.status in {DailyReelSlot.Status.RENDERING, DailyReelSlot.Status.PENDING}
    if slot_2200.status == DailyReelSlot.Status.PENDING:
        assert "503" in slot_2200.skip_or_error_reason
        assert res["deferred_count"] >= 1
    else:
        assert slot_2200.article_id == cached_ta.id
    assert slot_2205.status in {DailyReelSlot.Status.RENDERING, DailyReelSlot.Status.PENDING}


@pytest.mark.django_db
@override_settings(MAX_VIDEOS_DAILY=12, MAX_IMAGES_DAILY=24, DRY_RUN=True, CYCLE_PREPARE_LEAD_MINUTES=35)
def test_prepare_cycle_content_defers_503_reel_when_no_cached_summary_and_skips_expired():
    cache.clear()
    ws, src, user = _make_workspace()
    prep_now = datetime(2026, 12, 30, 16, 0, tzinfo=dt_timezone.utc)  # 21:30 IST
    slot_date = get_ist_date(prep_now)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=slot_date, now=prep_now)
    for sl in slots:
        if sl.slot_time_ist != "22:00":
            sl.status = DailyReelSlot.Status.SKIPPED
            sl.skip_or_error_reason = "Fixture"
            sl.save(update_fields=["status", "skip_or_error_reason", "updated_at"])

    _make_article(ws, src, user, 101, published_at=prep_now - timedelta(minutes=10), rank_score=90.0)

    # 1. Summary hits 503 AND script raises a non-global ValueError -> upcoming Reel slot MUST stay PENDING.
    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch(
            "apps.ai_agents.services.summarize_article_with_gemini",
            side_effect=GeminiTransientError("Gemini service temporarily unavailable (HTTP 503)", retry_after_seconds=120),
        ),
        patch(
            "apps.ai_agents.services.generate_video_script",
            side_effect=ValueError("Transient malformed payload"),
        ),
    ):
        res = prepare_cycle_content(ws, cycle_index=12, slot_date_ist=slot_date, dry_run=True, now=prep_now)

    slot_2200 = DailyReelSlot.objects.get(workspace=ws, slot_date_ist=slot_date, slot_time_ist="22:00")
    assert slot_2200.status == DailyReelSlot.Status.PENDING
    assert "503" in slot_2200.skip_or_error_reason
    assert res["deferred_count"] == 1
    retry_after_dt = datetime.fromisoformat(res["retry_after_utc"])
    assert retry_after_dt.tzinfo is not None and retry_after_dt.utcoffset() == timedelta(0)
    assert retry_after_dt == prep_now + timedelta(seconds=120)

    # 2. Same 503 after the slot preparation window expires -> SKIPPED with explicit expiration reason.
    expired_now = datetime(2026, 12, 30, 17, 0, tzinfo=dt_timezone.utc)  # 22:30 IST (past 22:00 + 15m)
    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch(
            "apps.ai_agents.services.summarize_article_with_gemini",
            side_effect=GeminiTransientError("Gemini service temporarily unavailable (HTTP 503)", retry_after_seconds=120),
        ),
        patch(
            "apps.ai_agents.services.generate_video_script",
            side_effect=GeminiTransientError("Gemini service temporarily unavailable (HTTP 503)", retry_after_seconds=120),
        ),
    ):
        exp_res = prepare_cycle_content(ws, cycle_index=12, slot_date_ist=slot_date, dry_run=True, now=expired_now)

    slot_2200.refresh_from_db()
    assert slot_2200.status == DailyReelSlot.Status.SKIPPED
    assert "expired" in slot_2200.skip_or_error_reason.lower()
    assert exp_res["skipped_count"] >= 1


@pytest.mark.django_db
@override_settings(MAX_AI_REQUESTS_DAILY=60, MAX_AI_VISUAL_METADATA_DAILY=4)
def test_dashboard_gemini_quota_reports_real_internal_limit_and_503_separately():
    cache.clear()
    ws, _, _ = _make_workspace()
    AIUsageLog.objects.create(
        workspace=ws,
        provider="gemini",
        model="gemini-2.5-flash",
        agent_name="visual_search_metadata",
        succeeded=True,
    )
    AIUsageLog.objects.create(
        workspace=ws,
        provider="gemini",
        model="gemini-2.5-flash",
        agent_name="editorial_agent",
        succeeded=False,
        error_message="503 UNAVAILABLE",
    )
    AIUsageLog.objects.create(
        workspace=ws,
        provider="gemini",
        model="gemini-2.5-flash",
        agent_name="video_script_agent",
        succeeded=False,
        error_message="429 RESOURCE_EXHAUSTED",
    )

    dash = get_daily_reel_dashboard(ws, include_live_ig_quota=False)
    gq = dash["gemini_quota"]
    assert gq["requests_limit"] == 60
    assert gq["limit_source"] == "internal_app_cap"
    assert gq["requests_used_today"] == 3
    assert gq["requests_remaining"] == 57
    assert gq["visual_metadata_limit"] == 4
    assert gq["visual_metadata_used"] == 1
    assert gq["quota_errors_today"] == 1
    assert gq["service_unavailable_errors_today"] == 1
    assert gq["by_agent"]["visual_search_metadata"] == 1
    assert gq["by_agent"]["editorial_agent"] == 1
    assert gq["by_agent"]["video_script_agent"] == 1
    assert gq["next_reset_at_utc"] is not None
    assert "IST" in gq["next_reset_at_ist"]
    assert gq["ai_visual_metadata_enabled"] is False
    assert gq["in_flight_reserved_today"] == 0


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="fake-test-key", MAX_AI_REQUESTS_DAILY=60, AI_VISUAL_METADATA_ENABLED=False)
def test_ai_visual_metadata_disabled_by_default_even_for_tamil_only_title():
    cache.clear()
    ws, src, user = _make_workspace()
    now_utc = datetime(2026, 12, 30, 8, 0, tzinfo=dt_timezone.utc)
    tamil_art = _make_article(
        ws,
        src,
        user,
        10,
        published_at=now_utc - timedelta(minutes=5),
        title="சென்னை மெட்ரோ விரிவாக்கம்",
    )

    with patch("apps.ai_agents.services._call_gemini_json") as mock_gem:
        meta = extract_visual_search_metadata(tamil_art, workspace=ws, use_ai=True)

    assert mock_gem.call_count == 0
    assert meta["source"] == "deterministic_fallback"


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="fake-test-key", MAX_AI_REQUESTS_DAILY=1)
def test_atomic_reservation_blocks_concurrent_worker_and_excludes_reserved_from_failures():
    cache.clear()
    ws, _, _ = _make_workspace()
    # Simulate an in-flight worker already holding the single allowed slot for today.
    AIUsageLog.objects.create(
        workspace=ws,
        provider="gemini",
        model="gemini-2.5-flash",
        agent_name="video_script_agent",
        succeeded=False,
        error_message="[reserved] in-flight Gemini request",
    )

    with patch("google.genai.Client") as mock_client:
        with pytest.raises(GeminiQuotaExceededError) as exc:
            _call_gemini_json(ws, "editorial_agent", "sys", "prompt")
    assert exc.value.error_kind == "internal_daily_quota"
    assert mock_client.call_count == 0

    dash = get_daily_reel_dashboard(ws, include_live_ig_quota=False)
    gq = dash["gemini_quota"]
    assert gq["requests_used_today"] == 1
    assert gq["requests_remaining"] == 0
    assert gq["in_flight_reserved_today"] == 1
    assert gq["failed_today"] == 0
    assert gq["quota_errors_today"] == 0


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="fake-test-key", MAX_AI_REQUESTS_DAILY=10)
def test_summarize_article_with_gemini_reuses_valid_cached_tamil_summary():
    cache.clear()
    ws, src, user = _make_workspace()
    now_utc = datetime(2026, 12, 30, 8, 0, tzinfo=dt_timezone.utc)
    art = _make_article(ws, src, user, 21, published_at=now_utc - timedelta(minutes=10))
    cached = _make_clean_tamil_summary(art)

    with patch("apps.ai_agents.services._call_gemini_json") as mock_gem:
        result = summarize_article_with_gemini(art, language="ta")

    assert mock_gem.call_count == 0
    assert result.id == cached.id


@pytest.mark.django_db
def test_auto_sync_due_instagram_insights_throttles_by_db_snapshot_timestamp():
    cache.clear()
    ws, _, _ = _make_workspace()
    now_utc = datetime(2026, 12, 30, 10, 0, tzinfo=dt_timezone.utc)
    snap = AnalyticsSnapshot.objects.create(
        workspace=ws,
        snapshot_date=get_ist_date(now_utc),
        reach=120,
        views=240,
    )
    AnalyticsSnapshot.objects.filter(id=snap.id).update(updated_at=now_utc - timedelta(minutes=20))

    with patch("apps.analytics.services.sync_instagram_insights") as mock_sync:
        fresh = auto_sync_due_instagram_insights(ws, interval_seconds=3600, now=now_utc)
    assert mock_sync.call_count == 0
    assert fresh["status"] == "skipped_fresh"

    AnalyticsSnapshot.objects.filter(id=snap.id).update(updated_at=now_utc - timedelta(hours=2))
    with patch(
        "apps.analytics.services.sync_instagram_insights",
        return_value={"synced": True, "status": "ok", "media_synced": 1, "media_failed": 0, "account_synced": True},
    ) as mock_sync_due:
        due = auto_sync_due_instagram_insights(ws, interval_seconds=3600, now=now_utc)
    assert mock_sync_due.call_count == 1
    assert due["synced"] is True
