"""Regression tests for the IsmaNEWS visual redesign, 6 Broadcast v2 templates,
customization validation, Owner/Admin activation & rollback gating, and
Instagram Reels safe-area geometry (stdlib-only, zero Instagram publishing).
"""
from __future__ import annotations

import ast
import importlib.util
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load_module(name: str, rel_path: str):
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


presets = _load_module("ismanews_presets_under_test", "backend/apps/templates/presets.py")
video_templates = _load_module("ismanews_video_templates_under_test", "workers/video_templates.py")


class NewsroomRedesignTemplateTests(unittest.TestCase):
    def test_legacy_ten_presets_preserved(self):
        self.assertEqual(len(presets.SYSTEM_NEWS_PRESETS), 10)
        names = {p["name"] for p in presets.SYSTEM_NEWS_PRESETS}
        self.assertIn("Breaking News", names)
        self.assertIn("Tamil Nadu News", names)
        self.assertIn("World News", names)

    def test_six_ismanews_v2_presets_inactive_by_default(self):
        v2 = presets.ISMANEWS_V2_PRESETS
        self.assertEqual(len(v2), 6)
        categories = {p["category"] for p in v2}
        self.assertEqual(
            categories,
            {"breaking", "world", "tamil_nadu", "india", "technology", "sports"},
        )
        for tpl in v2:
            self.assertFalse(tpl["is_active"], f"{tpl['name']} must start inactive by default")
            self.assertEqual(tpl["format"], "1080x1350")
            self.assertEqual(tpl["language"], "ta")
            cj = tpl["canvas_json"]
            self.assertEqual(cj["templateSuite"], "ismanews_broadcast_v2")
            self.assertEqual(cj["bgColor"], "#081225")
            self.assertEqual(cj["textColor"], "#F8FAFC")
            self.assertTrue(cj["illustrativeLabelTa"])
            self.assertTrue(cj["footerAttribution"])
            self.assertIn(cj["logoPlacement"], presets.ALLOWED_LOGO_PLACEMENTS)
            self.assertIn(cj["photoCrop"], presets.ALLOWED_PHOTO_CROPS)
            self.assertIn(cj["subtitleStyle"], presets.ALLOWED_SUBTITLE_STYLES)
            self.assertIn(cj["transitionStyle"], presets.ALLOWED_TRANSITION_STYLES)
            self.assertIn(cj["introOutroStyle"], presets.ALLOWED_INTRO_OUTRO_STYLES)

    def test_breaking_news_label_strictly_gated(self):
        for tpl in presets.ISMANEWS_V2_PRESETS:
            show_breaking = tpl["canvas_json"]["showBreakingLabel"]
            if tpl["category"] == "breaking":
                self.assertTrue(show_breaking)
                self.assertEqual(tpl["canvas_json"]["accentColor"], "#F01832")
            else:
                self.assertFalse(show_breaking, f"Non-breaking template {tpl['name']} must not show Breaking label")

    def test_customization_validator_accepts_valid_and_rejects_invalid(self):
        valid = presets.validate_template_canvas_customization(
            {
                "accentColor": "#1259e8",
                "bgColor": "#081225",
                "headlineFontSize": 68,
                "summaryFontSize": 32,
                "logoPlacement": "top_right",
                "photoCrop": "face_bias",
                "subtitleStyle": "high_contrast",
                "transitionStyle": "slide",
                "introOutroStyle": "minimal_fade",
                "footerAttribution": "  IsmaNEWS · Tamil Desk  ",
            }
        )
        self.assertEqual(valid["accentColor"], "#1259E8")
        self.assertEqual(valid["footerAttribution"], "IsmaNEWS · Tamil Desk")

        for bad_payload in [
            {"accentColor": "javascript:alert(1)"},
            {"bgColor": "#12"},
            {"headlineFontSize": 18},
            {"summaryFontSize": 120},
            {"logoPlacement": "bottom_overlap"},
            {"photoCrop": "stretch"},
            {"subtitleStyle": "neon_glow"},
            {"transitionStyle": "spin_3d"},
            {"introOutroStyle": "autoplay_music"},
        ]:
            with self.assertRaises(ValueError, msg=f"Expected rejection for {bad_payload}"):
                presets.validate_template_canvas_customization(bad_payload)

    def test_reel_safe_zones_non_overlapping(self):
        zones = [
            video_templates.ZONE_TOP_BAR,
            video_templates.ZONE_BADGE_ROW,
            video_templates.ZONE_MEDIA_STAGE,
            video_templates.ZONE_HEADLINE_HOOK,
            video_templates.ZONE_SUPPORT_HOOK,
            video_templates.ZONE_SUBTITLE_SAFE,
            video_templates.ZONE_ATTRIBUTION,
            video_templates.ZONE_PROGRESS_BAR,
        ]
        for (start_a, end_a), (start_b, end_b) in zip(zones, zones[1:]):
            self.assertLess(start_a, end_a)
            self.assertLess(end_a, start_b, f"Zones overlap: {(start_a, end_a)} vs {(start_b, end_b)}")
        self.assertEqual(video_templates.TARGET_WIDTH, 1080)
        self.assertEqual(video_templates.TARGET_HEIGHT, 1920)
        self.assertEqual(video_templates.TARGET_FPS, 30)

    def test_reel_design_resolution_subtitle_and_intro_outro_styles(self):
        # Legacy classic_boxed behavior stays intact when explicitly selected
        d_hc_legacy = video_templates.resolve_effective_design(
            "modern_news",
            {"layout_mode": "classic_boxed", "subtitle_style": "high_contrast", "intro_outro_style": "none"},
            {},
            language="ta",
        )
        self.assertEqual(d_hc_legacy["layout_mode"], "classic_boxed")
        self.assertFalse(d_hc_legacy["cinematic_fullscreen"])
        self.assertEqual(d_hc_legacy["subtitle_style"], "high_contrast")
        self.assertEqual(d_hc_legacy["subtitle_bg_alpha"], 225)
        self.assertFalse(d_hc_legacy["include_closing_card"])

        d_min_legacy = video_templates.resolve_effective_design(
            "breaking_news",
            {"layout_mode": "classic_boxed", "subtitle_style": "minimal_shadow", "intro_outro_style": "broadcast_sting"},
            {},
            language="ta",
        )
        self.assertEqual(d_min_legacy["layout_mode"], "classic_boxed")
        self.assertFalse(d_min_legacy["cinematic_fullscreen"])
        self.assertEqual(d_min_legacy["subtitle_bg_alpha"], 110)
        self.assertTrue(d_min_legacy["include_closing_card"])
        self.assertFalse(d_min_legacy["follow_cta_overlay_enabled"])

        # Full-Screen Cinematic News Mode default subtitle styles & overlay CTA behavior
        d_cine_default = video_templates.resolve_effective_design(
            "breaking_news",
            {"intro_outro_style": "broadcast_sting"},
            {},
            language="ta",
        )
        self.assertEqual(d_cine_default["layout_mode"], "cinematic_fullscreen")
        self.assertTrue(d_cine_default["cinematic_fullscreen"])
        self.assertEqual(d_cine_default["subtitle_style"], "minimal_shadow")
        self.assertEqual(d_cine_default["subtitle_bg_alpha"], 96)
        self.assertFalse(d_cine_default["include_closing_card"])
        self.assertFalse(d_cine_default["outro_card_enabled"])
        self.assertTrue(d_cine_default["follow_cta_overlay_enabled"])

        d_cine_hc = video_templates.resolve_effective_design(
            "modern_news",
            {"subtitle_style": "high_contrast"},
            {},
            language="ta",
        )
        self.assertEqual(d_cine_hc["layout_mode"], "cinematic_fullscreen")
        self.assertEqual(d_cine_hc["subtitle_style"], "high_contrast")
        self.assertEqual(d_cine_hc["subtitle_bg_alpha"], 225)
        self.assertFalse(d_cine_hc["include_closing_card"])
        self.assertTrue(d_cine_hc["follow_cta_overlay_enabled"])

    def test_renderer_guards_and_template_urls_rbac(self):
        renderer_src = (REPO_ROOT / "backend/apps/templates/renderer.py").read_text(encoding="utf-8")
        self.assertIn("def _crop_photo_cover", renderer_src)
        self.assertIn("def _apply_bottom_scrim", renderer_src)
        self.assertIn("show_breaking_label", renderer_src)
        self.assertIn("is_illustrative", renderer_src)
        self.assertIn("image_credit.lower() not in (source or \"\").lower()", renderer_src)
        ast.parse(renderer_src, filename="renderer.py")

        urls_src = (REPO_ROOT / "backend/apps/templates/urls.py").read_text(encoding="utf-8")
        self.assertIn("def activate(", urls_src)
        self.assertIn("def rollback(", urls_src)
        self.assertIn("future_content_only", urls_src)
        self.assertIn("WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN", urls_src)
        self.assertNotIn("ScheduledPost.objects", urls_src)
        ast.parse(urls_src, filename="urls.py")


if __name__ == "__main__":
    unittest.main()
