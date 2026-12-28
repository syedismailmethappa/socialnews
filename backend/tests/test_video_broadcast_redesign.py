import sys
from pathlib import Path
import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.automation.models import AutomationJob
from apps.news.models import NewsArticle, NewsSource, NewsSummary
from apps.templates.models import ContentTemplate
from apps.videos.broadcast_templates import (
    BROADCAST_TEMPLATES,
    BROADCAST_V2_TEMPLATE_IDS,
    LEGACY_TEMPLATE_IDS,
    sanitize_design_settings,
)
from apps.videos.models import VideoProject
from apps.workspaces.models import Workspace, WorkspaceMember

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "workers") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "workers"))

User = get_user_model()
WORKER_TOKEN = "test-worker-token-broadcast"


def _make_auth_ws(email: str, name: str):
    user = User.objects.create_user(email=email, password="StrongPassword!123", full_name="Editor")
    ws = Workspace.objects.create(name=name, owner=user, automation_mode=Workspace.AutomationMode.APPROVAL)
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))
    return user, ws, client


def _make_approved_article(ws: Workspace, *, title: str, lang: str = "en", category: str = "technology", image_url: str = "https://example.com/photo.jpg"):
    src = NewsSource.objects.create(
        workspace=ws,
        name="Tech Wire",
        source_type="rss",
        url=f"https://example.com/rss-{abs(hash(title))}",
        category=category,
        region="Global",
        language=lang,
    )
    if lang == "ta":
        summary_text = "ஒளிபரப்பு காணொளி சோதனைக்காக சரிபார்க்கப்பட்ட சுருக்கமான தமிழ் செய்தி விவரம்."
        facts = ["முக்கிய சரிபார்க்கப்பட்ட தகவல் ஒன்று.", "முக்கிய சரிபார்க்கப்பட்ட தகவல் இரண்டு."]
        excerpt_text = summary_text
    else:
        summary_text = "Verified concise summary for broadcast video testing."
        facts = ["Key fact one.", "Key fact two."]
        excerpt_text = "Verified article excerpt for broadcast Reel testing."
    art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=f"https://example.com/art/{abs(hash(title))}",
        content_hash=f"h-{abs(hash(title))}",
        publisher_name="Tech Wire",
        excerpt=excerpt_text,
        category=category,
        region="Global",
        language=lang,
        image_url=image_url,
        image_license="Editorial CC-BY",
        published_at=timezone.now(),
        verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
    )
    NewsSummary.objects.create(
        article=art,
        language=lang,
        headline=title,
        summary=summary_text,
        key_facts=facts,
    )
    return art


