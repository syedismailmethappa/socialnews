"""
Regression tests for:
1. 100% Tamil-only automated Reel narration pipeline:
   - Pronunciation normalization (required news terms, acronyms, numbers, percentages).
   - Workspace pronunciation_map overrides.
   - Standard vs. confirmed breaking Tamil anchor intros and required outro.
   - Duplicate headline/intro/outro removal.
   - Strict pre-TTS rejection of untranslated English/Roman-script words.
   - Workspace Tamil voice preference (including ta-IN-ValluvarNeural) with zero English fallback.
   - 1:1 SRT/ASS subtitle synchronization with normalized Tamil spoken script.
2. Automatic cycle eligibility safeguards:
   - Excludes sensitive, unverified, duplicate, rejected, and unresolved-rights articles.
"""
from __future__ import annotations

import json
import sys
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_agents.services import VideoScriptSceneSchema, VideoScriptSchema, generate_video_script
from apps.automation.models import AutomationJob
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle, NewsSource, NewsSummary
from apps.publishing.daily_reels import (
    _pick_tamil_voice,
    ensure_daily_reel_slots,
    is_article_eligible_for_auto_reel,
    prepare_cycle_content,
    recover_slot_with_alternate_article,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, ScheduledPost
from apps.videos.models import VideoProject, VideoScene, VoiceConfiguration
from apps.videos.tamil_narration import (
    DEFAULT_TAMIL_FEMALE_VOICE,
    DEFAULT_TAMIL_MALE_VOICE,
    TAMIL_BREAKING_INTRO,
    TAMIL_OUTRO,
    TAMIL_STANDARD_INTRO,
    detect_foreign_scripts,
    is_confirmed_breaking_news,
    is_valid_tamil_voice_id,
    normalize_tamil_narration,
    number_to_tamil_words,
    pick_preferred_tamil_voice_entry,
    prepare_tamil_reel_narration,
    validate_tamil_narration,
    validate_tamil_video_bundle,
)
from apps.videos.urls import _build_deterministic_scenes
from apps.videos.voice_defaults import ensure_workspace_default_voices
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from workers.tts_provider import (  # noqa: E402
    TTSProviderError,
    TTSResult,
    build_ass_subtitles,
    build_srt_subtitles,
    resolve_edge_voice_for_language,
    resolve_google_voice_for_language,
)
from workers.video_worker import VideoWorkerError, _process_video_job, main as video_worker_main  # noqa: E402


def test_required_tamil_pronunciation_normalizations():
    expected_pairs = [
        ("Breaking News", "முக்கியச் செய்தி"),
        ("World News", "உலகச் செய்திகள்"),
        ("India", "இந்தியா"),
        ("Artificial Intelligence", "செயற்கை நுண்ணறிவு"),
        ("Technology", "தொழில்நுட்பம்"),
        ("NASA", "நாசா"),
        ("Instagram", "இன்ஸ்டாகிராம்"),
        ("BBC", "பி.பி.சி."),
        ("2026", "இரண்டாயிரத்து இருபத்தாறு"),
        ("50%", "ஐம்பது சதவீதம்"),
    ]
    for source, expected in expected_pairs:
        actual = normalize_tamil_narration(source)
        assert actual == expected, f"{source!r} -> expected {expected!r}, got {actual!r}"
        ok, reasons, offending = validate_tamil_narration(actual, min_tamil_chars=2)
        assert ok, f"Normalized {source!r} still failed Tamil validation: {reasons} {offending}"


def test_number_to_tamil_words_common_news_figures():
    assert number_to_tamil_words(0) == "பூஜ்ஜியம்"
    assert number_to_tamil_words(50) == "ஐம்பது"
    assert number_to_tamil_words(100) == "நூறு"
    assert number_to_tamil_words(2026) == "இரண்டாயிரத்து இருபத்தாறு"
    assert number_to_tamil_words(100000) == "ஒரு லட்சம்"


def test_workspace_pronunciation_map_overrides_are_applied():
    normalized = normalize_tamil_narration(
        "SpaceTech launch India 2026",
        pronunciation_map={"SpaceTech": "ஸ்பேஸ்டெக்", "launch": "ஏவுதல்"},
    )
    assert "ஸ்பேஸ்டெக்" in normalized
    assert "இந்தியா" in normalized
    assert "இரண்டாயிரத்து இருபத்தாறு" in normalized
    ok, reasons, _ = validate_tamil_narration(normalized)
    assert ok, reasons


def test_tamil_anchor_intro_breaking_intro_outro_and_deduplication():
    headline = "நாசா 2026 இல் புதிய விண்வெளி திட்டத்தை அறிவித்தது."
    raw_body = (
        f"{TAMIL_STANDARD_INTRO} {headline} {headline} "
        "இந்தியா மற்றும் BBC இணைந்து 50% வளர்ச்சியைப் பதிவு செய்துள்ளன. "
        f"{TAMIL_OUTRO}"
    )

    ordinary = prepare_tamil_reel_narration(raw_body, is_breaking=False)
    assert ordinary["is_valid"], ordinary["reasons"]
    assert ordinary["script"].startswith(TAMIL_STANDARD_INTRO)
    assert ordinary["script"].endswith(TAMIL_OUTRO)
    assert ordinary["script"].count(TAMIL_STANDARD_INTRO) == 1
    assert ordinary["script"].count(TAMIL_OUTRO) == 1
    assert ordinary["script"].count("விண்வெளி திட்டத்தை") == 1
    assert "பி.பி.சி." in ordinary["script"]
    assert "ஐம்பது சதவீதம்" in ordinary["script"]
    assert "இரண்டாயிரத்து இருபத்தாறு" in ordinary["script"]

    breaking = prepare_tamil_reel_narration(
        "இந்தியா முக்கிய அறிக்கையை வெளியிட்டது.",
        is_breaking=True,
    )
    assert breaking["is_valid"], breaking["reasons"]
    assert breaking["script"].startswith(TAMIL_BREAKING_INTRO)
    assert breaking["script"].endswith(TAMIL_OUTRO)


def test_confirmed_breaking_news_requires_verification():
    assert is_confirmed_breaking_news(category="breaking_news", verification_status="verified") is True
    assert is_confirmed_breaking_news(template_id="breaking_news", verification_status="editorial_approved") is True
    assert is_confirmed_breaking_news(category="breaking_news", verification_status="unverified") is False
    assert is_confirmed_breaking_news(category="technology", verification_status="verified") is False


def test_strict_validator_blocks_untranslated_english_sentences():
    mixed = "வணக்கம். இது இஸ்மா தமிழ் செய்திகள். Today parliament passed an unexpected emergency bill."
    ok, reasons, offending = validate_tamil_narration(mixed)
    assert ok is False
    assert reasons
    assert "parliament" in offending

    english_only = "Breaking News from World Desk about global markets."
    ok2, _, offending2 = validate_tamil_narration(english_only)
    assert ok2 is False
    assert offending2


def test_tts_providers_never_fall_back_to_english_for_tamil():
    assert is_valid_tamil_voice_id("ta-IN-ValluvarNeural") is True
    assert is_valid_tamil_voice_id("ta-IN-PallaviNeural") is True
    assert is_valid_tamil_voice_id("en-IN-NeerjaNeural") is False
    assert is_valid_tamil_voice_id("") is False

    assert resolve_edge_voice_for_language("ta", DEFAULT_TAMIL_MALE_VOICE) == DEFAULT_TAMIL_MALE_VOICE
    assert resolve_edge_voice_for_language("ta", DEFAULT_TAMIL_FEMALE_VOICE) == DEFAULT_TAMIL_FEMALE_VOICE
    assert resolve_edge_voice_for_language("ta", None) == DEFAULT_TAMIL_MALE_VOICE
    with pytest.raises(TTSProviderError):
        resolve_edge_voice_for_language("ta", "en-IN-NeerjaNeural")

    assert resolve_google_voice_for_language("ta", "ta-IN-Wavenet-B") == ("ta-IN", "ta-IN-Wavenet-B")
    with pytest.raises(TTSProviderError):
        resolve_google_voice_for_language("ta", "en-IN-Wavenet-D")


def test_pick_preferred_tamil_voice_respects_valluvar_preference():
    pallavi = SimpleNamespace(
        language="ta",
        voice_id="ta-IN-PallaviNeural",
        pronunciation_map={},
    )
    valluvar = SimpleNamespace(
        language="ta",
        voice_id="ta-IN-ValluvarNeural",
        pronunciation_map={"is_default": True},
    )
    english = SimpleNamespace(
        language="en",
        voice_id="en-IN-NeerjaNeural",
        pronunciation_map={"is_default": True},
    )
    assert pick_preferred_tamil_voice_entry([english, pallavi, valluvar]) is valluvar
    assert pick_preferred_tamil_voice_entry([english]) is None


def test_subtitles_sync_with_final_normalized_tamil_script():
    prepared = prepare_tamil_reel_narration(
        "India Artificial Intelligence 2026 50% report",
        is_breaking=False,
    )
    assert prepared["is_valid"], prepared["reasons"]
    spoken = prepared["script"]

    srt_text, _ = build_srt_subtitles(spoken, 18.0)
    ass_text, _ = build_ass_subtitles(spoken, 18.0, language="ta")
    srt_spoken = " ".join(
        line.strip()
        for line in srt_text.splitlines()
        if line.strip() and not line.strip().isdigit() and "-->" not in line
    )
    assert srt_spoken == spoken
    assert TAMIL_STANDARD_INTRO in srt_spoken
    assert "இரண்டாயிரத்து இருபத்தாறு" in srt_spoken
    assert "ஐம்பது சதவீதம்" in srt_spoken
    assert TAMIL_OUTRO in srt_spoken
    assert "Noto Sans Tamil" in ass_text
    assert "செயற்கை நுண்ணறிவு" in ass_text


@pytest.mark.django_db
def test_pick_tamil_voice_and_deterministic_scenes_and_rights_filter():
    User = get_user_model()
    owner = User.objects.create_user(email="ta_owner@test.local", password="StrongPassword123!")
    ws = Workspace.objects.create(name="Tamil Voice WS", owner=owner)
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)

    VoiceConfiguration.objects.create(
        workspace=ws,
        name="Pallavi",
        provider="edge_tts",
        language="ta",
        voice_id="ta-IN-PallaviNeural",
        gender="female",
    )
    male = VoiceConfiguration.objects.create(
        workspace=ws,
        name="Valluvar",
        provider="edge_tts",
        language="ta",
        voice_id="ta-IN-ValluvarNeural",
        gender="male",
        pronunciation_map={"is_default": True},
    )
    assert _pick_tamil_voice(ws).id == male.id

    src = NewsSource.objects.create(workspace=ws, name="The Hindu", source_type="rss", url="https://example.com/ta.xml")
    now = datetime(2026, 12, 27, 6, 0, tzinfo=dt_timezone.utc)

    valid_art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="செயற்கை நுண்ணறிவு துறையில் புதிய முன்னேற்றம்",
        excerpt="இந்தியாவில் 2026 இல் தொழில்நுட்ப வளர்ச்சி 50% அதிகரிக்கும்.",
        canonical_url="https://example.com/valid-ta-story",
        publisher_name="BBC",
        published_at=now,
        category="technology",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        content_hash="ta-valid-hash-1",
    )
    NewsSummary.objects.create(
        article=valid_art,
        language="ta",
        headline="செயற்கை நுண்ணறிவு துறையில் புதிய முன்னேற்றம்",
        summary="இந்தியாவில் 2026 இல் தொழில்நுட்ப வளர்ச்சி 50% அதிகரிக்கும்.",
        key_facts=["வளர்ச்சி 50% உயர்வு."],
        caption="தமிழ் செய்தி",
        hashtags=["#TamilNews"],
    )

    det = _build_deterministic_scenes([valid_art], "ta", 30)
    # opening_hook represents the visual card headline; spoken intro lives in narration_script.
    assert det["opening_hook"] == valid_art.title
    assert det["scenes"][0]["headline"] == valid_art.title
    assert det["narration_script"].startswith(TAMIL_STANDARD_INTRO)
    assert det["narration_script"].count(TAMIL_STANDARD_INTRO) == 1
    assert det["narration_script"].count(TAMIL_OUTRO) == 1
    assert valid_art.title in det["narration_script"]
    assert det["narration_script"].index(TAMIL_STANDARD_INTRO) < det["narration_script"].index(valid_art.title)
    assert det["narration_script"].endswith(TAMIL_OUTRO)
    ok, reasons, _ = validate_tamil_narration(det["narration_script"])
    assert ok, reasons
    assert det["scenes"][0]["source_credit"] == "BBC"

    # Confirmed breaking news uses TAMIL_BREAKING_INTRO while preserving the visual headline.
    valid_art.category = "breaking_news"
    valid_art.save(update_fields=["category"])
    det_breaking = _build_deterministic_scenes([valid_art], "ta", 30)
    assert det_breaking["opening_hook"] == valid_art.title
    assert det_breaking["narration_script"].startswith(TAMIL_BREAKING_INTRO)
    assert det_breaking["narration_script"].count(TAMIL_BREAKING_INTRO) == 1
    assert not det_breaking["narration_script"].startswith(TAMIL_STANDARD_INTRO)
    assert det_breaking["narration_script"].endswith(TAMIL_OUTRO)

    # Restore ordinary category before eligibility assertions
    valid_art.category = "technology"
    valid_art.save(update_fields=["category"])

    # Eligibility filter strictly excludes rights_pending, sensitive, unverified, and duplicate stories
    ok_valid, _ = is_article_eligible_for_auto_reel(valid_art)
    assert ok_valid is True

    pending_rights = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Pending rights story",
        excerpt="Unresolved image rights.",
        canonical_url="https://example.com/pending-rights",
        publisher_name="Wire",
        published_at=now,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=False,
        image_rights_status=NewsArticle.ImageRightsStatus.RIGHTS_PENDING,
        content_hash="ta-pending-rights-1",
    )
    ok_pending, reason_pending = is_article_eligible_for_auto_reel(pending_rights)
    assert ok_pending is False
    assert "rights" in reason_pending.lower()

    sensitive_art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Sensitive story",
        excerpt="Sensitive content.",
        canonical_url="https://example.com/sensitive-story",
        publisher_name="Wire",
        published_at=now,
        is_sensitive=True,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        content_hash="ta-sensitive-1",
    )
    ok_sens, _ = is_article_eligible_for_auto_reel(sensitive_art)
    assert ok_sens is False

    unverified_art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Unverified story",
        excerpt="Needs verification.",
        canonical_url="https://example.com/unverified-story",
        publisher_name="Wire",
        published_at=now,
        verification_status=NewsArticle.VerificationStatus.UNVERIFIED,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        content_hash="ta-unverified-1",
    )
    ok_unv, _ = is_article_eligible_for_auto_reel(unverified_art)
    assert ok_unv is False

    dup_art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Duplicate story",
        excerpt="Duplicate content.",
        canonical_url="https://example.com/dup-story",
        publisher_name="Wire",
        published_at=now,
        is_duplicate=True,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        content_hash="ta-dup-1",
    )
    ok_dup, _ = is_article_eligible_for_auto_reel(dup_art)
    assert ok_dup is False


