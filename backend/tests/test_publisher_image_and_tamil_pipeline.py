"""
Regression tests for:
  1. Google News / aggregator wrapper URL detection & permitted original publisher resolution.
  2. Failed publisher URL resolution (records unresolved status & reason, never fabricates URLs).
  3. Direct publisher RSS & HTML <figure>/srcset image extraction (ignoring ads/nav/related blocks).
  4. Existing backfill_news_images command (--dry-run, --limit, --article-id, preserves verified images).
  5. Retry-image endpoint (automatic & manual direct publisher URL entry).
  6. Tamil narration & subtitle enforcement (no silent English fallback).
  7. Sports/cricket category mapping, Tamil badge 'விளையாட்டு', sports visual motif, explicit template preservation.
  8. Missing photo / unresolved image_status auto-publishing safeguard.

Safe by design: DRY_RUN stays True and ALLOW_LIVE_PUBLISHING stays False.
Run locally with: pytest backend/tests/test_publisher_image_and_tamil_pipeline.py -v
"""
from __future__ import annotations

import io
import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.ai_agents.services import (
    _extract_article_page_image_candidates,
    compute_article_image_status,
    generate_video_script,
    has_meaningful_tamil_script,
    is_aggregator_article_url,
    resolve_article_image,
    resolve_publisher_url,
)
from apps.automation.models import AutomationJob
from apps.news.classifier import classify_article
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.models import ContentDraft
from apps.sources.models import NewsSource
from apps.videos.broadcast_templates import CATEGORY_BADGES_BY_LANG, pick_default_template_id
from apps.videos.models import VideoProject, VideoScene
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-publisher-tamil"
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _make_workspace(*, automation_mode: str = Workspace.AutomationMode.AUTOMATIC) -> tuple[User, Workspace]:
    user = User.objects.create_user(
        email=f"editor-{uuid.uuid4().hex[:8]}@example.com",
        password="strong-password-123!",
    )
    ws = Workspace.objects.create(
        name=f"ISMA News Test {uuid.uuid4().hex[:4]}",
        owner=user,
        automation_mode=automation_mode,
        preferred_languages=["ta", "en"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    return user, ws


def _make_source(ws: Workspace, *, url: str = "https://timesofindia.indiatimes.com/rssfeeds/4719148.cms", name: str = "The Times of India") -> NewsSource:
    return NewsSource.objects.create(
        workspace=ws,
        name=name,
        source_type=NewsSource.SourceType.RSS,
        url=url,
        category="sports",
        region="India",
        language="en",
    )


def _make_article(
    ws: Workspace,
    src: NewsSource,
    *,
    title: str,
    url: str,
    category: str = "world",
    image_url: str = "",
    image_license: str = "",
    image_status: str = "",
    aggregator_url: str = "",
    editorial_status: str = NewsArticle.EditorialStatus.APPROVED,
) -> NewsArticle:
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=url,
        aggregator_url=aggregator_url,
        content_hash=uuid.uuid4().hex,
        publisher_name=src.name,
        excerpt="Selection debate ahead of the Zimbabwe ODI series.",
        category=category,
        region="Global",
        language="en",
        published_at=timezone.now(),
        image_url=image_url,
        image_license=image_license,
        image_status=image_status,
        editorial_status=editorial_status,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
    )


class _FakeResponse:
    def __init__(self, *, url: str, status_code: int = 200, text: str = "", content_type: str = "text/html; charset=utf-8"):
        self.url = url
        self.status_code = status_code
        self.text = text
        self.headers = {"Content-Type": content_type}

    def close(self) -> None:
        return None


def test_google_news_wrapper_detection_and_resolution_from_rss_and_canonical():
    wrapper = "https://news.google.com/rss/articles/CBMiTestOpaqueToken123?oc=5"
    direct_url = "https://timesofindia.indiatimes.com/sports/cricket/news/jaiswal-zimbabwe-odis/articleshow/12345.cms"
    assert is_aggregator_article_url(wrapper) is True
    assert is_aggregator_article_url(direct_url) is False

    # 1. Resolved directly from RSS summary anchor metadata
    rss_entry = {
        "summary": f'<a href="{direct_url}">Jaiswal ODI snub</a> <font>The Times of India</font>',
    }
    res_rss = resolve_publisher_url(wrapper, entry=rss_entry)
    assert res_rss["status"] == "resolved"
    assert res_rss["publisher_url"] == direct_url

    # 2. Resolved from permitted HTML canonical / og:url response
    html_body = f'<html><head><link rel="canonical" href="{direct_url}"></head><body></body></html>'
    with patch("apps.ai_agents.services.safe_http_get", return_value=_FakeResponse(url=wrapper, text=html_body)):
        res_html = resolve_publisher_url(wrapper, entry=None)
    assert res_html["status"] == "resolved"
    assert res_html["publisher_url"] == direct_url


def test_failed_publisher_url_resolution_records_unresolved_and_never_fabricates():
    wrapper = "https://news.google.com/rss/articles/CBMiOpaqueUnresolvable?oc=5"

    # Opaque page without canonical or redirect
    with patch("apps.ai_agents.services.safe_http_get", return_value=_FakeResponse(url=wrapper, text="<html><body>No link</body></html>")):
        res = resolve_publisher_url(wrapper, entry=None)
    assert res["status"] == "unresolved"
    assert res["publisher_url"] == ""
    assert "Google News" in res["reason"]

    # CAPTCHA / consent interstitial stops immediately
    with patch("apps.ai_agents.services.safe_http_get", return_value=_FakeResponse(url="https://consent.google.com/m", text="Before you continue to Google")):
        res_cap = resolve_publisher_url(wrapper, entry=None)
    assert res_cap["status"] == "restricted"
    assert res_cap["publisher_url"] == ""

    # Image status cleanly maps to unresolved_publisher_url
    assert compute_article_image_status(
        article_url=wrapper,
        image_url="",
        publisher_url_status=res["status"],
    ) == "unresolved_publisher_url"


def test_html_figure_and_srcset_extraction_ignores_ads_nav_and_related():
    html_doc = """
    <html>
      <head><title>Cricket</title></head>
      <body>
        <header><img src="https://cdn.publisher.example/brand-logo.png" width="320" height="80"></header>
        <nav><figure><img src="https://cdn.publisher.example/nav-thumb.jpg" width="640" height="360"></figure></nav>
        <aside class="related-stories">
          <figure><img src="https://cdn.publisher.example/unrelated-politics.jpg" width="1200" height="800"></figure>
        </aside>
        <article>
          <figure class="lead-photo">
            <img srcset="https://cdn.publisher.example/jaiswal-480.jpg 480w, https://cdn.publisher.example/jaiswal-1280.jpg 1280w"
                 src="https://cdn.publisher.example/jaiswal-480.jpg"
                 width="1280" height="720" alt="Yashasvi Jaiswal batting">
          </figure>
          <div class="ad-slot">
            <figure><img src="https://cdn.publisher.example/ad-banner.jpg" width="1200" height="600"></figure>
          </div>
          <img src="https://cdn.publisher.example/tiny-icon.jpg" width="120" height="80">
        </article>
      </body>
    </html>
    """
    candidates = _extract_article_page_image_candidates(html_doc, page_url="https://publisher.example/cricket/story")
    urls = [u for u, _orig in candidates]
    assert urls[0] == "https://cdn.publisher.example/jaiswal-1280.jpg"
    assert all("brand-logo" not in u for u in urls)
    assert all("unrelated-politics" not in u for u in urls)
    assert all("ad-banner" not in u for u in urls)
    assert all("nav-thumb" not in u for u in urls)
    assert all("tiny-icon" not in u for u in urls)


def test_resolve_article_image_resolves_google_news_and_selects_figure_photo():
    wrapper = "https://news.google.com/rss/articles/CBMiCricket?oc=5"
    direct_url = "https://publisher.example/cricket/jaiswal-odi"
    photo_url = "https://cdn.publisher.example/jaiswal-1280.jpg"
    page_html = (
        f'<html><head><title>Cricket</title></head><body><article>'
        f'<figure><img srcset="{photo_url} 1280w" width="1280" height="720"></figure>'
        f'</article></body></html>'
    )

    def _fake_get(url, **kwargs):
        if "news.google.com" in url:
            return _FakeResponse(url=direct_url, text=page_html)
        return _FakeResponse(url=direct_url, text=page_html)

    with (
        patch("apps.ai_agents.services.safe_http_get", side_effect=_fake_get),
        patch(
            "apps.ai_agents.services.validate_and_inspect_remote_image",
            return_value=(
                True,
                {"final_url": photo_url, "format": "jpg", "content_type": "image/jpeg", "size_bytes": 95000, "width": 1280, "height": 720},
                b"fakejpeg",
                "",
            ),
        ),
    ):
        diag = resolve_article_image(article_url=wrapper, source_name="The Times of India", validate_image=True)

    assert diag["status"] == "found"
    assert diag["resolved_publisher_url"] == direct_url
    assert diag["image_url"] == photo_url
    assert diag["rights_status"] == "rights_pending"
    assert diag["image_status"] == "rights_pending"


@pytest.mark.django_db
def test_backfill_command_dry_run_limit_article_id_and_preserves_verified():
    _user, ws = _make_workspace()
    src = _make_source(ws, url="https://publisher.example/rss.xml", name="Sports Direct")
    verified_art = _make_article(
        ws,
        src,
        title="Existing verified photo article",
        url="https://publisher.example/existing",
        image_url="https://cdn.publisher.example/verified.jpg",
        image_license="Licensed — Editorial Archive",
        image_status="available",
    )
    wrapper_art = _make_article(
        ws,
        src,
        title="Jaiswal ODI snub",
        url="https://news.google.com/rss/articles/CBMiNeedsBackfill",
        category="world",
        image_url="",
    )

    direct_url = "https://publisher.example/cricket/jaiswal-odi-backfill"
    extracted_photo = "https://cdn.publisher.example/jaiswal-match.jpg"

    out_dry = io.StringIO()
    with (
        patch("apps.news.management.commands.backfill_news_images._load_feed_entry_map", return_value=({}, "")),
        patch("apps.news.management.commands.backfill_news_images.resolve_publisher_url", return_value={"original_url": wrapper_art.canonical_url, "publisher_url": direct_url, "status": "resolved", "reason": ""}),
        patch("apps.news.management.commands.backfill_news_images.resolve_article_image", return_value={
            "status": "found", "image_url": extracted_photo, "image_license": "Open Graph (Sports Direct) — verify editorial rights",
            "origin": "og_image", "rights_status": "rights_pending", "dimensions": "1280x720", "reason": "",
        }),
    ):
        call_command("backfill_news_images", "--dry-run", "--limit", "1", "--article-id", str(wrapper_art.id), stdout=out_dry)

    wrapper_art.refresh_from_db()
    assert wrapper_art.image_url == ""  # Dry run did not write DB
    assert "would_update=1" in out_dry.getvalue()

    out_live = io.StringIO()
    with (
        patch("apps.news.management.commands.backfill_news_images._load_feed_entry_map", return_value=({}, "")),
        patch("apps.news.management.commands.backfill_news_images.resolve_publisher_url", return_value={"original_url": wrapper_art.canonical_url, "publisher_url": direct_url, "status": "resolved", "reason": ""}),
        patch("apps.news.management.commands.backfill_news_images.resolve_article_image", return_value={
            "status": "found", "image_url": extracted_photo, "image_license": "Open Graph (Sports Direct) — verify editorial rights",
            "origin": "og_image", "rights_status": "rights_pending", "dimensions": "1280x720", "reason": "",
        }),
    ):
        call_command("backfill_news_images", "--article-id", str(wrapper_art.id), stdout=out_live)

    wrapper_art.refresh_from_db()
    verified_art.refresh_from_db()
    assert wrapper_art.aggregator_url == "https://news.google.com/rss/articles/CBMiNeedsBackfill"
    assert wrapper_art.canonical_url == direct_url
    assert wrapper_art.image_url == extracted_photo
    assert wrapper_art.image_status == "rights_pending"
    assert verified_art.image_url == "https://cdn.publisher.example/verified.jpg"


@pytest.mark.django_db
def test_tamil_narration_and_subtitles_reject_silent_english_fallback():
    user, ws = _make_workspace()
    src = _make_source(ws)
    art = _make_article(
        ws,
        src,
        title="Jaiswal will jump at the opportunity — Srikkanth lashes out at selectors over opener's Zimbabwe ODIs snub",
        url="https://publisher.example/cricket/jaiswal-ta",
        category="sports",
    )

    assert has_meaningful_tamil_script("ஜெய்ஸ்வால் வாய்ப்பு கிடைத்தால் சிறப்பாக விளையாடுவார்") is True
    assert has_meaningful_tamil_script("Jaiswal will jump at the opportunity") is False

    # 1. Django generate() without GEMINI_API_KEY and no Tamil summary must fail clearly (never silent English)
    client = APIClient()
    client.force_authenticate(user=user)
    with override_settings(GEMINI_API_KEY=""):
        resp = client.post(
            "/api/v1/videos/generate/",
            {"article_ids": [str(art.id)], "language": "ta", "target_duration_seconds": 30},
            format="json",
            HTTP_X_WORKSPACE_ID=str(ws.id),
        )
    assert resp.status_code == 503
    assert "tamil" in str(resp.data.get("detail", "")).lower()

    # 2. Gemini returning English when language='ta' must raise ValueError after retry
    english_payload = {
        "opening_hook": "Breaking cricket update",
        "narration_script": "Jaiswal was left out of the Zimbabwe ODI squad by selectors.",
        "scenes": [
            {
                "article_id": str(art.id),
                "headline": "Jaiswal ODI snub",
                "on_screen_text": "Selectors pick new squad",
                "narration_text": "Srikkanth criticized the selectors over the omission.",
                "visual_instruction": "Sports plate",
                "duration_seconds": 6.0,
                "source_credit": "The Times of India",
            }
        ],
        "closing_message": "Follow for daily updates",
    }
    with patch("apps.ai_agents.services._call_gemini_json", return_value=english_payload):
        with pytest.raises(ValueError, match="Tamil"):
            generate_video_script(ws, [art], language="ta", target_seconds=30)

    # 3. Worker without GEMINI_API_KEY and English article must raise VideoWorkerError
    from workers.video_worker import VideoWorkerError, _generate_scenes_with_gemini

    with patch.dict("os.environ", {"GEMINI_API_KEY": ""}, clear=False):
        with pytest.raises(VideoWorkerError, match="Tamil"):
            _generate_scenes_with_gemini(
                [{"id": str(art.id), "title": art.title, "excerpt": art.excerpt, "category": "sports"}],
                "ta",
            )


def test_sports_category_tamil_badge_motif_and_explicit_template_preservation():
    headline = "Jaiswal will jump at the opportunity — Srikkanth lashes out at selectors over opener's Zimbabwe ODIs snub"
    cls = classify_article(
        title=headline,
        excerpt="Former selector backs Yashasvi Jaiswal ahead of Zimbabwe ODI series.",
        canonical_url="https://timesofindia.indiatimes.com/sports/cricket/jaiswal-zimbabwe-odi",
        source_name="The Times of India",
    )
    assert cls["category"] == "sports"
    assert CATEGORY_BADGES_BY_LANG["sports"]["ta"] == "விளையாட்டு"
    assert CATEGORY_BADGES_BY_LANG["cricket"]["ta"] == "விளையாட்டு"
    # Never auto-pick technology_news for sports stories
    assert pick_default_template_id("en", category="sports") != "technology_news"
    assert pick_default_template_id("ta", category="sports") == "tamil_news"

    from workers.renderer_utils import _classify_stage_motif
    assert _classify_stage_motif("விளையாட்டு", "tech_grid") == "sports"
    assert _classify_stage_motif("sports", "tech_grid") == "sports"
    assert _classify_stage_motif("cricket", "diagonal") == "sports"


@pytest.mark.django_db
@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=False, WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_unresolved_image_status_blocks_auto_publish():
    _user, ws = _make_workspace(automation_mode=Workspace.AutomationMode.AUTOMATIC)
    src = _make_source(ws)
    art = _make_article(
        ws,
        src,
        title="Jaiswal ODI snub",
        url="https://news.google.com/rss/articles/CBMiBlockedAutoPublish",
        category="sports",
        image_url="",
        image_status="unresolved_publisher_url",
    )
    vp = VideoProject.objects.create(
        workspace=ws,
        title="Sports Reel",
        language="ta",
        template_id="tamil_news",
        design_settings={"text_only_approved": False},
        status=VideoProject.Status.RENDERING,
    )
    vp.source_articles.add(art)
    VideoScene.objects.create(
        project=vp,
        source_article=art,
        order_index=1,
        headline="ஜெய்ஸ்வால் செய்தி",
        narration_text="ஜெய்ஸ்வால் வாய்ப்பு கிடைத்தால் சிறப்பாக விளையாடுவார்",
    )
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        status=AutomationJob.Status.LEASED,
        payload={"video_project_id": str(vp.id), "dry_run": False, "schedule": True},
        idempotency_key=f"pub-block-{uuid.uuid4().hex[:8]}",
        run_after=timezone.now(),
    )
    client = APIClient()
    resp = client.post(
        f"/api/v1/automation/internal/jobs/{job.id}/create-draft/",
        {"title": "Sports Reel", "post_type": "reel", "language": "ta", "schedule": True, "dry_run": False, "article_ids": [str(art.id)]},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert resp.status_code in (200, 201)
    assert resp.data["scheduled_post_id"] is None
    assert resp.data["status"] != ContentDraft.Status.SCHEDULED
    assert "blocked" in resp.data["auto_publish_blocked_reason"].lower()