def test_sanitize_design_settings_clamps_and_blocks_unsafe_urls():
    cleaned = sanitize_design_settings({
        "primary_color": "#0b1933",
        "accent_color": "not-a-color",
        "headline_font_size": 999,
        "subtitle_font_size": 10,
        "narration_speed": 4.0,
        "background_music_volume": 0.95,
        "background_music_url": "http://insecure.example.com/song.mp3",
        "background_image_url": "https://cdn.example.com/photo.jpg",
        "transition_style": "spin_wildly",
        "subtitle_position": "middle_safe",
        "scene_image_overrides": {
            "s1": "https://cdn.example.com/scene1.jpg",
            "s2": "javascript:alert(1)",
        },
    })
    assert cleaned["primary_color"] == "#0B1933"
    assert "accent_color" not in cleaned
    assert cleaned["headline_font_size"] == 76
    assert cleaned["subtitle_font_size"] == 38
    assert cleaned["narration_speed"] == 1.25
    assert cleaned["background_music_volume"] == 0.30
    assert "background_music_url" not in cleaned
    assert cleaned["background_image_url"] == "https://cdn.example.com/photo.jpg"
    assert "transition_style" not in cleaned
    assert cleaned["subtitle_position"] == "middle_safe"
    assert cleaned["scene_image_overrides"] == {"s1": "https://cdn.example.com/scene1.jpg"}


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_templates_endpoint_design_persistence_and_worker_context():
    _, ws, client = _make_auth_ws("broadcast@newspilot.test", "Broadcast WS")
    art = _make_approved_article(
        ws,
        title="AI chip efficiency breakthrough announced",
        lang="en",
        category="technology",
        image_url="https://cdn.example.com/chip.jpg",
    )

    tpl_resp = client.get("/api/v1/videos/templates/")
    assert tpl_resp.status_code == 200
    tpl_ids = {t["id"] for t in tpl_resp.json()["results"]}
    expected_legacy = set(LEGACY_TEMPLATE_IDS)
    expected_v2 = set(BROADCAST_V2_TEMPLATE_IDS)
    assert len(expected_legacy) == 6
    assert len(expected_v2) == 6
    assert expected_legacy.issubset(tpl_ids)
    assert expected_v2.issubset(tpl_ids)
    assert tpl_ids == expected_legacy | expected_v2

    gen_resp = client.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(art.id)], "language": "en", "video_type": "single"},
        format="json",
    )
    assert gen_resp.status_code == 201
    data = gen_resp.json()
    assert data["template_id"] == "technology_news"
    assert data["available_article_images"][0]["url"] == "https://cdn.example.com/chip.jpg"
    project_id = data["id"]

    patch_resp = client.patch(
        f"/api/v1/videos/{project_id}/",
        {
            "template_id": "breaking_news",
            "design_settings": {
                "accent_color": "#DC2626",
                "headline_font_size": 72,
                "subtitle_font_size": 48,
                "subtitle_position": "lower_safe",
                "transition_style": "slide",
                "narration_speed": 1.05,
                "background_music_volume": 0.08,
                "include_closing_card": True,
            },
        },
        format="json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["template_id"] == "breaking_news"
    assert patch_resp.json()["design_settings"]["subtitle_position"] == "lower_safe"
    assert patch_resp.json()["design_settings"]["transition_style"] == "slide"

    # Render and verify worker context carries template_id, design_settings, and article image URL
    render_resp = client.post(f"/api/v1/videos/{project_id}/render/", {"dry_run": True}, format="json")
    assert render_resp.status_code == 202
    job_id = render_resp.json()["job_id"]

    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    ctx_resp = worker.get(f"/api/v1/automation/internal/jobs/{job_id}/context/")
    assert ctx_resp.status_code == 200
    ctx = ctx_resp.json()
    assert ctx["video_project"]["template_id"] == "breaking_news"
    assert ctx["video_project"]["broadcast_template"]["id"] == "breaking_news"
    assert ctx["broadcast_template"]["id"] == "breaking_news"
    assert ctx["template"] == {}
    assert ctx["video_project"]["design_settings"]["headline_font_size"] == 72
    assert ctx["scenes"][0]["image_url"] == "https://cdn.example.com/chip.jpg"
    assert ctx["scenes"][0]["id"]


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
@pytest.mark.parametrize(
    "template_id",
    [
        *LEGACY_TEMPLATE_IDS,
        *BROADCAST_V2_TEMPLATE_IDS,
    ],
)
def test_worker_context_resolves_all_broadcast_template_ids(template_id: str):
    _, ws, client = _make_auth_ws(f"{template_id}@newspilot.test", f"WS {template_id}")
    lang = "ta" if (template_id == "tamil_news" or template_id.startswith("ismanews_")) else "en"
    art_title = "தமிழ் செய்தி ஒளிபரப்பு தலைப்பு" if lang == "ta" else f"Headline for {template_id}"
    art = _make_approved_article(ws, title=art_title, lang=lang)
    gen_resp = client.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(art.id)], "language": lang, "template_id": template_id},
        format="json",
    )
    assert gen_resp.status_code == 201
    project_id = gen_resp.json()["id"]

    render_resp = client.post(f"/api/v1/videos/{project_id}/render/", {"dry_run": True}, format="json")
    assert render_resp.status_code == 202
    job_id = render_resp.json()["job_id"]

    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    ctx_resp = worker.get(f"/api/v1/automation/internal/jobs/{job_id}/context/")
    assert ctx_resp.status_code == 200
    ctx = ctx_resp.json()
    assert ctx["broadcast_template"]["id"] == template_id
    assert ctx["video_project"]["template_id"] == template_id
    assert ctx["video_project"]["broadcast_template"]["id"] == template_id
    assert ctx["template"] == {}


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_worker_context_valid_uuid_invalid_uuid_missing_and_cross_workspace_isolation():
    _, ws_a, client_a = _make_auth_ws("wsa@newspilot.test", "Workspace A")
    _, ws_b, _ = _make_auth_ws("wsb@newspilot.test", "Workspace B")
    art_a = _make_approved_article(ws_a, title="Workspace A Story", lang="en", category="business")

    tpl_a = ContentTemplate.objects.create(
        workspace=ws_a,
        name="WS A Private Card",
        format=ContentTemplate.Format.PORTRAIT,
        canvas_json={"accentColor": "#10B981"},
    )
    tpl_b = ContentTemplate.objects.create(
        workspace=ws_b,
        name="WS B Private Card",
        format=ContentTemplate.Format.PORTRAIT,
        canvas_json={"accentColor": "#F43F5E"},
    )
    preset = ContentTemplate.objects.create(
        workspace=None,
        name="Shared System Preset",
        is_system_preset=True,
        format=ContentTemplate.Format.PORTRAIT,
        canvas_json={"accentColor": "#3B82F6"},
    )

    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")

    # 1. Valid same-workspace ContentTemplate UUID (backward compatible image job)
    job_own = AutomationJob.objects.create(
        workspace=ws_a,
        job_type=AutomationJob.JobType.RENDER_IMAGE,
        payload={"template_id": str(tpl_a.id), "article_ids": [str(art_a.id)]},
        idempotency_key="ctx-own-uuid",
        run_after=timezone.now(),
    )
    r_own = worker.get(f"/api/v1/automation/internal/jobs/{job_own.id}/context/")
    assert r_own.status_code == 200
    assert r_own.json()["template"]["id"] == str(tpl_a.id)
    assert r_own.json()["template"]["name"] == "WS A Private Card"

    # 2. Valid system preset UUID
    job_preset = AutomationJob.objects.create(
        workspace=ws_a,
        job_type=AutomationJob.JobType.RENDER_IMAGE,
        payload={"template_id": str(preset.id), "article_ids": [str(art_a.id)]},
        idempotency_key="ctx-preset-uuid",
        run_after=timezone.now(),
    )
    r_preset = worker.get(f"/api/v1/automation/internal/jobs/{job_preset.id}/context/")
    assert r_preset.status_code == 200
    assert r_preset.json()["template"]["id"] == str(preset.id)

    # 3. Cross-workspace ContentTemplate UUID MUST NOT leak Workspace B template
    job_cross = AutomationJob.objects.create(
        workspace=ws_a,
        job_type=AutomationJob.JobType.RENDER_IMAGE,
        payload={"template_id": str(tpl_b.id), "article_ids": [str(art_a.id)]},
        idempotency_key="ctx-cross-ws-uuid",
        run_after=timezone.now(),
    )
    r_cross = worker.get(f"/api/v1/automation/internal/jobs/{job_cross.id}/context/")
    assert r_cross.status_code == 200
    assert r_cross.json()["template"] == {}

    # 4. Malformed / unknown template_id and malformed video_project_id/article_ids never return 500
    for idx, bad_tpl in enumerate(["not-a-valid-uuid", "unknown_broadcast_slug", "", None]):
        payload = {"template_id": bad_tpl, "video_project_id": "bad-vp-uuid", "article_ids": ["bad-art-uuid"]}
        job_bad = AutomationJob.objects.create(
            workspace=ws_a,
            job_type=AutomationJob.JobType.RENDER_VIDEO,
            payload=payload,
            idempotency_key=f"ctx-bad-{idx}",
            run_after=timezone.now(),
        )
        r_bad = worker.get(f"/api/v1/automation/internal/jobs/{job_bad.id}/context/")
        assert r_bad.status_code == 200
        body = r_bad.json()
        assert body["template"] == {}
        assert body["broadcast_template"]["id"] in {t["id"] for t in BROADCAST_TEMPLATES}

    # 5. Template generation endpoint ignores non-UUID template_id instead of raising 500
    gen_bad_art = client_a.post(
        "/api/v1/templates/generate/",
        {"article_id": "not-a-uuid", "template_id": "breaking_news"},
        format="json",
    )
    assert gen_bad_art.status_code == 404


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_failed_reel_project_can_be_retried_without_recreating():
    _, ws, client = _make_auth_ws("retry@newspilot.test", "Retry WS")
    art = _make_approved_article(ws, title="Retryable Reel Headline", lang="en", category="breaking")
    gen_resp = client.post(
        "/api/v1/videos/generate/",
        {
            "article_ids": [str(art.id)],
            "language": "en",
            "template_id": "breaking_news",
            "design_settings": {"headline_font_size": 70, "transition_style": "slide"},
        },
        format="json",
    )
    assert gen_resp.status_code == 201
    project_id = gen_resp.json()["id"]

    # Simulate a previously failed render caused by the old UUID ValidationError
    VideoProject.objects.filter(id=project_id).update(
        status=VideoProject.Status.FAILED,
        error_message="['“breaking_news” is not a valid UUID.']",
        progress_percent=10,
    )

    retry_resp = client.post(f"/api/v1/videos/{project_id}/retry/", {"dry_run": True}, format="json")
    assert retry_resp.status_code == 202
    assert retry_resp.json()["project_status"] == VideoProject.Status.QUEUED
    assert VideoProject.objects.filter(workspace=ws).count() == 1

    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    ctx_resp = worker.get(f"/api/v1/automation/internal/jobs/{retry_resp.json()['job_id']}/context/")
    assert ctx_resp.status_code == 200
    ctx = ctx_resp.json()
    assert ctx["video_project"]["id"] == project_id
    assert ctx["video_project"]["template_id"] == "breaking_news"
    assert ctx["broadcast_template"]["id"] == "breaking_news"
    assert ctx["video_project"]["design_settings"]["headline_font_size"] == 70
    assert ctx["video_project"]["design_settings"]["transition_style"] == "slide"


