"""
Comprehensive tests for the news article image extraction, validation,
backfill command, worker context delivery, and auto-publish image/rights guards.

Safe by design: DRY_RUN stays True and ALLOW_LIVE_PUBLISHING stays False.
Run locally with: pytest backend/tests/test_news_image_pipeline.py -v
"""
from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ai_agents.services import (
    _extract_article_page_image_candidates,
    _extract_rss_image_candidates,
    _is_candidate_editorial_image_url,
    classify_image_rights,
    is_aggregator_article_url,
)
from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.news.models import NewsArticle
from apps.publishing.models import ContentDraft
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject, VideoScene
from apps.workspaces.models import Workspace


def _make_workspace(name: str, *, automation_mode: str = Workspace.AutomationMode.APPROVAL, automation_paused: bool = False) -> Workspace:
    owner = User.objects.create_user(
        email=f"img-{name.lower().replace(' ', '-')}-{timezone.now().timestamp()}@example.com",
        password="StrongPassword!123",
    )
    return Workspace.objects.create(
        name=name,
        owner=owner,
        automation_mode=automation_mode,
        automation_paused=automation_paused,
    )

WORKER_TOKEN = "test-worker-token-image-pipeline"


def _make_fake_response(content: bytes = b"", text: str = "", content_type: str = "text/html", url: str = "https://example.com/article", status_code: int = 200):
    resp = SimpleNamespace(
        status_code=status_code,
        content=content or text.encode("utf-8"),
        text=text or content.decode("utf-8", errors="ignore"),
        headers={"Content-Type": content_type},
        url=url,
        close=lambda: None,
    )
    return resp


def test_rss_extracts_media_content_thumbnail_group_enclosure_and_html():
    entry_media_content = {
        "media_content": [
            {"url": "https://cdn.example.com/small.jpg", "type": "image/jpeg", "width": "400"},
            {"url": "https://cdn.example.com/hero-1200.jpg", "type": "image/jpeg", "width": "1200"},
        ]
    }
    cands = _extract_rss_image_candidates(entry_media_content, base_url="https://example.com/news")
    assert cands[0][1] == "https://cdn.example.com/hero-1200.jpg"
    assert cands[0][2] == "rss_media_content"

    entry_media_group = {
        "media_group": [
            {"media_thumbnail": [{"url": "https://cdn.example.com/group-thumb.webp", "width": "960"}]}
        ]
    }
    cands_grp = _extract_rss_image_candidates(entry_media_group, base_url="https://example.com/news")
    assert cands_grp[0][1] == "https://cdn.example.com/group-thumb.webp"
    assert cands_grp[0][2] == "rss_media_thumbnail"

    entry_enclosure = {
        "enclosures": [{"href": "/images/enclosure-photo.png", "type": "image/png", "rel": "enclosure"}]
    }
    cands_enc = _extract_rss_image_candidates(entry_enclosure, base_url="https://example.com/news/story")
    assert cands_enc[0][1] == "https://example.com/images/enclosure-photo.png"
    assert cands_enc[0][2] == "rss_enclosure"

    entry_html = {
        "summary_detail": {
            "value": (
                "&lt;img src=&quot;https://cdn.example.com/pixel.gif&quot; width=&quot;1&quot; height=&quot;1&quot; /&gt;"
                "&lt;img data-src=&quot;https://cdn.example.com/lazy-photo.jpg&quot; width=&quot;800&quot; height=&quot;450&quot; /&gt;"
                "&lt;img srcset=&quot;https://cdn.example.com/s-480.jpg 480w, https://cdn.example.com/s-1280.jpg 1280w&quot; /&gt;"
            )
        }
    }
    cands_html = _extract_rss_image_candidates(entry_html, base_url="https://example.com/news")
    urls = [u for _w, u, _o in cands_html]
    assert "https://cdn.example.com/s-1280.jpg" in urls
    assert "https://cdn.example.com/lazy-photo.jpg" in urls
    assert all("pixel.gif" not in u for u in urls)


