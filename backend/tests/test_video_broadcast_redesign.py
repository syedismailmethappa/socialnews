import sys
from pathlib import Path
import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.news.models import NewsArticle, NewsSource, NewsSummary
from apps.videos.broadcast_templates import BROADCAST_TEMPLATES, sanitize_design_settings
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
    art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=f"https://example.com/art/{abs(hash(title))}",
        content_hash=f"h-{abs(hash(title))}",
        publisher_name="Tech Wire",
        excerpt="Verified article excerpt for broadcast Reel testing.",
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
        summary="Verified concise summary for broadcast video testing.",
        key_facts=["Key fact one.", "Key fact two."],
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
    assert tpl_ids == {
        "breaking_news",
        "modern_news",
        "tamil_news",
        "cinematic_news",
        "technology_news",
        "business_news",
    }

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
    assert ctx["video_project"]["design_settings"]["headline_font_size"] == 72
    assert ctx["scenes"][0]["image_url"] == "https://cdn.example.com/chip.jpg"
    assert ctx["scenes"][0]["id"]