def test_extract_rss_image_url_prefers_https_and_rejects_trackers():
    from apps.ai_agents.services import _extract_rss_image_url

    # 1. Picks largest HTTPS media_content image
    entry_media = {
        "media_content": [
            {"url": "https://cdn.example.com/small.jpg", "width": 320, "type": "image/jpeg"},
            {"url": "https://cdn.example.com/hero.jpg", "width": 1200, "type": "image/jpeg"},
            {"url": "http://insecure.example.com/big.jpg", "width": 2000, "type": "image/jpeg"},
        ]
    }
    url, lic = _extract_rss_image_url(entry_media, "Example News")
    assert url == "https://cdn.example.com/hero.jpg"
    assert "Example News" in lic

    # 2. Falls back to media_thumbnail
    entry_thumb = {"media_thumbnail": [{"url": "https://cdn.example.com/thumb.webp"}]}
    url2, _ = _extract_rss_image_url(entry_thumb, "Example Wire")
    assert url2 == "https://cdn.example.com/thumb.webp"

    # 3. Extracts from inline HTML summary <img> while skipping 1x1 pixel trackers
    entry_html = {
        "summary": (
            '<img src="https://track.example.com/pixel.gif" width="1" height="1" />'
            '<img src="https://cdn.example.com/article-photo.jpg" width="800" height="500" />'
        )
    }
    url3, _ = _extract_rss_image_url(entry_html, "Daily Press")
    assert url3 == "https://cdn.example.com/article-photo.jpg"

    # 4. Rejects non-HTTPS and watermark/logo URLs
    entry_bad = {"enclosures": [{"href": "http://bad.example.com/photo.jpg", "type": "image/jpeg"}]}
    assert _extract_rss_image_url(entry_bad, "Bad") == ("", "")


