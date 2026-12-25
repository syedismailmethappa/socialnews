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
from apps.templates.presets import SYSTEM_NEWS_PRESETS, ensure_system_presets, select_preset_for_category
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
        self.assertEqual(len(presets), len(SYSTEM_NEWS_PRESETS))
        self.assertEqual(len(presets), 10)
        names = {p.name for p in presets}
        self.assertIn("Breaking News", names)
        self.assertIn("Tamil Nadu News", names)
        self.assertIn("Minimal Editorial", names)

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
        ids_b = {row["id"] for row in (list_b.json().get("results", list_b.json()))}
        self.assertNotIn(tpl_id, ids_b)
        self.assertEqual(ContentTemplate.objects.filter(is_system_preset=True).count(), 10)