def test_tamil_bundle_rejects_bengali_and_devanagari_across_all_fields():
    bengali_bad = "பொருளாதார செய்தி \u09ac\u09be\u09a7"
    devanagari_bad = "பொருளாதார செய்தி समाचार"
    clean_ta = "இந்திய பொருளாதார வளர்ச்சி குறித்த முக்கிய தமிழ் செய்தி."
    clean_narration = f"{TAMIL_STANDARD_INTRO} {clean_ta} {TAMIL_OUTRO}"
    clean_srt, _ = build_srt_subtitles(clean_narration, 12.0)
    clean_ass, _ = build_ass_subtitles(clean_narration, 12.0, language="ta")

    def _base_kwargs():
        return {
            "scenes": [
                {
                    "headline": clean_ta,
                    "on_screen_text": "பொருளாதார வளர்ச்சி",
                    "narration_text": clean_ta,
                    "source_credit": "எகனாமிக் டைம்ஸ்",
                }
            ],
            "narration_script": clean_narration,
            "opening_hook": "பொருளாதார செய்தி",
            "ticker": "இந்தியா · எகனாமிக் டைம்ஸ்",
            "subtitles_srt": clean_srt,
            "subtitles_ass": clean_ass,
            "summary": clean_ta,
            "caption": clean_ta,
            "title": "பொருளாதார செய்தி",
            "require_opening_hook": True,
            "require_narration_script": True,
        }

    baseline = validate_tamil_video_bundle(**_base_kwargs())
    assert baseline["is_valid"] is True, baseline

    for bad_text, expected_script in [(bengali_bad, "Bengali"), (devanagari_bad, "Devanagari")]:
        # 1. Per-scene fields: headline, on_screen_text, narration_text
        for sc_field in ("headline", "on_screen_text", "narration_text"):
            kw = _base_kwargs()
            kw["scenes"][0][sc_field] = bad_text
            res = validate_tamil_video_bundle(**kw)
            assert res["is_valid"] is False, f"{sc_field} failed to reject {expected_script}"
            assert any(sc_field in k for k in res["field_errors"]), res
            assert any(expected_script in h["script"] for h in res["foreign_script_hits"]), res
            if bad_text is bengali_bad:
                codes = {h["codepoint"] for h in res["foreign_script_hits"]}
                assert {"U+09AC", "U+09BE", "U+09A7"}.issubset(codes), codes

        # 2. Top-level fields: opening_hook, narration_script, ticker, subtitles_srt, subtitles_ass, summary, caption
        for top_field in (
            "opening_hook",
            "narration_script",
            "ticker",
            "subtitles_srt",
            "subtitles_ass",
            "summary",
            "caption",
        ):
            kw = _base_kwargs()
            if top_field == "subtitles_srt":
                kw[top_field] = f"1\n00:00:00,000 --> 00:00:04,000\n{bad_text}\n"
            elif top_field == "subtitles_ass":
                kw[top_field] = clean_ass.replace(clean_ta.split()[0], bad_text, 1)
            elif top_field == "narration_script":
                kw[top_field] = f"{TAMIL_STANDARD_INTRO} {bad_text} {TAMIL_OUTRO}"
            else:
                kw[top_field] = bad_text
            res = validate_tamil_video_bundle(**kw)
            assert res["is_valid"] is False, f"{top_field} failed to reject {expected_script}"
            assert top_field in res["field_errors"], res
            assert any(expected_script in h["script"] for h in res["foreign_script_hits"]), res


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="fake-gemini-key")
def test_economic_times_bengali_on_screen_text_regeneration_and_save_guard():
    User = get_user_model()
    user = User.objects.create_user(email="et_guard@ismanews.test", password="StrongPassword!123")
    ws = Workspace.objects.create(
        name="IsmaNEWS ET Desk",
        owner=user,
        default_automation_voice_id="ta-IN-ValluvarNeural",
        preferred_languages=["ta"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    ensure_workspace_default_voices(ws)
    valluvar = VoiceConfiguration.objects.get(workspace=ws, voice_id="ta-IN-ValluvarNeural")

    src = NewsSource.objects.create(
        workspace=ws,
        name="Economic Times",
        source_type="rss",
        url="https://economictimes.indiatimes.com/rssfeedsdefault.cms",
    )
    art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="India factory output accelerates in Q4 amid export rebound",
        excerpt="Manufacturing activity and industrial demand recorded strong growth in the quarter.",
        canonical_url="https://economictimes.indiatimes.com/news/economy/q4-output",
        publisher_name="Economic Times",
        published_at=timezone.now(),
        category="business",
        language="en",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        content_hash=f"et-q4-{uuid.uuid4().hex[:8]}",
    )

    bengali_payload = {
        "opening_hook": "இந்திய தொழிற்துறை வளர்ச்சி அதிகரிப்பு",
        "narration_script": "இந்திய தொழிற்துறை உற்பத்தி நான்காவது காலாண்டில் வலுவான வளர்ச்சியைப் பதிவு செய்துள்ளது.",
        "scenes": [
            {
                "article_id": str(art.id),
                "headline": "தொழிற்துறை உற்பத்தி உயர்வு",
                "on_screen_text": "பொருளாதார \u09ac\u09be\u09a7 வளர்ச்சி",
                "narration_text": "இந்திய தொழிற்துறை உற்பத்தி நான்காவது காலாண்டில் அதிகரித்துள்ளது.",
                "visual_instruction": "Business growth graphic",
                "duration_seconds": 8.0,
                "source_credit": "Economic Times",
            }
        ],
        "closing_message": "மேலும் செய்திகளுக்கு இணைந்திருங்கள்.",
    }
    clean_payload = {
        "opening_hook": "இந்திய தொழிற்துறை வளர்ச்சி அதிகரிப்பு",
        "narration_script": "இந்திய தொழிற்துறை உற்பத்தி நான்காவது காலாண்டில் வலுவான வளர்ச்சியைப் பதிவு செய்துள்ளது.",
        "scenes": [
            {
                "article_id": str(art.id),
                "headline": "தொழிற்துறை உற்பத்தி உயர்வு",
                "on_screen_text": "நான்காவது காலாண்டில் வலுவான வளர்ச்சி",
                "narration_text": "இந்திய தொழிற்துறை உற்பத்தி நான்காவது காலாண்டில் அதிகரித்துள்ளது.",
                "visual_instruction": "Business growth graphic",
                "duration_seconds": 8.0,
                "source_credit": "எகனாமிக் டைம்ஸ்",
            }
        ],
        "closing_message": "மேலும் செய்திகளுக்கு இணைந்திருங்கள்.",
    }

    # 1. Gemini emits Bengali U+09AC U+09BE U+09A7 on attempt 1, clean Tamil on attempt 2 -> recovers cleanly
    with patch("apps.ai_agents.services._call_gemini_json", side_effect=[bengali_payload, clean_payload]) as mock_gem:
        script = generate_video_script(ws, [art], language="ta", target_seconds=30)
    assert mock_gem.call_count == 2
    assert "\u09ac" not in script.scenes[0].on_screen_text
    assert "வளர்ச்சி" in script.scenes[0].on_screen_text

    # 2. If all retries still emit Bengali, generate_video_script must raise (never strip characters silently)
    with patch("apps.ai_agents.services._call_gemini_json", return_value=bengali_payload):
        with pytest.raises(ValueError, match="Tamil"):
            generate_video_script(ws, [art], language="ta", target_seconds=30)

    # 3. Direct VideoScene creation / update via API blocks Bengali characters cleanly (HTTP 400)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))

    vp = VideoProject.objects.create(
        workspace=ws,
        title="பொருளாதார செய்தி",
        language="ta",
        voice_config=valluvar,
        opening_hook="இந்திய தொழிற்துறை வளர்ச்சி",
        narration_script=f"{TAMIL_STANDARD_INTRO} இந்திய தொழிற்துறை வளர்ச்சி அதிகரித்துள்ளது. {TAMIL_OUTRO}",
        status=VideoProject.Status.QUEUED,
    )
    vp.source_articles.add(art)

    bad_scene_resp = client.post(
        "/api/v1/videos/scenes/",
        {
            "project": str(vp.id),
            "source_article": str(art.id),
            "order_index": 1,
            "headline": "தொழிற்துறை உற்பத்தி உயர்வு",
            "on_screen_text": "பொருளாதார \u09ac\u09be\u09a7",
            "narration_text": "இந்திய தொழிற்துறை உற்பத்தி அதிகரித்துள்ளது.",
            "duration_seconds": 6.0,
        },
        format="json",
    )
    assert bad_scene_resp.status_code == 400, bad_scene_resp.content

    # 4. Pre-existing contaminated unpublished VideoScene in DB is regenerated safely on /render/ enqueue
    bad_db_scene = VideoScene.objects.create(
        project=vp,
        source_article=art,
        order_index=1,
        headline="தொழிற்துறை உற்பத்தி உயர்வு",
        on_screen_text="பொருளாதார \u09ac\u09be\u09a7",
        narration_text="இந்திய தொழிற்துறை உற்பத்தி அதிகரித்துள்ளது.",
        duration_seconds=6.0,
        source_credit="Economic Times",
    )
    with patch("apps.ai_agents.services._call_gemini_json", return_value=clean_payload):
        render_resp = client.post(
            f"/api/v1/videos/{vp.id}/render/",
            {"dry_run": True},
            format="json",
        )
    assert render_resp.status_code in (200, 201, 202), render_resp.content
    vp.refresh_from_db()
    assert vp.voice_config_id == valluvar.id
    repaired_scenes = list(vp.scenes.order_by("order_index"))
    assert len(repaired_scenes) == 1
    assert repaired_scenes[0].on_screen_text == "நான்காவது காலாண்டில் வலுவான வளர்ச்சி"
    assert not detect_foreign_scripts(vp.subtitles_srt or "", expected_lang="ta")

    # 5. Published Tamil project with contaminated scene must NOT silently auto-overwrite
    bad_db_scene_pub = VideoProject.objects.create(
        workspace=ws,
        title="வெளியிடப்பட்ட ரீல்",
        language="ta",
        voice_config=valluvar,
        opening_hook="இந்திய செய்தி",
        narration_script=f"{TAMIL_STANDARD_INTRO} இந்திய பொருளாதார செய்தி. {TAMIL_OUTRO}",
        status=VideoProject.Status.COMPLETED,
    )
    bad_db_scene_pub.source_articles.add(art)
    VideoScene.objects.create(
        project=bad_db_scene_pub,
        source_article=art,
        order_index=1,
        headline="தொழிற்துறை உயர்வு",
        on_screen_text="பொருளாதார \u09ac\u09be\u09a7",
        narration_text="இந்திய தொழிற்துறை உற்பத்தி அதிகரித்துள்ளது.",
        duration_seconds=6.0,
    )
    ig = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id="ig_et_test",
        username="ismanews_ta",
        encrypted_access_token="enc-tok",
    )
    draft = ContentDraft.objects.create(
        workspace=ws,
        title="வெளியிடப்பட்ட ரீல்",
        post_type=ContentDraft.PostType.REEL,
        language="ta",
        caption="தமிழ் செய்தி",
        status=ContentDraft.Status.PUBLISHED,
    )
    sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=ig,
        scheduled_for=timezone.now() - timedelta(hours=1),
        idempotency_key=f"pub-sched-{uuid.uuid4().hex[:8]}",
        status=ContentDraft.Status.PUBLISHED,
    )
    PublishedPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=ig,
        post_type=ContentDraft.PostType.REEL,
        ig_media_id=f"ig_med_{uuid.uuid4().hex[:8]}",
        published_at=timezone.now() - timedelta(minutes=30),
    )
    DailyReelSlot.objects.create(
        workspace=ws,
        slot_date_ist=date(2026, 12, 28),
        batch=DailyReelSlot.Batch.ROLLING,
        post_type=ContentDraft.PostType.REEL,
        cycle_index=7,
        slot_index=7,
        slot_time_ist="14:00",
        scheduled_for=timezone.now() - timedelta(minutes=30),
        idempotency_key=f"pub-slot-{uuid.uuid4().hex[:8]}",
        status=DailyReelSlot.Status.PUBLISHED,
        article=art,
        video_project=bad_db_scene_pub,
        draft=draft,
        scheduled_post=sched,
    )
    with patch("apps.ai_agents.services._call_gemini_json", return_value=clean_payload):
        pub_resp = client.post(
            f"/api/v1/videos/{bad_db_scene_pub.id}/render/",
            {"dry_run": True},
            format="json",
        )
    assert pub_resp.status_code == 409, pub_resp.content
    assert bad_db_scene.id is not None