def test_html_metadata_extracts_og_twitter_and_schema_news_article():
    html_doc = """
    <html>
      <head>
        <meta property="og:image:secure_url" content="https://img.publisher.org/og-hero.jpg" />
        <meta name="twitter:image" content="https://img.publisher.org/tw-hero.jpg" />
        <link rel="image_src" href="/static/link-hero.webp" />
        <script type="application/ld+json">
          {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": "Test Headline",
            "image": [
              {"@type": "ImageObject", "url": "https://img.publisher.org/schema-1200.jpg", "width": 1200, "height": 675},
              "https://img.publisher.org/schema-fallback.jpg"
            ]
          }
        </script>
      </head>
      <body></body>
    </html>
    """
    cands = _extract_article_page_image_candidates(html_doc, page_url="https://www.publisher.org/news/1")
    origins = [origin for _u, origin in cands]
    urls = [u for u, _origin in cands]
    # Highest declared resolution (Schema.org 1200px) wins over OG metadata without width hints
    assert origins[0] == "schema_news_article"
    assert urls[0] == "https://img.publisher.org/schema-1200.jpg"
    assert "og_image" in origins
    assert "https://img.publisher.org/og-hero.jpg" in urls
    assert "https://img.publisher.org/tw-hero.jpg" in urls
    assert "https://img.publisher.org/schema-1200.jpg" in urls
    assert "https://www.publisher.org/static/link-hero.webp" in urls

    # When og:image declares equal resolution, og:image:secure_url takes editorial priority over schema_news_article
    html_with_og_dims = html_doc.replace(
        '<meta property="og:image:secure_url" content="https://img.publisher.org/og-hero.jpg" />',
        '<meta property="og:image:secure_url" content="https://img.publisher.org/og-hero.jpg" />\n'
        '        <meta property="og:image:width" content="1200" />\n'
        '        <meta property="og:image:height" content="675" />',
    )
    cands_tied = _extract_article_page_image_candidates(html_with_og_dims, page_url="https://www.publisher.org/news/1")
    assert cands_tied[0] == ("https://img.publisher.org/og-hero.jpg", "og_image")


def test_rejects_trackers_logos_http_credentials_and_aggregators():
    assert is_aggregator_article_url("https://news.google.com/rss/articles/CBMi123")
    assert is_aggregator_article_url("https://news.yahoo.com/sample-story.html")
    assert not is_aggregator_article_url("https://www.bbc.co.uk/news/articles/xyz")

    blocked = [
        "http://cdn.example.com/photo.jpg",
        "https://user:pass@cdn.example.com/photo.jpg",
        "https://cdn.example.com/1x1.png",
        "https://cdn.example.com/tracking-pixel.jpg",
        "https://cdn.example.com/doubleclick.net/ad.jpg",
        "https://cdn.example.com/site-logo.png",
        "https://cdn.example.com/logo.png",
        "https://cdn.example.com/favicon.ico",
        "https://lh3.googleusercontent.com/J6_coFB_google_news_logo.png",
    ]
    for bad in blocked:
        assert not _is_candidate_editorial_image_url(bad), f"Expected blocked URL: {bad}"

    assert _is_candidate_editorial_image_url("https://ichef.bbci.co.uk/news/1200/cpsprodpb/photo.jpg")


def test_classify_image_rights_never_invents_authorization():
    assert classify_image_rights("Open Graph (BBC) — verify editorial rights") == "rights_pending"
    assert classify_image_rights("RSS feed (Reuters) — verify editorial rights") == "rights_pending"
    assert classify_image_rights("") == "rights_pending"
    assert classify_image_rights("CC-BY 4.0 — Wikimedia Commons") == "authorized"
    assert classify_image_rights("Owned studio photograph") == "authorized"