def test_broadcast_defaults_isma_tamil_news_and_exact_tamil_badges():
    from apps.videos.broadcast_templates import (
        CATEGORY_BADGES_BY_LANG as API_BADGES,
        DEFAULT_BRAND_NAME as API_DEFAULT_BRAND,
    )
    from video_templates import (
        CATEGORY_BADGES_BY_LANG as WORKER_BADGES,
        DEFAULT_BRAND_NAME as WORKER_DEFAULT_BRAND,
        TARGET_HEIGHT,
        ZONE_MEDIA_STAGE,
        localize_category_badge,
    )

    assert API_DEFAULT_BRAND == "ISMA TAMIL NEWS"
    assert WORKER_DEFAULT_BRAND == "ISMA TAMIL NEWS"
    stage_pct = (ZONE_MEDIA_STAGE[1] - ZONE_MEDIA_STAGE[0]) / TARGET_HEIGHT
    assert 0.35 <= stage_pct <= 0.40

    expected_ta = {
        "world": "உலக செய்திகள்",
        "politics": "அரசியல்",
        "technology": "தொழில்நுட்பம்",
        "business": "வணிகம்",
        "sports": "விளையாட்டு",
        "entertainment": "பொழுதுபோக்கு",
        "health": "சுகாதாரம்",
    }
    for cat, ta_label in expected_ta.items():
        assert API_BADGES[cat]["ta"] == ta_label
        assert WORKER_BADGES[cat]["ta"] == ta_label
        assert localize_category_badge(cat, "ta", "tamil_news") == ta_label

    assert localize_category_badge("technology", "en", "modern_news") == "TECH UPDATE"
    assert localize_category_badge("technology", "hi", "modern_news") == "टेक अपडेट"
    assert localize_category_badge("news", "ta", "breaking_news") == "முக்கிய செய்தி"
    assert localize_category_badge("news", "hi", "breaking_news") == "ब्रेकिंग न्यूज़"
    # Unknown English slugs must NEVER leak into Tamil videos
    unmapped_ta = localize_category_badge("custom_wire_slug", "ta", "tamil_news")
    assert unmapped_ta.isascii() is False
    assert "custom" not in unmapped_ta.lower()


