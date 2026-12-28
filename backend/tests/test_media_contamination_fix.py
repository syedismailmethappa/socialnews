"""
Regression tests for the media reuse contamination, NASA false-positive,
provenance isolation, and overlapping Tamil text layout fixes.

These tests run both under Django/pytest and standalone via Python stdlib stubs.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from apps.news.media_providers import (
    _compute_subject_overlap,
    _search_workspace_media_library,
    clear_provider_cache,
    is_eligible_workspace_source_photo,
    is_generated_or_rendered_asset_url,
    is_space_news_article,
    score_media_candidate,
    search_nasa_media,
)
from apps.news.rights import get_article_effective_rights_status
from workers.safe_media import is_rendered_output_url


def _make_asset(**overrides):
    defaults = {
        "id": "asset-1",
        "workspace_id": "ws-1",
        "title": "Chennai Metro Train Station Exterior",
        "asset_type": "image",
        "asset_role": "source_photo",
        "is_generated_output": False,
        "is_ai_generated": False,
        "is_rights_verified": True,
        "source_provider": "owned_desk",
        "source_url": "https://cdn.example.com/raw/chennai-metro-2026.jpg",
        "source_page_url": "https://desk.example.com/photos/chennai-metro-2026",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "url": "https://res.cloudinary.com/demo/image/upload/v1/raw_photos/chennai_metro.jpg",
        "storage_public_id": "raw_photos/chennai_metro",
        "license_name": "Owned Original Photo",
        "attribution_text": "Photo by Karthik / IsmaNEWS Desk",
        "width": 1600,
        "height": 1067,
        "drafts": [],
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _make_article(**overrides):
    now = datetime.now(timezone.utc)
    defaults = {
        "id": "art-1",
        "workspace_id": "ws-1",
        "title": "Chennai Metro phase expansion opens new station",
        "excerpt": "Commuters welcome new Chennai Metro station opening.",
        "category": "transport",
        "image_url": "https://res.cloudinary.com/demo/image/upload/v1/raw_photos/chennai_metro.jpg",
        "image_source": "workspace_library",
        "image_source_page_url": "https://desk.example.com/photos/chennai-metro-2026",
        "image_license_type": "owned",
        "image_license_url": "https://creativecommons.org/licenses/by/4.0/",
        "image_credit": "Photo by Karthik / IsmaNEWS Desk",
        "image_permission_evidence": "Workspace MediaAsset asset-1 (Owned Original Photo)",
        "image_rights_status": "approved",
        "image_rights_approved_by_id": None,
        "image_rights_approved_at": now,
        "image_auto_approved": True,
        "image_visual_type": "actual",
        "image_media_type": "image",
        "image_download_tracking_url": "",
        "image_attribution_url": "https://desk.example.com/photos/chennai-metro-2026",
        "text_only_approved": False,
        "image_verification_evidence": {
            "provider": "workspace_library",
            "workspace_id": "ws-1",
            "media_asset_id": "asset-1",
            "asset_role": "source_photo",
            "is_generated_output": False,
            "original_source_url": "https://desk.example.com/photos/chennai-metro-2026",
            "license_verified": True,
            "relevance_verified": True,
            "attribution_verified": True,
        },
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_rendered_urls_and_metadata_are_strictly_blocked():
    blocked_urls = [
        "https://res.cloudinary.com/demo/image/upload/v1/newspilot_ai/images/abc_img_01.png",
        "https://res.cloudinary.com/demo/image/upload/v1/newspilot_ai/carousels/abc_slide_01.png",
        "https://res.cloudinary.com/demo/video/upload/v1/newspilot_ai/reels/reel_123.mp4",
        "https://res.cloudinary.com/demo/image/upload/v1/newspilot_ai/thumbnails/thumb_123.png",
        "https://res.cloudinary.com/demo/image/upload/v1/ismanews/ai_illustrations/gen_99.png",
        "https://cdn.example.com/graphics/daily.png",
        "https://cdn.example.com/uploads/news_card_01.png",
        "https://cdn.example.com/uploads/carousel_slide_02.png",
        "https://cdn.example.com/uploads/template_modern.png",
    ]
    for url in blocked_urls:
        assert is_generated_or_rendered_asset_url(url) is True, f"Should block {url}"

    for worker_url in blocked_urls:
        if "ai_illustrations" in worker_url:
            continue
        assert is_rendered_output_url(worker_url) is True, f"Worker should block {worker_url}"

    assert is_generated_or_rendered_asset_url(
        "https://res.cloudinary.com/demo/image/upload/v1/raw_photos/photo1.jpg",
        title="Rendered News Card: Breaking story",
    ) is True
    assert is_generated_or_rendered_asset_url(
        "https://res.cloudinary.com/demo/image/upload/v1/raw_photos/photo1.jpg",
        license_name="Broadcast Reel (Modern) / TTS: Gemini",
    ) is True
    assert is_generated_or_rendered_asset_url(
        "https://res.cloudinary.com/demo/image/upload/v1/raw_photos/chennai_metro.jpg",
        title="Chennai Metro Station",
        license_name="Owned Original Photo",
        attribution_text="Photo by Karthik",
    ) is False


def test_workspace_source_photo_eligibility_rejects_generated_unverified_and_draft_linked():
    assert is_eligible_workspace_source_photo(_make_asset())[0] is True

    # Unknown legacy role
    assert is_eligible_workspace_source_photo(_make_asset(asset_role="unknown"))[0] is False
    # Rendered role / flag
    assert is_eligible_workspace_source_photo(_make_asset(asset_role="rendered_image"))[0] is False
    assert is_eligible_workspace_source_photo(_make_asset(is_generated_output=True))[0] is False
    assert is_eligible_workspace_source_photo(_make_asset(is_ai_generated=True))[0] is False
    # Unverified rights
    assert is_eligible_workspace_source_photo(_make_asset(is_rights_verified=False))[0] is False
    # Missing original provenance URL
    assert is_eligible_workspace_source_photo(_make_asset(source_url="", source_page_url=""))[0] is False
    # Missing credit
    assert is_eligible_workspace_source_photo(_make_asset(attribution_text=""))[0] is False
    # Linked to a rendered ContentDraft
    assert is_eligible_workspace_source_photo(_make_asset(drafts=["draft-1"]))[0] is False
    # URL points to rendered Cloudinary output folder
    assert is_eligible_workspace_source_photo(
        _make_asset(url="https://res.cloudinary.com/demo/image/upload/v1/newspilot_ai/images/card_1.png")
    )[0] is False


def test_score_media_candidate_returns_zero_on_zero_overlap_and_rendered_urls():
    metadata = {
        "main_subject": "Chennai Metro",
        "people": [],
        "location": "Chennai",
        "english_keywords": ["Chennai Metro station"],
    }
    unrelated = {
        "title": "Delicious chocolate cake recipe",
        "description": "Baked dessert in kitchen",
        "image_credit": "Photo by Baker",
        "image_url": "https://cdn.example.com/raw/cake.jpg",
        "image_visual_type": "actual",
        "image_license_type": "owned",
        "width": 1600,
        "height": 1000,
    }
    assert _compute_subject_overlap(unrelated, metadata=metadata, article_title="Chennai Metro update") == 0.0
    assert score_media_candidate(unrelated, metadata=metadata, article_title="Chennai Metro update") == 0.0

    rendered = dict(unrelated, title="Chennai Metro station", image_url="https://res.cloudinary.com/demo/newspilot_ai/images/news_card_01.png")
    assert score_media_candidate(rendered, metadata=metadata, article_title="Chennai Metro update") == 0.0


def test_nasa_space_news_gating_rejects_unrelated_categories():
    # Non-space stories containing formerly ambiguous words must NOT trigger NASA
    assert is_space_news_article(title="PM launches new rural housing scheme", category="politics") is False
    assert is_space_news_article(title="Mercury rises sharply across Chennai today", category="weather") is False
    assert is_space_news_article(title="Startup enters global market orbit after funding", category="business") is False
    assert is_space_news_article(title="Partial solar eclipse rumors debunked in cricket match", category="sports") is False

    # Genuine space stories DO trigger NASA
    assert is_space_news_article(title="ISRO launches Aditya-L1 solar mission", category="science") is True
    assert is_space_news_article(title="NASA James Webb captures distant nebula", category="national") is True
    assert is_space_news_article(title="Astronauts complete spacewalk outside station", category="space") is True


def test_nasa_search_rejects_low_overlap_candidates():
    clear_provider_cache()
    metadata = {"main_subject": "Chandrayaan rover", "english_keywords": ["Chandrayaan lunar rover"]}
    fake_payload = {
        "collection": {
            "items": [
                {
                    "data": [
                        {
                            "media_type": "image",
                            "nasa_id": "ARC-1999",
                            "title": "Conference room whiteboard meeting",
                            "description": "Engineers discussing schedule",
                            "center": "ARC",
                        }
                    ],
                    "links": [{"render": "image", "href": "https://images-assets.nasa.gov/image/ARC-1999/ARC-1999~orig.jpg"}],
                }
            ]
        }
    }
    resp = SimpleNamespace(status_code=200, headers={}, json=lambda: fake_payload)
    with patch("apps.core.security.safe_http_get", return_value=resp):
        assert search_nasa_media("Chandrayaan rover", metadata=metadata, article_title="Chandrayaan rover update") is None


def test_rights_gate_blocks_rendered_urls_and_unverified_workspace_library():
    # Valid raw source_photo with full provenance -> authorized
    assert get_article_effective_rights_status(_make_article()) == "authorized"

    # Rendered output URL -> downgraded to rights_pending
    assert (
        get_article_effective_rights_status(
            _make_article(image_url="https://res.cloudinary.com/demo/image/upload/v1/newspilot_ai/images/card_1.png")
        )
        == "rights_pending"
    )

    # Inherited/missing provenance in workspace_library -> downgraded to rights_pending
    bad_ev = dict(_make_article().image_verification_evidence)
    bad_ev["asset_role"] = "rendered_image"
    assert get_article_effective_rights_status(_make_article(image_verification_evidence=bad_ev)) == "rights_pending"

    bad_ev2 = dict(_make_article().image_verification_evidence)
    bad_ev2["is_generated_output"] = True
    assert get_article_effective_rights_status(_make_article(image_verification_evidence=bad_ev2)) == "rights_pending"

    bad_ev3 = dict(_make_article().image_verification_evidence)
    bad_ev3["original_source_url"] = ""
    assert get_article_effective_rights_status(_make_article(image_verification_evidence=bad_ev3)) == "rights_pending"

    # Cross-workspace provenance mismatch -> downgraded
    bad_ev4 = dict(_make_article().image_verification_evidence)
    bad_ev4["workspace_id"] = "other-ws"
    assert get_article_effective_rights_status(_make_article(image_verification_evidence=bad_ev4)) == "rights_pending"

    # Legitimate AI illustration in ismanews/ai_illustrations remains authorized
    ai_art = _make_article(
        image_source="ai_illustration",
        image_license_type="ai_generated_original",
        image_visual_type="ai_illustration",
        image_url="https://res.cloudinary.com/demo/image/upload/v1/ismanews/ai_illustrations/concept_1.png",
        image_verification_evidence={
            "provider": "ai_illustration",
            "license_verified": True,
            "relevance_verified": True,
            "attribution_verified": True,
            "illustrative_labeled": True,
        },
    )
    assert get_article_effective_rights_status(ai_art) == "authorized"


def test_workspace_library_search_never_returns_rendered_graphics_or_unrelated_photos():
    rendered_asset = _make_asset(
        id="asset-rendered",
        title="Chennai Metro News Card",
        asset_role="source_photo",  # even if mislabeled in DB
        url="https://res.cloudinary.com/demo/image/upload/v1/newspilot_ai/images/news_card_01.png",
    )
    unrelated_asset = _make_asset(
        id="asset-unrelated",
        title="Vegetable market prices",
        url="https://res.cloudinary.com/demo/image/upload/v1/raw_photos/market.jpg",
    )
    clean_asset = _make_asset(id="asset-clean")

    class _FakeQS:
        def __init__(self, items):
            self._items = items

        def filter(self, *args, **kwargs):
            return self

        def exclude(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def __getitem__(self, item):
            return self._items[item]

    fake_media_model = SimpleNamespace(
        AssetType=SimpleNamespace(IMAGE="image"),
        AssetRole=SimpleNamespace(SOURCE_PHOTO="source_photo"),
        objects=SimpleNamespace(filter=lambda **kw: _FakeQS([rendered_asset, unrelated_asset])),
    )
    art = _make_article()
    meta = {"main_subject": "Chennai Metro", "english_keywords": ["Chennai Metro station"]}
    with patch.dict("sys.modules", {"apps.media.models": SimpleNamespace(MediaAsset=fake_media_model)}):
        assert _search_workspace_media_library(art, meta) is None

    fake_media_model_clean = SimpleNamespace(
        AssetType=SimpleNamespace(IMAGE="image"),
        AssetRole=SimpleNamespace(SOURCE_PHOTO="source_photo"),
        objects=SimpleNamespace(filter=lambda **kw: _FakeQS([rendered_asset, unrelated_asset, clean_asset])),
    )
    with patch.dict("sys.modules", {"apps.media.models": SimpleNamespace(MediaAsset=fake_media_model_clean)}):
        res = _search_workspace_media_library(art, meta)
        assert res is not None
        assert res["media_asset_id"] == "asset-clean"
        assert res["evidence"]["asset_role"] == "source_photo"
        assert res["evidence"]["is_generated_output"] is False
        assert res["evidence"]["original_source_url"] == clean_asset.source_url


def test_renderer_helpers_prevent_rendered_path_reuse_and_wrap_long_words():
    from workers import renderer_utils

    assert renderer_utils._is_rendered_image_path(Path("/tmp/news_card_01.png")) is True
    assert renderer_utils._is_rendered_image_path(Path("/tmp/carousel_slide_02.png")) is True
    assert renderer_utils._is_rendered_image_path(Path("/tmp/newspilot_ai/images/x.png")) is True
    assert renderer_utils._is_rendered_image_path(Path("/tmp/raw_chennai_metro.jpg")) is False

    # Confirm width-based wrapping splits oversized tokens safely without exceeding max_width
    fake_draw = SimpleNamespace(textbbox=lambda xy, text, font=None: (0, 0, len(text) * 10, 20))
    with patch.object(renderer_utils, "_measure_text_width", side_effect=lambda d, t, l, s, b: len(t) * 10.0):
        wrapped = renderer_utils._wrap_lines(fake_draw, "மிகநீண்டதமிழ்வார்த்தைசென்னைமெட்ரோ", "ta", 28, True, 100)
        assert len(wrapped) >= 3
        assert all(len(line) * 10 <= 100 for line in wrapped)
        trunc = renderer_utils._truncate_to_width(fake_draw, "செய்தி மூலமும் புகைப்பட உரிமமும் மிக நீளமானது", "ta", 22, False, 120)
        assert len(trunc) * 10 <= 120
        assert trunc.endswith("…")
