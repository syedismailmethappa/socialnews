"""Tests for Template Studio presets, Pillow rendering, editorial safety, and Cloudinary persistence."""
from __future__ import annotations

import io
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.media.models import MediaAsset
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.models import ContentDraft
from apps.templates.models import ContentTemplate, TemplateVersion
from apps.templates.presets import (
    ISMANEWS_V2_PRESETS,
    SYSTEM_NEWS_PRESETS,
    ensure_system_presets,
    select_preset_for_category,
)
from apps.templates.renderer import render_news_graphic
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

User = get_user_model()


class TemplateAndGraphicGenerationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user_a = User.objects.create_user(email="editor_a@example.com", password="StrongPassword123!")
        self.ws_a = Workspace.objects.create(name="Desk A", owner=self.user_a)
        WorkspaceMember.objects.create(workspace=self.ws_a, user=self.user_a, role=WorkspaceMember.Role.OWNER)
        BrandKit.objects.create(
            workspace=self.ws_a,
            brand_name="NewsPilot Desk A",
            accent_color="#14B8A6",
            background_color="#08141A",
        )

        self.user_b = User.objects.create_user(email="editor_b@example.com", password="StrongPassword123!")
        self.ws_b = Workspace.objects.create(name="Desk B", owner=self.user_b)
        WorkspaceMember.objects.create(workspace=self.ws_b, user=self.user_b, role=WorkspaceMember.Role.OWNER)

        self.article_ta = NewsArticle.objects.create(
            workspace=self.ws_a,
            title="Tamil Nadu infrastructure update announced for coastal districts",
            canonical_url="https://example.com/tn-infra-1",
            content_hash="hash-tn-1",
            publisher_name="The Hindu",
            excerpt="Official announcement outlines phased upgrades for coastal rail and port links.",
            category="tamil_nadu",
            region="Tamil Nadu",
            language="ta",
            published_at=timezone.now(),
            verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
            editorial_status=NewsArticle.EditorialStatus.APPROVED,
            is_sensitive=False,
        )
        NewsSummary.objects.create(
            article=self.article_ta,
            language="ta",
            headline="தமிழ்நாடு கடலோர மாவட்டங்களில் புதிய உள்கட்டமைப்புத் திட்டம் அறிவிப்பு",
            summary="ரயில் மற்றும் துறைமுக இணைப்புகளை மேம்படுத்தும் புதிய திட்டத்தின் முதல் கட்ட பணிகள் விரைவில் தொடங்க உள்ளன.",
        )

        self.sensitive_article = NewsArticle.objects.create(
            workspace=self.ws_a,
            title="Sensitive breaking report awaiting confirmation",
            canonical_url="https://example.com/sensitive-1",
            content_hash="hash-sens-1",
            publisher_name="Example Wire",
            excerpt="Awaiting official verification.",
            category="breaking",
            region="India",
            language="en",
            published_at=timezone.now(),
            verification_status=NewsArticle.VerificationStatus.NEEDS_REVIEW,
            editorial_status=NewsArticle.EditorialStatus.PENDING,
            is_sensitive=True,
        )

    def test_ten_system_presets_seeded_and_category_selection(self):
        presets = ensure_system_presets()
        legacy_names = {p["name"] for p in SYSTEM_NEWS_PRESETS}
        v2_names = {p["name"] for p in ISMANEWS_V2_PRESETS}
        expected_names = legacy_names | v2_names

        self.assertTrue(legacy_names.isdisjoint(v2_names))
        self.assertEqual(len(presets), len(expected_names))

        by_name = {p.name: p for p in presets}
        self.assertEqual(set(by_name.keys()), expected_names)

        # All original templates remain available and active
        for name in legacy_names:
            self.assertIn(name, by_name)
            self.assertTrue(by_name[name].is_active, f"Original preset {name} must stay active")

        # All IsmaNEWS Broadcast v2 templates are seeded and inactive by default
        for name in v2_names:
            self.assertIn(name, by_name)
            self.assertFalse(by_name[name].is_active, f"v2 preset {name} must remain inactive by default")

        self.assertEqual(select_preset_for_category("tamil_nadu").name, "Tamil Nadu News")
        self.assertEqual(select_preset_for_category("ai").name, "Technology and AI")
        self.assertEqual(select_preset_for_category("cricket").name, "Sports News")
        self.assertEqual(select_preset_for_category("unknown_topic").name, "Daily News Brief")

    def test_renderer_produces_1080x1350_png_for_en_ta_hi_and_long_text(self):
        cases = [
            ("en", "breaking", "Long headline " * 18, "Detailed summary text " * 28),
            ("ta", "tamil_nadu", "தமிழ்நாடு முக்கிய செய்தி " * 8, "அதிகாரப்பூர்வ தகவல் சுருக்கம் " * 12),
            ("hi", "india", "भारत समाचार मुख्य शीर्षक " * 8, "विस्तृत समाचार सारांश और विवरण " * 12),
        ]
        for lang, variant, headline, summary in cases:
            png_bytes, meta = render_news_graphic(
                format_key="1080x1350",
                context={
                    "headline": headline,
                    "summary": summary,
                    "category": variant,
                    "date": "25 Dec 2026",
                    "source": "Verified Source",
                    "brand_name": "NewsPilot Desk A",
                },
                language=lang,
                canvas_json={"layoutVariant": variant, "accentColor": "#3B82F6", "bgColor": "#0F1624"},
            )
            img = Image.open(io.BytesIO(png_bytes))
            self.assertEqual(img.size, (1080, 1350))
            self.assertEqual(meta["width"], 1080)
            self.assertEqual(meta["height"], 1350)

    def test_sensitive_unapproved_article_blocked(self):
        self.client.force_authenticate(user=self.user_a)
        resp = self.client.post(
            "/api/v1/templates/generate/",
            {"article_id": str(self.sensitive_article.id), "language": "en"},
            format="json",
            HTTP_X_WORKSPACE_ID=str(self.ws_a.id),
        )
        self.assertEqual(resp.status_code, 409)

    @override_settings(CLOUDINARY_CLOUD_NAME="", CLOUDINARY_API_KEY="", CLOUDINARY_API_SECRET="")
    def test_missing_cloudinary_returns_503_not_simulated_success(self):
        self.client.force_authenticate(user=self.user_a)
        resp = self.client.post(
            "/api/v1/templates/generate/",
            {"article_id": str(self.article_ta.id), "language": "ta", "upload_to_cloudinary": True},
            format="json",
            HTTP_X_WORKSPACE_ID=str(self.ws_a.id),
        )
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(MediaAsset.objects.filter(workspace=self.ws_a).count(), 0)

    @override_settings(CLOUDINARY_CLOUD_NAME="demo", CLOUDINARY_API_KEY="key", CLOUDINARY_API_SECRET="secret")
    @patch("cloudinary.uploader.upload")
    def test_generate_uploads_saves_media_and_draft_link(self, mock_upload):
        mock_upload.return_value = {
            "secure_url": "https://res.cloudinary.com/demo/image/upload/v1/newspilot/tn.png",
            "public_id": "newspilot/tn",
            "width": 1080,
            "height": 1350,
        }
        self.client.force_authenticate(user=self.user_a)
        resp = self.client.post(
            "/api/v1/templates/generate/",
            {"article_id": str(self.article_ta.id), "language": "ta", "upload_to_cloudinary": True},
            format="json",
            HTTP_X_WORKSPACE_ID=str(self.ws_a.id),
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["template_name"], "Tamil Nadu News")
        self.assertEqual(data["dimensions"], {"width": 1080, "height": 1350})
        self.assertFalse(data["auto_published"])

        asset = MediaAsset.objects.get(id=data["media_asset"]["id"])
        self.assertEqual(asset.workspace_id, self.ws_a.id)
        draft = ContentDraft.objects.get(id=data["draft_id"])
        self.assertEqual(draft.status, ContentDraft.Status.DRAFT)
        self.assertIn(self.article_ta, draft.articles.all())
        self.assertIn(asset, draft.media_assets.all())

    def test_custom_template_versioning_and_workspace_isolation(self):
        self.client.force_authenticate(user=self.user_a)
        create_resp = self.client.post(
            "/api/v1/templates/",
            {
                "name": "Desk A Morning Card",
                "category": "daily_headline",
                "format": "1080x1350",
                "language": "en",
                "canvas_json": {"layoutVariant": "daily_brief", "accentColor": "#14B8A6", "bgColor": "#08141A"},
            },
            format="json",
            HTTP_X_WORKSPACE_ID=str(self.ws_a.id),
        )
        self.assertEqual(create_resp.status_code, 201)
        tpl_id = create_resp.json()["id"]

        patch_resp = self.client.patch(
            f"/api/v1/templates/{tpl_id}/",
            {"canvas_json": {"layoutVariant": "daily_brief", "accentColor": "#EF4444", "bgColor": "#090D16"}},
            format="json",
            HTTP_X_WORKSPACE_ID=str(self.ws_a.id),
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertEqual(patch_resp.json()["version"], 2)
        self.assertEqual(TemplateVersion.objects.filter(template_id=tpl_id).count(), 2)

        # Workspace B cannot read or modify Workspace A's custom template
        self.client.force_authenticate(user=self.user_b)
        list_b = self.client.get("/api/v1/templates/", HTTP_X_WORKSPACE_ID=str(self.ws_b.id))
        rows_b = list_b.json().get("results", list_b.json())
        ids_b = {row["id"] for row in rows_b}
        names_b = {row["name"] for row in rows_b}
        self.assertNotIn(tpl_id, ids_b)

        legacy_names = {p["name"] for p in SYSTEM_NEWS_PRESETS}
        v2_names = {p["name"] for p in ISMANEWS_V2_PRESETS}
        expected_system_names = legacy_names | v2_names

        system_qs = ContentTemplate.objects.filter(is_system_preset=True)
        self.assertEqual(system_qs.count(), len(expected_system_names))
        self.assertEqual({t.name for t in system_qs}, expected_system_names)
        self.assertTrue(expected_system_names.issubset(names_b))
        self.assertEqual(
            system_qs.filter(name__in=legacy_names, is_active=True).count(),
            len(legacy_names),
        )
        self.assertEqual(
            system_qs.filter(name__in=v2_names, is_active=False).count(),
            len(v2_names),
        )

    def test_bundled_noto_fonts_and_glyph_coverage_en_ta_hi_mixed(self):
        from apps.templates.font_engine import get_font_diagnostics, segment_script_runs, verify_text_glyph_coverage

        diag = get_font_diagnostics()
        self.assertTrue(diag["all_bundled_fonts_present"], f"Missing bundled fonts: {diag}")
        for script in ("en", "ta", "hi"):
            for weight in ("regular", "bold"):
                self.assertGreater(diag["files"][script][weight]["glyph_count"], 100)

        self.assertEqual(verify_text_glyph_coverage("Breaking News 2026", "en", "bold"), [])
        self.assertEqual(verify_text_glyph_coverage("தமிழ்நாடு செய்தி சுருக்கம் முக்கிய அறிவிப்பு", "ta", "bold"), [])
        self.assertEqual(verify_text_glyph_coverage("भारत मुख्य समाचार विवरण", "hi", "bold"), [])
        self.assertEqual(verify_text_glyph_coverage("AI மற்றும் தமிழ்நாடு 2026", "ta", "bold"), [])

        runs = segment_script_runs("AI மற்றும் தமிழ்நாடு 2026", default_script="ta")
        self.assertTrue(any(r.script == "en" for r in runs))
        self.assertTrue(any(r.script == "ta" for r in runs))

    def test_bbc_world_south_africa_not_classified_as_india(self):
        from apps.news.classifier import classify_article

        res = classify_article(
            title="South Africa parliament debates new energy grid plan",
            excerpt="Lawmakers in Cape Town reviewed utility reforms for Johannesburg and Durban.",
            canonical_url="https://www.bbc.co.uk/news/world-africa-123456",
            source_name="BBC World",
            source_url="https://feeds.bbci.co.uk/news/world/rss.xml",
            source_category="india",  # Even with stale source metadata
            source_region="India",
        )
        self.assertEqual(res["category"], "world")
        self.assertEqual(res["region"], "South Africa")

        # Reclassify endpoint updates existing misclassified DB row
        bad_art = NewsArticle.objects.create(
            workspace=self.ws_a,
            title="South Africa flood recovery continues in Durban",
            canonical_url="https://www.bbc.co.uk/news/world-africa-999999",
            content_hash="hash-za-1",
            publisher_name="BBC World",
            excerpt="Officials in Pretoria coordinate emergency assistance.",
            category="india",
            region="India",
            language="en",
            published_at=timezone.now(),
        )
        self.client.force_authenticate(user=self.user_a)
        resp = self.client.post("/api/v1/news/reclassify/", format="json", HTTP_X_WORKSPACE_ID=str(self.ws_a.id))
        self.assertEqual(resp.status_code, 200)
        bad_art.refresh_from_db()
        self.assertEqual(bad_art.category, "world")
        self.assertEqual(bad_art.region, "South Africa")

    def test_honest_verification_kicker_prevents_false_verified_label(self):
        from apps.news.classifier import get_verification_kicker, is_article_genuinely_verified

        single = NewsArticle.objects.create(
            workspace=self.ws_a,
            title="Single source international update",
            canonical_url="https://example.com/single-1",
            content_hash="hash-s1",
            publisher_name="BBC World",
            excerpt="Initial report awaiting corroboration.",
            category="world",
            region="Global",
            verification_status=NewsArticle.VerificationStatus.SINGLE_SOURCE,
            editorial_status=NewsArticle.EditorialStatus.PENDING,
            published_at=timezone.now(),
        )
        self.assertFalse(is_article_genuinely_verified(single))
        self.assertEqual(get_verification_kicker(single), "SINGLE SOURCE")
        self.assertFalse(is_article_genuinely_verified(self.sensitive_article))
        self.assertEqual(get_verification_kicker(self.sensitive_article), "NEEDS REVIEW")
        self.assertTrue(is_article_genuinely_verified(self.article_ta))
        self.assertEqual(get_verification_kicker(self.article_ta), "VERIFIED BRIEF")

    @patch("apps.templates.font_engine.detect_shaping_engine", return_value="none")
    def test_missing_shaping_engine_returns_422_never_tofu_boxes(self, _mock_engine):
        from apps.templates.font_engine import FontRenderingError, ensure_renderable

        with self.assertRaises(FontRenderingError):
            ensure_renderable("தமிழ்நாடு செய்தி", language="ta", weight="bold")

        self.client.force_authenticate(user=self.user_a)
        resp = self.client.post(
            "/api/v1/templates/generate/",
            {"article_id": str(self.article_ta.id), "language": "ta", "upload_to_cloudinary": False},
            format="json",
            HTTP_X_WORKSPACE_ID=str(self.ws_a.id),
        )
        self.assertEqual(resp.status_code, 422)
        self.assertIn("shaping", resp.json()["detail"].lower())