def test_open_graph_image_extraction_backend_and_worker():
    from apps.ai_agents.services import _extract_og_image_from_html
    from safe_media import extract_og_image_from_html

    sample_html = """
    <html><head>
      <meta property="og:image" content="/images/hero-photo.jpg" />
      <meta content="https://cdn.example.com/secure-hero.webp" property="og:image:secure_url" />
      <meta name="twitter:image" content="https://cdn.example.com/tw.jpg" />
    </head><body><img src="https://cdn.example.com/footer/logo.png"/></body></html>
    """
    assert _extract_og_image_from_html(sample_html, "https://news.example.com/story") == "https://cdn.example.com/secure-hero.webp"
    assert extract_og_image_from_html(sample_html, "https://news.example.com/story") == "https://cdn.example.com/secure-hero.webp"

    rel_html = '<html><head><meta property="og:image" content="//media.example.com/photo_1200.jpg" /></head></html>'
    assert _extract_og_image_from_html(rel_html, "https://news.example.com/story") == "https://media.example.com/photo_1200.jpg"
    assert extract_og_image_from_html(rel_html, "https://news.example.com/story") == "https://media.example.com/photo_1200.jpg"

    bad_html = '<html><head><meta property="og:image" content="http://insecure.example.com/a.jpg" /><meta name="twitter:image" content="https://example.com/favicon.png" /></head></html>'
    assert _extract_og_image_from_html(bad_html, "https://news.example.com/story") == ""
    assert extract_og_image_from_html(bad_html, "https://news.example.com/story") == ""


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", CLOUDINARY_CLOUD_NAME="", CLOUDINARY_API_KEY="", CLOUDINARY_API_SECRET="")
def test_upload_image_endpoint_validation_scoping_and_default_brand():
    from django.core.files.uploadedfile import SimpleUploadedFile

    _, ws, client = _make_auth_ws("upload@newspilot.test", "Upload WS")
    _, ws_other, other_client = _make_auth_ws("other-upload@newspilot.test", "Other WS")
    art = _make_approved_article(ws, title="No Image Article", lang="en", category="india", image_url="")

    gen_resp = client.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(art.id)], "language": "en"},
        format="json",
    )
    assert gen_resp.status_code == 201
    proj = gen_resp.json()
    project_id = proj["id"]
    assert proj["design_settings"]["brand_name"] == "ISMA TAMIL NEWS"
    assert proj["article_image_status"][0]["status"] == "missing"

    # Rejects non-image file
    bad_file = SimpleUploadedFile("script.txt", b"hello", content_type="text/plain")
    r_bad = client.post(f"/api/v1/videos/{project_id}/upload-image/", {"file": bad_file, "target": "background"}, format="multipart")
    assert r_bad.status_code == 400

    # Rejects invalid target using a valid Pillow-generated PNG
    import io
    from PIL import Image
    png_buf = io.BytesIO()
    Image.new("RGB", (320, 200), (20, 60, 120)).save(png_buf, format="PNG")
    img_bytes = png_buf.getvalue()
    r_target = client.post(
        f"/api/v1/videos/{project_id}/upload-image/",
        {"file": SimpleUploadedFile("photo.png", img_bytes, content_type="image/png"), "target": "invalid"},
        format="multipart",
    )
    assert r_target.status_code == 400

    # Returns clean 503 when Cloudinary creds are absent
    r_no_cloud = client.post(
        f"/api/v1/videos/{project_id}/upload-image/",
        {"file": SimpleUploadedFile("photo.png", img_bytes, content_type="image/png"), "target": "background"},
        format="multipart",
    )
    assert r_no_cloud.status_code == 503

    # Cross-workspace isolation
    r_cross = other_client.post(
        f"/api/v1/videos/{project_id}/upload-image/",
        {"file": SimpleUploadedFile("photo.png", img_bytes, content_type="image/png"), "target": "background"},
        format="multipart",
    )
    assert r_cross.status_code == 404