def test_video_worker_repairs_contaminated_db_scene_or_reports_tamil_validation_failed():
    art_id = str(uuid.uuid4())
    proj_id = str(uuid.uuid4())
    scene_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())

    base_ctx = {
        "job": {
            "id": job_id,
            "payload": {
                "video_project_id": proj_id,
                "article_ids": [art_id],
                "language": "ta",
                "voice_id": "ta-IN-ValluvarNeural",
                "dry_run": True,
                "schedule": False,
            },
        },
        "workspace": {
            "id": str(uuid.uuid4()),
            "name": "IsmaNEWS",
            "default_automation_voice_id": "ta-IN-ValluvarNeural",
        },
        "brand_kit": {"brand_name": "ISMA TAMIL NEWS"},
        "voice_config": {
            "provider": "edge_tts",
            "language": "ta",
            "voice_id": "ta-IN-ValluvarNeural",
            "speed": 1.0,
            "pitch": "+0Hz",
        },
        "articles": [
            {
                "id": art_id,
                "title": "Rupee strengthens against US dollar in afternoon trade",
                "excerpt": "Domestic equity gains and foreign inflows lifted the Indian currency.",
                "publisher_name": "Economic Times",
                "category": "business",
                "language": "en",
                "text_only_approved": True,
            }
        ],
        "video_project": {
            "id": proj_id,
            "title": "ரூபாய் மதிப்பு உயர்வு",
            "language": "ta",
            "template_id": "tamil_news",
            "design_settings": {"text_only_approved": True},
            "opening_hook": "இந்திய ரூபாய் மதிப்பு உயர்வு",
            "narration_script": f"{TAMIL_STANDARD_INTRO} இந்திய ரூபாய் மதிப்பு உயர்ந்துள்ளது. {TAMIL_OUTRO}",
            "subtitles_srt": "",
            "is_published": False,
            "target_duration_seconds": 24,
        },
        "scenes": [
            {
                "id": scene_id,
                "order_index": 1,
                "source_article_id": art_id,
                "headline": "ரூபாய் மதிப்பு உயர்வு",
                "on_screen_text": "பொருளாதார \u09ac\u09be\u09a7 செய்தி",
                "narration_text": "இந்திய ரூபாய் மதிப்பு உயர்ந்துள்ளது.",
                "visual_instruction": "Business news card",
                "source_credit": "Economic Times",
                "duration_seconds": 8.0,
                "text_only_approved": True,
            }
        ],
    }

    repaired_gemini = {
        "full_script": "டாலருக்கு எதிரான இந்திய ரூபாய் மதிப்பு வர்த்தகத்தில் வலுவடைந்துள்ளது.",
        "scenes": [
            {
                "order_index": 1,
                "article_id": art_id,
                "headline": "ரூபாய் மதிப்பு உயர்வு",
                "on_screen_text": "டாலருக்கு எதிராக ரூபாய் வலுவடைந்தது",
                "narration_text": "டாலருக்கு எதிரான இந்திய ரூபாய் மதிப்பு வர்த்தகத்தில் வலுவடைந்துள்ளது.",
                "source_credit": "எகனாமிக் டைம்ஸ்",
                "category": "business",
            }
        ],
    }

    def _fake_genai_modules(payload_obj: dict):
        import types as _types

        class _FakeModels:
            def generate_content(self, **_kwargs):
                return SimpleNamespace(text=json.dumps(payload_obj, ensure_ascii=False))

        class _FakeGenAIClient:
            def __init__(self, **_kwargs):
                self.models = _FakeModels()

        fake_types = _types.ModuleType("google.genai.types")
        fake_types.GenerateContentConfig = lambda **kw: kw
        fake_genai = _types.ModuleType("google.genai")
        fake_genai.Client = _FakeGenAIClient
        fake_genai.types = fake_types
        fake_google = _types.ModuleType("google")
        fake_google.genai = fake_genai
        return {"google": fake_google, "google.genai": fake_genai, "google.genai.types": fake_types}

    class _DummyClient:
        def __init__(self, ctx_data: dict):
            self.ctx_data = ctx_data
            self.draft_payloads: list[dict] = []
            self.completions: list[dict] = []

        def wake_backend(self):
            return None

        def claim_job(self, _types):
            if self.completions:
                return None
            return self.ctx_data["job"]

        def fetch_job_context(self, _job_id):
            return json.loads(json.dumps(self.ctx_data))

        def heartbeat(self, _job_id, **_kwargs):
            return None

        def register_media_asset(self, _job_id, _payload):
            return {"id": str(uuid.uuid4())}

        def create_draft_and_schedule(self, _job_id, payload):
            self.draft_payloads.append(payload)
            return {"id": str(uuid.uuid4()), "status": "draft", "scheduled_post_id": None}

        def complete(self, job_id_arg, **kwargs):
            self.completions.append({"job_id": job_id_arg, **kwargs})

    class _DummyTTS:
        def __init__(self):
            self.calls: list[dict] = []

        def synthesize(self, *, text, language, output_path, voice_id=None, speed=1.0, pitch="+0Hz"):
            self.calls.append({"text": text, "language": language, "voice_id": voice_id})
            Path(output_path).write_bytes(b"ID3dummy")
            return TTSResult(
                audio_path=Path(output_path),
                duration_seconds=12.0,
                provider_name="edge_tts_mock",
                voice_id=voice_id or "ta-IN-ValluvarNeural",
                word_timings=[],
            )

    def _fake_render_png(path_arg, **_kwargs):
        Path(path_arg).write_bytes(b"\x89PNG\r\n\x1a\n")

    def _fake_render_layers(*args, **_kwargs):
        outs = []
        for a in args:
            if isinstance(a, Path):
                a.write_bytes(b"\x89PNG\r\n\x1a\n")
                outs.append(a)
        return tuple(outs) if len(outs) > 1 else (outs[0] if outs else None)

    def _fake_clip(*args, **kwargs):
        for a in list(args) + list(kwargs.values()):
            if isinstance(a, Path) and a.suffix == ".mp4":
                a.write_bytes(b"mp4")

    # Case A: Repair succeeds using Gemini without character stripping, preserves Valluvar voice
    dummy_client = _DummyClient(base_ctx)
    dummy_tts = _DummyTTS()

    def _fake_render_stage(path_arg, **_kwargs):
        Path(path_arg).write_bytes(b"\x89PNG\r\n\x1a\n")
        return Path(path_arg), False, (1080, 1920)

    worker_env = {
        "GEMINI_API_KEY": "fake-key",
        "CLOUDINARY_CLOUD_NAME": "test-cloud",
        "CLOUDINARY_API_KEY": "test-key",
        "CLOUDINARY_API_SECRET": "test-secret",
    }

    with (
        patch.dict("os.environ", worker_env, clear=False),
        patch.dict(sys.modules, _fake_genai_modules(repaired_gemini)),
        patch("workers.video_worker.get_tts_provider", return_value=dummy_tts),
        patch("workers.video_worker.resolve_broadcast_audio_assets", return_value={}),
        patch("workers.video_worker.render_scene_background", side_effect=_fake_render_png),
        patch("workers.video_worker.render_scene_badge_layer", side_effect=_fake_render_png),
        patch("workers.video_worker.render_media_stage_layer", side_effect=_fake_render_stage),
        patch("workers.video_worker.render_scene_overlay_layer", side_effect=_fake_render_png),
        patch("workers.video_worker.render_closing_card_layers", side_effect=_fake_render_layers),
        patch("workers.video_worker.render_headline_scene_layers", side_effect=_fake_render_layers),
        patch("workers.video_worker.render_opening_scene_layers", side_effect=_fake_render_layers),
        patch("workers.video_worker._render_opening_scene_clip", side_effect=_fake_clip),
        patch("workers.video_worker._render_headline_scene_clip", side_effect=_fake_clip),
        patch("workers.video_worker._render_animated_scene_clip", side_effect=_fake_clip),
        patch("workers.video_worker._join_scene_clips", side_effect=lambda _clips, durs, out, _t: (Path(out).write_bytes(b"mp4"), sum(durs))[1]),
        patch("workers.video_worker._mux_final_broadcast_mp4", side_effect=lambda **kw: Path(kw["final_mp4"]).write_bytes(b"mp4")),
        patch(
            "workers.video_worker.validate_video_with_ffprobe",
            return_value={"width": 1080, "height": 1920, "duration": 12.0, "file_size_bytes": 1024},
        ),
        patch(
            "workers.video_worker.upload_to_cloudinary",
            return_value={"secure_url": "https://cdn.example.com/reel_ta.mp4", "public_id": "reel_ta"},
        ),
        patch("workers.video_worker._verify_public_video_url"),
    ):
        _process_video_job(dummy_client, base_ctx["job"])

    assert dummy_tts.calls and dummy_tts.calls[0]["voice_id"] == "ta-IN-ValluvarNeural"
    assert len(dummy_client.draft_payloads) == 1
    draft_sent = dummy_client.draft_payloads[0]
    assert "repaired_content" in draft_sent
    assert draft_sent["repaired_content"]["scenes"][0]["on_screen_text"] == "டாலருக்கு எதிராக ரூபாய் வலுவடைந்தது"
    assert not detect_foreign_scripts(draft_sent["caption"], expected_lang="ta")
    assert not detect_foreign_scripts(draft_sent["subtitles_srt"], expected_lang="ta")

    # Case B: Gemini still emits Bengali across bounded retries -> aborts BEFORE TTS/upload and reports tamil_validation_failed
    failing_gemini = json.loads(json.dumps(repaired_gemini))
    failing_gemini["scenes"][0]["on_screen_text"] = "பொருளாதார \u09ac\u09be\u09a7"
    fail_client = _DummyClient(base_ctx)
    fail_tts = _DummyTTS()

    with (
        patch.dict("os.environ", worker_env, clear=False),
        patch.dict(sys.modules, _fake_genai_modules(failing_gemini)),
        patch("workers.video_worker.check_media_tools", return_value={"ffmpeg": True, "ffprobe": True}),
        patch("workers.video_worker.WorkerClient", return_value=fail_client),
        patch("workers.video_worker.get_tts_provider", return_value=fail_tts),
        patch("workers.video_worker.upload_to_cloudinary") as mock_upload,
    ):
        video_worker_main()

    assert fail_tts.calls == []
    assert mock_upload.call_count == 0
    assert len(fail_client.completions) == 1
    comp = fail_client.completions[0]
    assert comp["succeeded"] is False
    assert comp["result"]["error_class"] == "tamil_validation_failed"
    assert comp["result"]["no_retry"] is True
    assert art_id in comp["result"]["failed_article_ids"]