@pytest.mark.django_db
def test_backfill_news_images_dry_run_limit_and_article_id():
    ws = _make_workspace("Image Test WS", automation_mode=Workspace.AutomationMode.APPROVAL)
    src = NewsSource.objects.create(
        workspace=ws,
        name="Example Publisher",
        url="https://www.publisher.org/rss.xml",
        category="technology",
        region="India",
        language="en",
    )
    art_bbc = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Direct Publisher Story",
        canonical_url="https://www.publisher.org/news/direct-1",
        content_hash="hash-direct-1",
        publisher_name="Example Publisher",
        category="technology",
        language="en",
        published_at=timezone.now(),
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
    )
    art_agg = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Aggregator Wrapper Story",
        canonical_url="https://news.google.com/rss/articles/CBMiTestWrapper",
        content_hash="hash-agg-1",
        publisher_name="Google News India",
        category="india",
        language="en",
        published_at=timezone.now(),
        editorial_status=NewsArticle.EditorialStatus.PENDING,
    )

    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
      <channel>
        <item>
          <title>Direct Publisher Story</title>
          <link>https://www.publisher.org/news/direct-1</link>
          <media:content url="https://img.publisher.org/hero.jpg" type="image/jpeg" width="1200" />
        </item>
      </channel>
    </rss>"""

    def fake_safe_get(url, **kwargs):
        if "rss.xml" in url:
            return _make_fake_response(content=rss_xml, content_type="application/rss+xml", url=url)
        return _make_fake_response(text="<html></html>", content_type="text/html", url=url)

    def fake_validate(url, **kwargs):
        return (
            True,
            {
                "final_url": url,
                "format": "jpeg",
                "content_type": "image/jpeg",
                "size_bytes": 55_000,
                "width": 1200,
                "height": 675,
            },
            b"\xff\xd8\xff" + b"0" * 1024,
            "",
        )

    out_dry = io.StringIO()
    with (
        patch("apps.news.management.commands.backfill_news_images.safe_http_get", side_effect=fake_safe_get),
        patch("apps.ai_agents.services.validate_and_inspect_remote_image", side_effect=fake_validate),
    ):
        call_command("backfill_news_images", "--dry-run", "--workspace-id", str(ws.id), stdout=out_dry)

    art_bbc.refresh_from_db()
    assert art_bbc.image_url == ""
    assert "would_update=1" in out_dry.getvalue()
    assert "restricted=1" in out_dry.getvalue()

    out_live = io.StringIO()
    with (
        patch("apps.news.management.commands.backfill_news_images.safe_http_get", side_effect=fake_safe_get),
        patch("apps.ai_agents.services.validate_and_inspect_remote_image", side_effect=fake_validate),
    ):
        call_command("backfill_news_images", "--article-id", str(art_bbc.id), "--limit", "1", stdout=out_live)

    art_bbc.refresh_from_db()
    art_agg.refresh_from_db()
    assert art_bbc.image_url == "https://img.publisher.org/hero.jpg"
    assert art_bbc.editorial_status == NewsArticle.EditorialStatus.APPROVED
    assert art_bbc.verification_status == NewsArticle.VerificationStatus.APPROVED
    assert art_agg.image_url == ""
    assert NewsArticle.objects.filter(workspace=ws).count() == 2


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN, DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
def test_worker_context_delivers_article_image_and_rights_and_blocks_auto_publish():
    ws = _make_workspace(
        "Auto Guard WS",
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        automation_paused=False,
    )
    art = NewsArticle.objects.create(
        workspace=ws,
        title="Verified Photo Story",
        canonical_url="https://www.publisher.org/news/photo-story",
        content_hash="hash-photo-story",
        publisher_name="Publisher",
        category="technology",
        language="en",
        image_url="https://img.publisher.org/story.jpg",
        image_license="Open Graph (Publisher) — verify editorial rights",
        published_at=timezone.now(),
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
    )
    vp = VideoProject.objects.create(
        workspace=ws,
        title="Test Reel",
        language="en",
        template_id="modern_news",
        design_settings={"text_only_approved": False},
    )
    vp.source_articles.add(art)
    VideoScene.objects.create(
        project=vp,
        order_index=1,
        headline="Scene 1",
        narration_text="Narration text.",
        duration_seconds=5.0,
    )
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        payload={"video_project_id": str(vp.id), "article_ids": [str(art.id)], "dry_run": False, "schedule": True},
        idempotency_key=f"render-img-test-{vp.id}",
        run_after=timezone.now(),
    )

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")

    ctx_resp = client.get(f"/api/v1/automation/internal/jobs/{job.id}/context/")
    assert ctx_resp.status_code == 200, ctx_resp.data
    assert ctx_resp.data["scenes"][0]["image_url"] == "https://img.publisher.org/story.jpg"
    assert ctx_resp.data["scenes"][0]["image_rights_status"] == "rights_pending"
    assert ctx_resp.data["video_project"]["text_only_approved"] is False

    # Because rights_pending and DRY_RUN env enforced, draft must never auto-schedule.
    draft_resp = client.post(
        f"/api/v1/automation/internal/jobs/{job.id}/create-draft/",
        {
            "title": "Test Reel Draft",
            "post_type": "reel",
            "language": "en",
            "caption": "Caption",
            "article_ids": [str(art.id)],
            "dry_run": False,
            "schedule": True,
            "ffprobe_report": {
                "image_diagnostics": [
                    {
                        "scene_index": 1,
                        "status": "rendered",
                        "rendered": True,
                        "rights_status": "rights_pending",
                    }
                ]
            },
        },
        format="json",
    )
    assert draft_resp.status_code == 201, draft_resp.data
    assert draft_resp.data["scheduled_post_id"] is None
    assert draft_resp.data["dry_run"] is True
    assert "Automatic publishing blocked" in draft_resp.data["auto_publish_blocked_reason"]
    assert ContentDraft.objects.get(id=draft_resp.data["draft_id"]).status == ContentDraft.Status.DRAFT
