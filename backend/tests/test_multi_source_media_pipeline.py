"""
Isolated regression tests for the multi-source licensed media discovery & visual
rendering pipeline. Mocks all external APIs (Wikimedia, NASA, Pexels, Unsplash, Gemini).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
WORKERS_DIR = BACKEND_DIR.parent / "workers"
for p in (str(BACKEND_DIR), str(WORKERS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")

from apps.news import media_providers as mp  # noqa: E402


def _make_workspace(**overrides):
    defaults = {
        "id": "ws-test-1",
        "auto_discover_licensed_images": True,
        "auto_approve_verified_cc_images": True,
        "enable_wikimedia_commons": True,
        "enable_pexels": False,
        "enable_unsplash": False,
        "enable_nasa_media": False,
        "enable_stock_video_fallback": False,
        "enable_illustrative_photo_fallback": False,
        "enable_ai_illustration_fallback": False,
        "enable_text_only_fallback": False,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_default_workspace_preserves_legacy_wikimedia_path():
    ws = _make_workspace()
    assert mp.has_extra_media_providers_enabled(ws) is False
    assert mp.has_extra_media_providers_enabled(_make_workspace(enable_pexels=True)) is True
    assert mp.has_extra_media_providers_enabled(_make_workspace(enable_nasa_media=True)) is True
    assert mp.has_extra_media_providers_enabled(_make_workspace(enable_wikimedia_commons=False)) is True


def test_provider_status_never_exposes_api_keys():
    ws = _make_workspace(enable_pexels=True, enable_unsplash=True, enable_nasa_media=True)
    secret_pexels = "px_super_secret_key_value_12345"
    secret_unsplash = "un_super_secret_key_value_67890"
    secret_gemini = "AIzaSyFakeSecretGeminiKey999999"

    def _fake_setting(name, default=""):
        return {
            "PEXELS_API_KEY": secret_pexels,
            "UNSPLASH_ACCESS_KEY": secret_unsplash,
            "GEMINI_API_KEY": secret_gemini,
            "CLOUDINARY_URL": "cloudinary://key:secret@demo",
        }.get(name, default)

    with patch.object(mp, "_get_setting", side_effect=_fake_setting):
        status = mp.get_workspace_media_provider_status(ws)

    blob = str(status)
    assert secret_pexels not in blob
    assert secret_unsplash not in blob
    assert secret_gemini not in blob
    assert "cloudinary://" not in blob

    by_id = {p["id"]: p for p in status["providers"]}
    assert by_id["wikimedia_commons"]["available"] is True
    assert by_id["nasa_media"]["available"] is True
    assert by_id["pexels"]["configured"] is True
    assert by_id["pexels"]["available"] is True
    assert by_id["unsplash"]["available"] is True
    assert by_id["ai_illustration"]["enabled"] is False
    assert by_id["ai_illustration"]["available"] is False


def test_blocked_publishers_and_nasa_safety_filters():
    assert mp.is_blocked_publisher_or_credit("Photo: Reuters") is True
    assert mp.is_blocked_publisher_or_credit("Getty Images") is True
    assert mp.is_blocked_publisher_or_credit("BBC News") is True
    assert mp.is_blocked_publisher_or_credit("AP Photo / John Doe") is True
    assert mp.is_blocked_publisher_or_credit("Google Images") is True
    assert mp.is_blocked_publisher_or_credit("Arun Kumar (CC BY 4.0)") is False

    assert mp.is_space_news_article(title="ISRO launches Aditya-L1 solar mission", category="science") is True
    assert mp.is_space_news_article(title="Chennai metro phase 2 opening", category="local") is False

    ok_logo, _ = mp.is_nasa_asset_safe("NASA Meatball Logo", "Official vector logo")
    assert ok_logo is False
    ok_cp, _ = mp.is_nasa_asset_safe("Mars Rover", "Image courtesy ESA / SpaceX © 2026")
    assert ok_cp is False
    ok_clean, _ = mp.is_nasa_asset_safe("James Webb Nebula View", "Captured by NASA GSFC telescope")
    assert ok_clean is True


def test_candidate_ranking_prefers_actual_relevant_photo():
    meta = {
        "main_subject": "Chennai Metro",
        "people": [],
        "location": "Chennai",
        "english_keywords": ["Chennai Metro train", "Chennai station"],
    }
    actual_match = {
        "title": "Chennai Metro train arriving at station",
        "description": "Elevated Chennai Metro rail corridor",
        "image_credit": "Senthil Nathan",
        "image_visual_type": "actual",
        "image_license_type": "cc_by",
        "width": 1600,
        "height": 1000,
    }
    generic_stock = {
        "title": "Abstract city lights at night",
        "description": "Night bokeh background",
        "image_credit": "Photo by Jane on Pexels",
        "image_visual_type": "illustrative",
        "image_license_type": "pexels_license",
        "width": 1080,
        "height": 1920,
    }
    blocked_agency = {
        "title": "Chennai Metro train arriving at station",
        "description": "Elevated Chennai Metro",
        "image_credit": "Reuters / Agency",
        "image_visual_type": "actual",
        "image_license_type": "cc_by",
        "width": 1600,
        "height": 1000,
    }
    s_actual = mp.score_media_candidate(actual_match, metadata=meta, article_title="Chennai Metro expansion")
    s_stock = mp.score_media_candidate(generic_stock, metadata=meta, article_title="Chennai Metro expansion")
    s_blocked = mp.score_media_candidate(blocked_agency, metadata=meta, article_title="Chennai Metro expansion")
    assert s_blocked == 0.0
    assert s_actual > s_stock + 0.25


def test_nasa_pexels_and_unsplash_adapters_preserve_attribution_and_rate_limits():
    mp.clear_provider_cache()
    meta = {"main_subject": "lunar mission", "people": [], "location": "", "english_keywords": ["lunar mission"]}

    fake_nasa_resp = MagicMock(status_code=200)
    fake_nasa_resp.json.return_value = {
        "collection": {
            "items": [
                {
                    "data": [
                        {
                            "media_type": "image",
                            "title": "NASA Meatball Logo",
                            "description": "Official NASA logo",
                            "nasa_id": "LOGO-1",
                        }
                    ],
                    "links": [{"render": "image", "href": "https://images-assets.nasa.gov/image/LOGO-1/logo.jpg"}],
                },
                {
                    "data": [
                        {
                            "media_type": "image",
                            "title": "Artemis lunar mission surface view",
                            "description": "Lunar mission view captured by NASA",
                            "nasa_id": "ART-2026",
                            "center": "JSC",
                            "keywords": ["lunar", "mission"],
                        }
                    ],
                    "links": [{"render": "image", "href": "https://images-assets.nasa.gov/image/ART-2026/thumb.jpg"}],
                },
            ]
        }
    }

    fake_unsplash_resp = MagicMock(status_code=200)
    fake_unsplash_resp.json.return_value = {
        "results": [
            {
                "id": "u-123",
                "width": 1080,
                "height": 1620,
                "alt_description": "Lunar mission night sky telescope",
                "urls": {"regular": "https://images.unsplash.com/photo-123?w=1080"},
                "links": {
                    "html": "https://unsplash.com/photos/u-123",
                    "download_location": "https://api.unsplash.com/photos/u-123/download",
                },
                "user": {"name": "Priya Menon", "links": {"html": "https://unsplash.com/@priya"}},
            }
        ]
    }

    with patch("apps.core.security.safe_http_get", return_value=fake_nasa_resp):
        nasa = mp.search_nasa_media("lunar mission", metadata=meta, article_title="Lunar mission update")
    assert nasa is not None
    assert nasa["image_source"] == "nasa_media"
    assert nasa["image_visual_type"] == "actual"
    assert "NASA" in nasa["image_credit"]
    assert nasa["evidence"]["logo_free"] is True
    assert nasa["evidence"]["third_party_copyright_free"] is True

    with patch.object(mp, "_get_setting", side_effect=lambda k, d="": "fake-un-key" if k == "UNSPLASH_ACCESS_KEY" else ("IsmaNEWS" if k == "UNSPLASH_APP_NAME" else d)):
        with patch("apps.core.security.safe_http_get", return_value=fake_unsplash_resp):
            un = mp.search_unsplash_photo("lunar mission", metadata=meta, article_title="Lunar mission update")
    assert un is not None
    assert un["image_source"] == "unsplash"
    assert un["image_visual_type"] == "illustrative"
    assert "utm_source=IsmaNEWS" in un["image_attribution_url"]
    assert un["image_download_tracking_url"].startswith("https://api.unsplash.com/")
    assert un["evidence"]["hotlink_preserved"] is True

    # Simulate HTTP 429 rate-limit backoff on Pexels
    fake_429 = MagicMock(status_code=429, headers={"Retry-After": "120"})
    with patch.object(mp, "_get_setting", side_effect=lambda k, d="": "fake-px-key" if k == "PEXELS_API_KEY" else d):
        with patch("apps.core.security.safe_http_get", return_value=fake_429) as mock_get:
            res1 = mp.search_pexels_photo("rain chennai", metadata=meta)
            res2 = mp.search_pexels_video("rain chennai", metadata=meta)
    assert res1 is None
    assert res2 is None
    assert mock_get.call_count == 1  # second call skipped due to cooldown


def test_rights_validation_and_tamil_visual_labels():
    from apps.news.rights import get_article_effective_rights_status, get_visual_label_ta

    assert get_visual_label_ta("actual") == ""
    assert get_visual_label_ta("illustrative") == "விளக்கப் படம்"
    assert get_visual_label_ta("stock_video") == "விளக்கக் காட்சி"
    assert get_visual_label_ta("ai_illustration") == "AI விளக்கப் படம்"

    # Valid Unsplash illustrative record passes
    valid_un = SimpleNamespace(
        workspace_id="ws-1",
        image_rights_status="approved",
        image_url="https://images.unsplash.com/photo-1",
        image_source="unsplash",
        image_source_page_url="https://unsplash.com/photos/1",
        image_license_type="unsplash_license",
        image_license_url="https://unsplash.com/license",
        image_credit="Photo by Priya on Unsplash",
        image_permission_evidence="Unsplash API photo 1",
        image_rights_approved_by_id=None,
        image_rights_approved_at="2026-12-27T00:00:00Z",
        image_auto_approved=True,
        image_visual_type="illustrative",
        image_download_tracking_url="https://api.unsplash.com/photos/1/download",
        image_attribution_url="https://unsplash.com/@priya?utm_source=IsmaNEWS&utm_medium=referral",
        image_verification_evidence={
            "provider": "unsplash",
            "license_verified": True,
            "relevance_verified": True,
            "attribution_verified": True,
            "hotlink_preserved": True,
            "illustrative_labeled": True,
        },
        text_only_approved=False,
    )
    assert get_article_effective_rights_status(valid_un) == "authorized"

    # Missing tracking URL on Unsplash must remain rights_pending
    invalid_un = SimpleNamespace(**{**valid_un.__dict__, "image_download_tracking_url": ""})
    assert get_article_effective_rights_status(invalid_un) == "rights_pending"

    # NASA logo_free=False must remain rights_pending
    invalid_nasa = SimpleNamespace(
        workspace_id="ws-1",
        image_rights_status="approved",
        image_url="https://images-assets.nasa.gov/image/LOGO/logo.jpg",
        image_source="nasa_media",
        image_source_page_url="https://images.nasa.gov/details/LOGO",
        image_license_type="public_domain",
        image_license_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
        image_credit="Image courtesy of NASA",
        image_permission_evidence="NASA LOGO",
        image_rights_approved_by_id=None,
        image_rights_approved_at="2026-12-27T00:00:00Z",
        image_auto_approved=True,
        image_visual_type="actual",
        image_verification_evidence={
            "provider": "nasa_media",
            "license_verified": True,
            "relevance_verified": True,
            "attribution_verified": True,
            "third_party_copyright_free": True,
            "logo_free": False,
        },
        text_only_approved=False,
    )
    assert get_article_effective_rights_status(invalid_nasa) == "rights_pending"


def test_stock_video_filter_graph_crops_cleanly_at_30fps():
    import video_worker

    graph, dur, frames = video_worker._build_scene_clip_filter_graph(
        duration_sec=5.0,
        scene_idx=2,
        stage_idx=2,
        badge_idx=3,
        stage_is_video=True,
        transition_style="crossfade",
        is_closing=False,
    )
    assert dur == 5.0
    assert frames == 150
    assert "force_original_aspect_ratio=increase" in graph
    assert "crop=" in graph
    assert "fps=30" in graph
    # Moving stock footage should NOT have zoompan applied directly on [2:v]
    stage_segment = graph.split("[stg]")[0].split("[2:v]")[-1]
    assert "zoompan" not in stage_segment