@pytest.mark.django_db
@override_settings(
    GEMINI_API_KEY="fake-gemini-key",
    WORKER_SERVICE_TOKEN="test-tamil-worker-token",
    MAX_VIDEOS_DAILY=12,
    MAX_IMAGES_DAILY=24,
    DRY_RUN=True,
)
def test_prepare_cycle_and_worker_completion_skip_unrecoverable_story_and_pick_alternate():
    User = get_user_model()
    owner = User.objects.create_user(email="cycle_rec@ismanews.test", password="StrongPassword!123")
    ws = Workspace.objects.create(
        name="IsmaNEWS Tamil Desk",
        owner=owner,
        timezone="Asia/Kolkata",
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        auto_reel_pipeline_enabled=True,
        auto_24_7_enabled=True,
        auto_approve_verified_content=True,
        auto_discover_licensed_images=False,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
        cycle_interval_minutes=120,
        cycle_start_time_ist="00:00",
        image_post_offset_1_minutes=5,
        image_post_offset_2_minutes=10,
        daily_reel_target=12,
        daily_image_target=24,
        preferred_languages=["ta"],
        default_automation_voice_id="ta-IN-ValluvarNeural",
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    BrandKit.objects.create(workspace=ws, brand_name="IsmaNEWS")
    ensure_workspace_default_voices(ws)

    src = NewsSource.objects.create(
        workspace=ws,
        name="Economic Times",
        source_type="rss",
        url="https://economictimes.indiatimes.com/rssfeedsdefault.cms",
    )
    slot_date = date(2026, 12, 28)
    # 03:55 UTC = 09:25 AM IST (cycle_index=6 prepares 10:00 AM IST slots)
    prep_now = datetime(2026, 12, 28, 3, 55, tzinfo=dt_timezone.utc)

    art_bad = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Economic Times headline needing Tamil translation",
        excerpt="Market indicators shifted ahead of policy review.",
        canonical_url="https://economictimes.indiatimes.com/story-bad",
        publisher_name="Economic Times",
        published_at=prep_now - timedelta(minutes=10),
        category="business",
        language="en",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        rank_score=99.0,
        content_hash=f"bad-et-{uuid.uuid4().hex[:8]}",
    )
    art_good = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="சென்னை துறைமுக விரிவாக்கத் திட்டம் அறிவிப்பு",
        excerpt="புதிய சரக்கு முனையம் விரைவில் செயல்பாட்டுக்கு வரும்.",
        canonical_url="https://economictimes.indiatimes.com/story-good",
        publisher_name="Economic Times",
        published_at=prep_now - timedelta(minutes=12),
        category="tamil_nadu",
        language="ta",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        rank_score=95.0,
        content_hash=f"good-ta-{uuid.uuid4().hex[:8]}",
    )
    art_img1 = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="மதுரை மெட்ரோ திட்ட அறிக்கை சமர்ப்பிப்பு",
        excerpt="முதல் கட்டப் பணிகளுக்கான நிதி ஒதுக்கீடு செய்யப்பட்டது.",
        canonical_url="https://economictimes.indiatimes.com/story-img1",
        publisher_name="Economic Times",
        published_at=prep_now - timedelta(minutes=14),
        category="tamil_nadu",
        language="ta",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        rank_score=90.0,
        content_hash=f"good-img1-{uuid.uuid4().hex[:8]}",
    )
    art_img2 = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="கோவை தொழில் பூங்கா முதலீடுகள் அதிகரிப்பு",
        excerpt="புதிய தொழில்நுட்ப நிறுவனங்கள் முதலீடு செய்ய உள்ளன.",
        canonical_url="https://economictimes.indiatimes.com/story-img2",
        publisher_name="Economic Times",
        published_at=prep_now - timedelta(minutes=16),
        category="business",
        language="ta",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        rank_score=85.0,
        content_hash=f"good-img2-{uuid.uuid4().hex[:8]}",
    )

    def _selective_summary(article):
        if article.id == art_bad.id:
            return None
        summary, _ = NewsSummary.objects.get_or_create(
            article=article,
            language="ta",
            defaults={
                "headline": article.title,
                "summary": article.excerpt,
                "key_facts": ["முக்கிய தகவல் ஒன்று"],
                "caption": f"{article.title} #IsmaNEWS",
                "hashtags": ["#IsmaNEWS"],
            },
        )
        return summary

    def _selective_script(_ws, articles, **_kwargs):
        art = articles[0]
        if art.id == art_bad.id:
            raise ValueError("Tamil translation failed: Gemini emitted Bengali characters U+09AC.")
        return VideoScriptSchema(
            opening_hook="சென்னை துறைமுக விரிவாக்கம்",
            narration_script="சென்னை துறைமுக புதிய சரக்கு முனையம் விரைவில் செயல்பாட்டுக்கு வர உள்ளது.",
            closing_message=TAMIL_OUTRO,
            scenes=[
                VideoScriptSceneSchema(
                    article_id=str(art.id),
                    headline=art.title,
                    on_screen_text="புதிய சரக்கு முனையம்",
                    narration_text="சென்னை துறைமுக புதிய சரக்கு முனையம் விரைவில் திறக்கப்படும்.",
                    visual_instruction="Tamil Nadu news plate",
                    duration_seconds=8.0,
                    source_credit="எகனாமிக் டைம்ஸ்",
                )
            ],
        )

    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch("apps.publishing.daily_reels._ensure_tamil_summary", side_effect=_selective_summary),
        patch("apps.ai_agents.services.generate_video_script", side_effect=_selective_script),
    ):
        res = prepare_cycle_content(ws, cycle_index=6, slot_date_ist=slot_date, dry_run=True, now=prep_now)

    assert res["reels_prepared"] == 1, res
    reel_info = [s for s in res["slots"] if s["post_type"] == "reel"][0]
    assert reel_info["article_id"] == str(art_good.id)
    assert not VideoScene.objects.filter(project__workspace=ws, source_article=art_bad).exists()
    prepared_proj = VideoProject.objects.get(id=reel_info["video_project_id"])
    assert prepared_proj.voice_config.voice_id == "ta-IN-ValluvarNeural"

    # WorkerCompleteJobView fails on worker-side Tamil validation -> recovers open slot with alternate article
    art_alt = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="தமிழ்நாடு மின்சார வாரியம் புதிய திட்டம்",
        excerpt="புதிய துணை மின்நிலையம் அமைக்க அனுமதி வழங்கப்பட்டுள்ளது.",
        canonical_url="https://economictimes.indiatimes.com/story-alt",
        publisher_name="Economic Times",
        published_at=timezone.now() - timedelta(minutes=8),
        category="tamil_nadu",
        language="ta",
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        text_only_approved=True,
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        rank_score=80.0,
        content_hash=f"good-alt-{uuid.uuid4().hex[:8]}",
    )
    NewsSummary.objects.create(
        article=art_alt,
        language="ta",
        headline=art_alt.title,
        summary=art_alt.excerpt,
        key_facts=["துணை மின்நிலையம்"],
        caption=f"{art_alt.title} #IsmaNEWS",
        hashtags=["#IsmaNEWS"],
    )

    slot = DailyReelSlot.objects.get(id=reel_info["slot_id"])
    # Make scheduled_for future relative to timezone.now() so open-window check succeeds in WorkerCompleteJobView
    slot.scheduled_for = timezone.now() + timedelta(minutes=30)
    slot.slot_date_ist = (timezone.now() + timedelta(hours=5, minutes=30)).date()
    slot.save(update_fields=["scheduled_for", "slot_date_ist", "updated_at"])

    orig_job = AutomationJob.objects.get(idempotency_key=f"reel_render:{slot.id}")
    orig_job.status = AutomationJob.Status.LEASED
    orig_job.save(update_fields=["status", "updated_at"])

    worker_client = APIClient()
    worker_client.credentials(HTTP_AUTHORIZATION="Bearer test-tamil-worker-token")
    with (
        patch("apps.publishing.daily_reels._discover_wikimedia_if_needed"),
        patch("apps.publishing.daily_reels._ensure_tamil_summary", side_effect=_selective_summary),
        patch("apps.ai_agents.services.generate_video_script", side_effect=_selective_script),
    ):
        complete_resp = worker_client.post(
            f"/api/v1/automation/internal/jobs/{orig_job.id}/complete/",
            {
                "succeeded": False,
                "error": "TAMIL_CONTENT_VALIDATION_FAILED: Bengali script U+09AC detected.",
                "result": {
                    "error_class": "tamil_validation_failed",
                    "no_retry": True,
                    "failed_article_ids": [str(art_good.id)],
                },
            },
            format="json",
        )
    assert complete_resp.status_code == 200, complete_resp.content
    assert complete_resp.json()["slot_recovered"] is True
    slot.refresh_from_db()
    assert slot.article_id == art_alt.id
    assert slot.video_project_id != prepared_proj.id
    # Old failed VideoProject record is preserved (never deleted from DB)
    assert VideoProject.objects.filter(id=prepared_proj.id).exists()
    retry_job = AutomationJob.objects.get(idempotency_key=f"reel_render:{slot.id}:retry:1")
    assert retry_job.payload["voice_id"] == "ta-IN-ValluvarNeural"

    # Expired slot must NEVER auto-recover / republish (use a date strictly before both today IST and slot_date)
    expired_date = min(
        (timezone.now() + timedelta(hours=5, minutes=30)).date() - timedelta(days=1),
        slot_date - timedelta(days=1),
    )
    expired_slot = DailyReelSlot.objects.create(
        workspace=ws,
        slot_date_ist=expired_date,
        batch=DailyReelSlot.Batch.ROLLING,
        post_type=ContentDraft.PostType.REEL,
        cycle_index=2,
        slot_index=2,
        slot_time_ist="02:00",
        scheduled_for=timezone.now() - timedelta(hours=2),
        idempotency_key=f"expired-slot-{uuid.uuid4().hex[:8]}",
        status=DailyReelSlot.Status.RENDERING,
        article=art_bad,
        video_project=prepared_proj,
    )
    expired_rec = recover_slot_with_alternate_article(
        expired_slot.id,
        failed_article_ids=[str(art_bad.id)],
        reason="TAMIL_CONTENT_VALIDATION_FAILED",
    )
    assert expired_rec["recovered"] is False
    assert expired_rec["window_open"] is False
    assert ensure_daily_reel_slots is not None
    assert ScheduledPost is not None
    assert MediaAsset is not None

