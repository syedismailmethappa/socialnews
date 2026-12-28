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

import sys
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

from apps.news.models import NewsArticle, NewsSource, NewsSummary
from apps.publishing.daily_reels import _pick_tamil_voice, is_article_eligible_for_auto_reel
from apps.videos.models import VoiceConfiguration
from apps.videos.tamil_narration import (
    DEFAULT_TAMIL_FEMALE_VOICE,
    DEFAULT_TAMIL_MALE_VOICE,
    TAMIL_BREAKING_INTRO,
    TAMIL_OUTRO,
    TAMIL_STANDARD_INTRO,
    is_confirmed_breaking_news,
    is_valid_tamil_voice_id,
    normalize_tamil_narration,
    number_to_tamil_words,
    pick_preferred_tamil_voice_entry,
    prepare_tamil_reel_narration,
    validate_tamil_narration,
)
from apps.videos.urls import _build_deterministic_scenes
from apps.workspaces.models import Workspace, WorkspaceMember

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from workers.tts_provider import (  # noqa: E402
    TTSProviderError,
    build_ass_subtitles,
    build_srt_subtitles,
    resolve_edge_voice_for_language,
    resolve_google_voice_for_language,
)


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