def test_ffmpeg_filter_graph_validator_rejects_empty_filters_and_preserves_quotes():
    import video_worker as vw

    # Exact regression for the old bug: leading comma after [tmp2]
    bad_graphs = [
        "[tmp2],format=yuv420p[vout]",
        "[tmp2],fade=t=in:st=0:d=0.28,format=yuv420p[vout]",
        "[0:v]format=rgba[bg];;[bg]format=yuv420p[vout]",
        "[0:v]format=rgba[bg];",
        ";[0:v]format=rgba[bg]",
        "[0:v]format=rgba,,fade=t=in:st=0:d=0.2[vout]",
        "[0:v]format=rgba,[vout]",
        "[0:v][vout]",
        "",
    ]
    for bad in bad_graphs:
        with pytest.raises(vw.VideoWorkerError):
            vw._validate_filter_graph(bad, label="regression")

    # Valid graph with quoted commas and Windows escaped colon must pass verbatim
    ok = (
        "[0:v]ass='C\\:/Users/Editor/AppData/Local/Temp/subtitles.ass':"
        "fontsdir='C\\:/news/backend/assets/fonts'[vsub];"
        "[vsub][1:v]overlay=x='if(lt(t,0.42),-380+380*(1-pow(1-t/0.42,3)),0)':y=0:eval=frame:shortest=1[vout]"
    )
    assert vw._validate_filter_graph(ok, label="windows_ok") == ok


def test_production_filter_builders_all_templates_languages_and_optional_layers():
    from pathlib import Path
    import video_templates as vt
    import video_worker as vw

    transitions = ("crossfade", "slide", "fade", "cut")
    # Every combination of optional stage_idx, badge_idx, transition, mode, and is_closing
    for transition in transitions:
        for scene_idx in (0, 1, 2, 3):
            for stage_idx in (None, 2):
                for badge_idx in (None, 3):
                    for is_closing in (False, True):
                        graph, dur, frames = vw._build_scene_clip_filter_graph(
                            duration_sec=3.2,
                            scene_idx=scene_idx,
                            stage_idx=stage_idx,
                            badge_idx=badge_idx,
                            transition_style=transition,
                            is_closing=is_closing,
                        )
                        assert dur == 3.2
                        assert frames == 96
                        vw._validate_filter_graph(graph, label=f"sc_{transition}_{scene_idx}")
                        assert "]," not in graph
                        assert ",," not in graph
                        assert ";;" not in graph
                        assert graph.endswith("[vout]")

    # xfade graphs
    for transition in ("crossfade", "slide"):
        for durs in ([3.0, 2.8], [3.0, 4.0, 2.8], [2.5, 3.2, 3.1, 2.8]):
            xg, total = vw._build_xfade_filter_graph(durs, transition)
            vw._validate_filter_graph(xg, label=f"xf_{transition}")
            assert total > max(durs)
            assert xg.endswith("[vjoined]")

    # Final mux graphs across all 6 broadcast templates & EN/TA/HI with and without BGM
    fake_ass = Path("C:/Users/Editor/Temp/subtitles.ass")
    for tpl_id in vt.VIDEO_TEMPLATES:
        for lang in ("en", "ta", "hi"):
            design = vt.resolve_effective_design(tpl_id, {}, {}, lang)
            for include_bgm in (False, True):
                mg, dur_safe = vw._build_final_mux_filter_graph(
                    ass_path=fake_ass,
                    total_video_duration=12.5,
                    design=design,
                    include_bgm=include_bgm,
                )
                vw._validate_filter_graph(mg, label=f"mux_{tpl_id}_{lang}_{include_bgm}")
                assert dur_safe == 12.5
                assert "[vout]" in mg and "[aout]" in mg

    # Debug sanitizer masks query params & bearer tokens
    raw = "GET https://cdn.example.com/a.jpg?sig=secret123 Authorization: Bearer abc.def.ghi"
    sanitized = vw._sanitize_debug_text(raw)
    assert "secret123" not in sanitized
    assert "abc.def.ghi" not in sanitized
    assert "<redacted>" in sanitized

