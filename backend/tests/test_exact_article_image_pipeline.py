"""
End-to-end tests for exact NewsArticle -> VideoScene -> Worker -> Publishing
image mapping across sports, technology, politics, business, and international news.

Safe by design: DRY_RUN stays True and ALLOW_LIVE_PUBLISHING stays False.
Run locally with: pytest backend/tests/test_exact_article_image_pipeline.py -v
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.ai_agents.services import (
    _extract_article_page_image_candidates,
    _is_candidate_editorial_image_url,
    _score_candidate_resolution,
    classify_image_rights,
    resolve_article_image,
)
from apps.automation.models import AutomationJob
from apps.instagram.client import _validate_media_and_image_rights
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.models import ContentDraft, ScheduledPost
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject, VideoScene
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-exact-image"
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

CATEGORIES = [
    ("sports", "https://media.sportsdesk.example/match-1280.jpg", "Sports Desk"),
    ("technology", "https://media.techwire.example/chip-1280.jpg", "Tech Wire"),
    ("politics", "https://media.civicnews.example/parliament-1280.jpg", "Civic News"),
    ("business", "https://media.marketbeat.example/exchange-1280.jpg", "Market Beat"),
    ("international", "https://media.globalpress.example/summit-1280.jpg", "Global Press"),
]


def _make_workspace(
    name: str,
    *,
    automation_mode: str = Workspace.AutomationMode.APPROVAL,
    email_prefix: str = "editor",
) -> tuple[User, Workspace]:
    import uuid

    user = User.objects.create_user(
        email=f"{email_prefix}-{uuid.uuid4().hex[:8]}@example.com",
        password="strong-password-123!",
    )
    ws = Workspace.objects.create(
        name=name,
        owner=user,
        automation_mode=automation_mode,
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    return user, ws


def _make_article(
    ws: Workspace,
    src: NewsSource,
    *,
    category: str,
    title: str,
    url: str,
    image_url: str = "",
    image_license: str = "",
    publisher: str = "Test Publisher",
) -> NewsArticle:
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=url,
        content_hash=f"hash-{category}-{title[:24]}",
        publisher_name=publisher,
        category=category,
        language="en",
        published_at=timezone.now(),
        image_url=image_url,
        image_license=image_license,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
    )


def test_html_and_rss_candidates_reject_logos_ads_trackers_and_rank_highest_res():
    html_doc = """
    <html><head>
      <meta property="og:image" content="https://cdn.example.org/story-small.jpg" />
      <meta property="og:image:width" content="480" />
      <meta property="og:image:height" content="270" />
      <meta property="og:image" content="https://cdn.example.org/story-hd.jpg" />
      <meta property="og:image:width" content="1600" />
      <meta property="og:image:height" content="900" />
      <meta name="twitter:image" content="https://cdn.example.org/site-logo-wordmark.png" />
      <meta name="twitter:image" content="https://cdn.example.org/story-tw.jpg" />
      <meta name="twitter:image:width" content="1200" />
      <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"NewsArticle",
         "image":[{"@type":"ImageObject","url":"https://cdn.example.org/schema-hero.jpg","width":1920,"height":1080}]}
      </script>
    </head></html>
    """
    cands = _extract_article_page_image_candidates(html_doc, page_url="https://publisher.example.org/article/1")
    urls = [u for u, _orig in cands]
    # Highest declared OG image beats small OG image
    assert urls.index("https://cdn.example.org/story-hd.jpg") < urls.index("https://cdn.example.org/story-small.jpg")
    # Logo wordmark rejected
    assert all("wordmark" not in u for u in urls)
    assert "https://cdn.example.org/schema-hero.jpg" in urls
    assert "https://cdn.example.org/story-tw.jpg" in urls

    blocked_urls = [
        "https://cdn.example.org/brand-masthead.png",
        "https://taboola.com/promo/card.jpg",
        "https://cdn.outbrain.com/widget/thumb.jpg",
        "https://cdn.example.org/ads/banner-300x250.jpg",
        "https://cdn.example.org/tracking/pixel-1x1.gif",
        "https://cdn.example.org/default-share-image.jpg",
        "https://cdn.example.org/placeholder-news.webp",
        "https://cdn.example.org/stock/watermarked-preview.jpg",
        "https://cdn.example.org/icons/icon-64x64.png",
        "http://cdn.example.org/insecure-photo.jpg",
        "https://user:pass@cdn.example.org/secret.jpg",
    ]
    for bad in blocked_urls:
        assert not _is_candidate_editorial_image_url(bad), f"Expected blocked URL: {bad}"

    # Resolution scoring prefers HD editorial photo over low-res thumbnail
    low_score = _score_candidate_resolution({"width": 400, "height": 225}, "rss_media_thumbnail")
    hd_score = _score_candidate_resolution({"width": 1280, "height": 720}, "og_image")
    assert hd_score > low_score


def test_resolve_article_image_prefers_highest_verified_resolution():
    # Put the lower-resolution photo FIRST without declared width hints so selection
    # genuinely relies on validate_and_inspect_remote_image decoded pixel area.
    entry = {
        "media_content": [
            {"url": "https://cdn.sportsdesk.example/thumb-480.jpg", "type": "image/jpeg"},
            {"url": "https://cdn.sportsdesk.example/hero-1600.jpg", "type": "image/jpeg"},
        ]
    }
    validated_urls: list[str] = []

    def fake_validate(url: str, **_kwargs):
        validated_urls.append(url)
        if "hero-1600" in url:
            return (
                True,
                {
                    "final_url": url,
                    "format": "jpeg",
                    "content_type": "image/jpeg",
                    "size_bytes": 184320,
                    "width": 1600,
                    "height": 900,
                },
                b"\xff\xd8\xff" + b"\x00" * 512,
                "",
            )
        if "thumb-480" in url:
            return (
                True,
                {
                    "final_url": url,
                    "format": "jpeg",
                    "content_type": "image/jpeg",
                    "size_bytes": 24576,
                    "width": 480,
                    "height": 270,
                },
                b"\xff\xd8\xff" + b"\x00" * 512,
                "",
            )
        return False, {}, b"", "not found"

    with patch("apps.ai_agents.services.validate_and_inspect_remote_image", side_effect=fake_validate):
        res = resolve_article_image(
            entry=entry,
            article_url="https://sportsdesk.example/match-report",
            source_name="Sports Desk",
            validate_image=True,
        )
    assert "https://cdn.sportsdesk.example/thumb-480.jpg" in validated_urls
    assert "https://cdn.sportsdesk.example/hero-1600.jpg" in validated_urls
    assert res["image_url"] == "https://cdn.sportsdesk.example/hero-1600.jpg"
    assert res["dimensions"] == "1600x900"
    assert classify_image_rights(res["image_license"]) == "rights_pending"
    assert "Sports Desk" in res["image_license"]


def test_worker_safe_media_ranks_og_candidates_and_blocks_ssrf():
    from workers import safe_media

    html = """
    <html><head>
      <meta property="og:image" content="https://img.techwire.example/low-500.jpg" />
      <meta property="og:image:width" content="500" />
      <meta property="og:image:height" content="300" />
      <meta property="og:image" content="https://img.techwire.example/high-1400.jpg" />
      <meta property="og:image:width" content="1400" />
      <meta property="og:image:height" content="788" />
      <meta property="og:image" content="https://img.techwire.example/site-logo.png" />
      <meta name="twitter:image" content="https://img.techwire.example/ad-banner.jpg" />
    </head></html>
    """
    ranked = safe_media.extract_og_image_candidates_from_html(html, "https://techwire.example/story/1")
    ranked_urls = [url for _w, url, _origin in ranked]
    assert ranked_urls[0] == "https://img.techwire.example/high-1400.jpg"
    assert "https://img.techwire.example/low-500.jpg" in ranked_urls
    assert all("logo" not in u and "ad-banner" not in u for u in ranked_urls)

    assert not safe_media._normalize_og_image_url("http://img.example.com/a.jpg", "https://example.com")
    assert not safe_media._normalize_og_image_url("https://user:pass@img.example.com/a.jpg", "https://example.com")
    assert not safe_media._normalize_og_image_url("https://news.google.com/rss/a.jpg", "https://example.com")
    with pytest.raises(safe_media.UnsafeMediaError):
        safe_media.resolve_and_validate_url("https://localhost/internal.jpg")
    with pytest.raises(safe_media.UnsafeMediaError):
        safe_media.resolve_and_validate_url("https://127.0.0.1/internal.jpg")
    with pytest.raises(safe_media.UnsafeMediaError):
        safe_media.resolve_and_validate_url("https://169.254.169.254/latest/meta-data/")


def test_worker_gemini_ignores_hallucinated_image_urls():
    from workers import video_worker

    articles = [
        {
            "id": f"art-{cat}",
            "title": f"{cat.title()} headline",
            "summary": f"Summary for {cat}",
            "publisher_name": pub,
            "category": cat,
            "image_url": img,
        }
        for cat, img, pub in CATEGORIES
    ]

    hallucinated_response = {
        "opening_hook": "Top 5 stories",
        "scenes": [
            {
                "article_id": f"art-{cat}",
                "headline": f"{cat.title()} scene",
                "on_screen_text": f"{cat.title()} update",
                "narration_text": f"Details about {cat} news today.",
                "duration_seconds": 6,
                "source_credit": pub,
                "image_url": f"https://hallucinated.evil.example/fake-{cat}.jpg",
            }
            for cat, _img, pub in CATEGORIES
        ],
    }

    import os
    import types

    fake_client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: SimpleNamespace(text=json.dumps(hallucinated_response))
        )
    )
    fake_genai_mod = types.ModuleType("google.genai")
    fake_genai_mod.Client = lambda **_kw: fake_client
    fake_types_mod = types.ModuleType("google.genai.types")
    fake_types_mod.GenerateContentConfig = lambda **kw: kw
    fake_google_mod = types.ModuleType("google")
    fake_google_mod.genai = fake_genai_mod

    with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), patch.dict(
        sys.modules,
        {"google": fake_google_mod, "google.genai": fake_genai_mod, "google.genai.types": fake_types_mod},
    ):
        _hook, scenes = video_worker._generate_scenes_with_gemini(articles, "en")

    assert len(scenes) == 5
    for sc, (cat, expected_img, _pub) in zip(scenes, CATEGORIES):
        assert sc["source_article_id"] == f"art-{cat}"
        assert sc["image_url"] == expected_img
        assert "hallucinated" not in sc["image_url"]


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_worker_context_preserves_exact_article_mapping_without_rotation():
    _user, ws = _make_workspace(
        "Exact Img WS",
        automation_mode=Workspace.AutomationMode.APPROVAL,
        email_prefix="exact-ctx",
    )
    src = NewsSource.objects.create(
        workspace=ws,
        name="Multi Category Feed",
        url="https://feed.example/rss.xml",
        category="india",
        region="India",
        language="en",
    )

    articles = []
    for cat, img_url, pub in CATEGORIES:
        # Leave technology intentionally missing to verify NO unrelated photo substitution!
        final_img = "" if cat == "technology" else img_url
        articles.append(
            _make_article(
                ws,
                src,
                category=cat,
                title=f"{cat.title()} Breaking Story",
                url=f"https://{cat}.publisher.example/story",
                image_url=final_img,
                image_license=f"Owned editorial license — {pub}" if final_img else "",
                publisher=pub,
            )
        )

    vp = VideoProject.objects.create(
        workspace=ws,
        title="5-Category Bulletin",
        video_type=VideoProject.VideoType.CUSTOM,
        language="en",
        status=VideoProject.Status.QUEUED,
    )
    vp.source_articles.set(articles)

    created_scenes = []
    for idx, art in enumerate(articles, start=1):
        created_scenes.append(
            VideoScene.objects.create(
                project=vp,
                source_article=art,
                order_index=idx,
                headline=art.title,
                on_screen_text=art.title,
                narration_text=f"Narration for {art.category}",
                duration_seconds=5,
                source_credit=art.publisher_name,
            )
        )

    job = AutomationJob.objects.create(
        workspace=ws,
        job_type="render_video",
        idempotency_key=f"exact-img-ctx-{vp.id}",
        run_after=timezone.now(),
        status=AutomationJob.Status.LEASED,
        payload={"video_project_id": str(vp.id)},
    )

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    resp = client.get(f"/api/v1/automation/internal/jobs/{job.id}/context/")
    assert resp.status_code == 200, resp.data

    ctx_scenes = resp.data["scenes"]
    assert len(ctx_scenes) == 5
    for sc_ctx, art in zip(ctx_scenes, articles):
        assert sc_ctx["source_article_id"] == str(art.id)
        assert sc_ctx["category"] == art.category
        if art.category == "technology":
            # MUST remain empty — never substituted with sports/politics/etc. photo!
            assert sc_ctx["image_url"] == ""
            assert sc_ctx["image_origin"] == "none"
        else:
            assert sc_ctx["image_url"] == art.image_url


@pytest.mark.django_db
def test_upload_image_targets_exact_scene_article_not_first_article():
    user, ws = _make_workspace(
        "Upload Scope WS",
        automation_mode=Workspace.AutomationMode.APPROVAL,
        email_prefix="upload-scope",
    )
    src = NewsSource.objects.create(
        workspace=ws,
        name="Desk Feed",
        url="https://desk.example/rss.xml",
        category="india",
        region="India",
        language="en",
    )
    art_sports = _make_article(
        ws,
        src,
        category="sports",
        title="Sports Story",
        url="https://sports.example/1",
        image_url="https://media.sports.example/original.jpg",
        image_license="Owned photo — Sports Desk",
        publisher="Sports Desk",
    )
    art_tech = _make_article(
        ws,
        src,
        category="technology",
        title="Tech Story",
        url="https://tech.example/1",
        image_url="",
        image_license="",
        publisher="Tech Wire",
    )

    vp = VideoProject.objects.create(workspace=ws, title="Two Story Video", language="en")
    vp.source_articles.set([art_sports, art_tech])
    VideoScene.objects.create(
        project=vp,
        source_article=art_sports,
        order_index=1,
        headline="Sports",
        narration_text="Sports narration",
    )
    sc_tech = VideoScene.objects.create(
        project=vp,
        source_article=art_tech,
        order_index=2,
        headline="Tech",
        narration_text="Tech narration",
    )

    client = APIClient()
    client.force_authenticate(user=user)
    client.defaults["HTTP_X_WORKSPACE_ID"] = str(ws.id)

    import struct
    import zlib

    def _make_png_bytes(w: int = 240, h: int = 160, rgb: tuple[int, int, int] = (20, 140, 220)) -> bytes:
        raw_rows = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
        def _chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(raw_rows, level=6))
            + _chunk(b"IEND", b"")
        )

    valid_png = _make_png_bytes()
    upload = SimpleUploadedFile("tech-photo.png", valid_png, content_type="image/png")

    with patch("apps.videos.urls._configure_cloudinary", return_value=True), patch(
        "apps.videos.urls.cloudinary.uploader.upload",
        return_value={"secure_url": "https://res.cloudinary.com/demo/image/upload/tech-photo.png", "width": 240, "height": 160, "bytes": len(valid_png), "public_id": "tech-photo"},
    ):
        resp = client.post(
            f"/api/v1/videos/{vp.id}/upload-image/",
            {
                "file": upload,
                "target": "scene",
                "scene_id": str(sc_tech.id),
                "apply_to_article": "true",
                "license_name": "Owned studio photograph",
                "attribution_text": "Tech Wire",
            },
            format="multipart",
        )

    assert resp.status_code == 201, resp.data
    art_sports.refresh_from_db()
    art_tech.refresh_from_db()
    assert art_sports.image_url == "https://media.sports.example/original.jpg"
    assert art_tech.image_url == "https://res.cloudinary.com/demo/image/upload/tech-photo.png"


@pytest.mark.django_db
def test_missing_scene_image_or_pending_rights_blocks_auto_publish():
    from apps.instagram.models import InstagramAccount

    _user, ws = _make_workspace(
        "Publish Guard WS",
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        email_prefix="publish-guard",
    )
    asset = MediaAsset.objects.create(
        workspace=ws,
        title="Rendered Reel",
        asset_type=MediaAsset.AssetType.VIDEO,
        url="https://res.cloudinary.com/demo/video/upload/reel.mp4",
        mime_type="video/mp4",
        license_name="Owned studio video",
    )
    vp = VideoProject.objects.create(
        workspace=ws,
        title="Partial Photo Reel",
        language="en",
        output_media=asset,
        ffprobe_report={
            "image_diagnostics": [
                {"scene_index": 1, "rendered": True, "status": "rendered", "rights_status": "authorized"},
                {"scene_index": 2, "rendered": False, "status": "missing", "rights_status": "missing"},
            ]
        },
    )
    draft = ContentDraft.objects.create(
        workspace=ws,
        title="Reel Draft",
        post_type=ContentDraft.PostType.REEL,
        language="en",
        status=ContentDraft.Status.APPROVED,
    )
    draft.media_assets.add(asset)
    ig = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id="17841400000000001",
        username="news.isma",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        status=InstagramAccount.Status.CONNECTED,
        can_publish=True,
    )
    ig.set_access_token("EAABsbCS1iHgBA1234567890TESTTOKEN")
    ig.save(update_fields=["encrypted_access_token", "updated_at"])
    sched = ScheduledPost.objects.create(
        workspace=ws,
        draft=draft,
        instagram_account=ig,
        scheduled_for=timezone.now(),
        idempotency_key="idem-exact-img-guard-1",
        status=ContentDraft.Status.SCHEDULED,
    )

    issues, _media_ok = _validate_media_and_image_rights(sched, draft, [asset], is_explicitly_approved=True)
    assert any("missing on 1 rendered scene" in msg for msg in issues)

    # Rights-pending scene also blocks publishing
    vp.ffprobe_report = {
        "image_diagnostics": [
            {"scene_index": 1, "rendered": True, "status": "rendered", "rights_status": "rights_pending"},
        ]
    }
    vp.save(update_fields=["ffprobe_report"])
    issues_rights, _ = _validate_media_and_image_rights(sched, draft, [asset], is_explicitly_approved=True)
    assert any("unresolved image rights" in msg.lower() for msg in issues_rights)
