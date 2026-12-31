import sys

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.automation.models import AutomationJob
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle, NewsSource, NewsSummary
from apps.publishing.models import ContentDraft, ScheduledPost
from apps.videos.models import VideoProject, VideoScene, VoiceConfiguration
from apps.workspaces.models import Workspace, WorkspaceMember

User = get_user_model()
WORKER_TOKEN = "test-worker-token-reel-pipeline"


def _make_user_workspace(email: str, ws_name: str, paused: bool = False):
    user = User.objects.create_user(email=email, password="StrongPassword!123", full_name=email.split("@")[0])
    ws = Workspace.objects.create(
        name=ws_name,
        owner=user,
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        automation_paused=paused,
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))
    return user, ws, client


def _make_article(ws: Workspace, *, title: str, status: str = "approved", sensitive: bool = False, lang: str = "en"):
    src = NewsSource.objects.create(
        workspace=ws,
        name="BBC World",
        source_type="rss",
        url=f"https://example.com/rss-{abs(hash(title))}",
        category="world",
        region="Global",
        language=lang,
    )
    if lang == "ta":
        excerpt = "சர்வதேச விண்வெளி நிலையத்தில் புதிய அறிவியல் ஆய்வு தொடங்கப்பட்டுள்ளதாக அதிகாரிகள் தெரிவித்துள்ளனர்."
        summary_text = "சர்வதேச விண்வெளி நிலையத்தில் புதிய ஆய்வு தொடங்கப்பட்டுள்ளது. இதன் மூலம் விண்வெளி மருத்துவத் துறையில் முக்கிய முன்னேற்றங்கள் ஏற்படும் என விஞ்ஞானிகள் தெரிவித்துள்ளனர்."
        key_facts = ["புதிய விண்வெளி ஆய்வு தொடக்கம்", "அதிகாரப்பூர்வ தகவல் வெளியீடு"]
        caption_text = "சர்வதேச விண்வெளி நிலையம் புதிய ஆய்வு குறித்த முக்கிய செய்தி."
        hashtags = ["#IsmaNEWS", "#TamilNews"]
    else:
        excerpt = "Verified excerpt for vertical Reel testing."
        summary_text = "Concise verified summary generated from source reporting."
        key_facts = ["Fact one verified.", "Fact two verified."]
        caption_text = "Short IG caption"
        hashtags = ["#NewsPilot"]
    art = NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=f"https://example.com/news/{abs(hash(title))}",
        content_hash=f"hash-{abs(hash(title))}",
        publisher_name="BBC World",
        excerpt=excerpt,
        category="world",
        region="Global",
        language=lang,
        published_at=timezone.now(),
        verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
        editorial_status=status,
        is_sensitive=sensitive,
    )
    NewsSummary.objects.create(
        article=art,
        language=lang,
        headline=title,
        summary=summary_text,
        key_facts=key_facts,
        caption=caption_text,
        hashtags=hashtags,
    )
    return art


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_generate_reel_preserves_article_and_language_without_gemini():
    _, ws, client = _make_user_workspace("editor@newspilot.test", "Editorial WS")
    article = _make_article(ws, title="சர்வதேச விண்வெளி நிலையம் புதிய ஆய்வு", lang="ta")

    voices_resp = client.get("/api/v1/videos/voices/")
    assert voices_resp.status_code == 200
    assert any(v["voice_id"] == "ta-IN-PallaviNeural" for v in voices_resp.json()["results"])

    resp = client.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(article.id)], "language": "ta", "target_duration_seconds": 30},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    data = resp.json()
    assert data["language"] == "ta"
    assert data["aspect_ratio"] == "9:16"
    assert data["fps"] == 30
    assert str(article.id) in data["source_article_ids"]
    assert data["script_source"] == "editorial_deterministic"
    assert len(data["scenes"]) == 2
    assert all(s["source_article_id"] == str(article.id) for s in data["scenes"])
    assert all(s["source_credit"] == "BBC World" for s in data["scenes"])
    assert sum(float(s["duration_seconds"]) for s in data["scenes"]) >= 11.5
    assert article.title in data["narration_script"]
    assert "BBC World" not in data["narration_script"]
    assert "ஆதாரம்:" not in data["narration_script"]
    assert data["voice_id"] == "ta-IN-ValluvarNeural"
    assert data["subtitles_srt"]


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_safety_and_approval_block_unapproved_or_sensitive_articles():
    _, ws, client = _make_user_workspace("safety@newspilot.test", "Safety WS")
    pending = _make_article(ws, title="Unapproved story", status="pending", sensitive=False)
    sensitive = _make_article(ws, title="Sensitive conflict update", status="pending", sensitive=True)
    rejected = _make_article(ws, title="Rejected rumour", status="rejected", sensitive=False)

    for art in (pending, sensitive, rejected):
        resp = client.post(
            "/api/v1/videos/generate/",
            {"article_ids": [str(art.id)], "language": "en"},
            format="json",
        )
        assert resp.status_code == 409, f"Expected 409 for {art.title}, got {resp.status_code}"


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_render_job_creation_duplicate_prevention_and_manual_render_while_paused():
    _, ws, client = _make_user_workspace("render@newspilot.test", "Paused WS", paused=True)
    article = _make_article(ws, title="ISRO launches next-gen weather satellite", status="approved", lang="en")

    gen_resp = client.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(article.id)], "language": "en"},
        format="json",
    )
    assert gen_resp.status_code == 201
    project_id = gen_resp.json()["id"]

    # Allowed manually even when workspace.automation_paused=True
    render_resp = client.post(f"/api/v1/videos/{project_id}/render/", {"dry_run": True}, format="json")
    assert render_resp.status_code == 202, render_resp.content
    job_id = render_resp.json()["job_id"]
    job = AutomationJob.objects.get(id=job_id)
    assert job.job_type == AutomationJob.JobType.RENDER_VIDEO
    assert job.status == AutomationJob.Status.QUEUED
    assert job.payload["video_project_id"] == project_id
    assert job.payload["article_ids"] == [str(article.id)]
    assert job.payload["language"] == "en"
    assert job.payload["dry_run"] is True
    assert job.payload["schedule"] is False

    # Second render while active job exists must be blocked as duplicate
    dup_resp = client.post(f"/api/v1/videos/{project_id}/render/", {"dry_run": True}, format="json")
    assert dup_resp.status_code == 409
    assert dup_resp.json()["already_queued"] is True
    assert dup_resp.json()["job_id"] == job_id


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_worker_claim_context_heartbeat_register_media_dry_run_draft_and_complete():
    _, ws, client = _make_user_workspace("worker@newspilot.test", "Worker WS")
    article = _make_article(ws, title="RBI holds repo rate steady", status="approved", lang="hi")

    gen_resp = client.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(article.id)], "language": "hi"},
        format="json",
    )
    assert gen_resp.status_code == 201
    project_id = gen_resp.json()["id"]

    render_resp = client.post(f"/api/v1/videos/{project_id}/render/", {}, format="json")
    assert render_resp.status_code == 202
    assert render_resp.json()["dry_run"] is True
    job_id = render_resp.json()["job_id"]

    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")

    claim_resp = worker.post(
        "/api/v1/automation/internal/claim/",
        {"worker_id": "test-runner", "job_types": ["render_video"]},
        format="json",
    )
    assert claim_resp.status_code == 200
    assert claim_resp.json()["job"]["id"] == job_id

    ctx_resp = worker.get(f"/api/v1/automation/internal/jobs/{job_id}/context/")
    assert ctx_resp.status_code == 200
    ctx = ctx_resp.json()
    assert ctx["video_project"]["id"] == project_id
    assert ctx["video_project"]["language"] == "hi"
    assert len(ctx["scenes"]) == 2
    assert all(s["source_article_id"] == str(article.id) for s in ctx["scenes"])
    assert all(s["source_credit"] == "BBC World" for s in ctx["scenes"])
    assert sum(float(s["duration_seconds"]) for s in ctx["scenes"]) >= 11.5
    assert ctx["video_project"]["narration_script"]
    assert article.title in ctx["video_project"]["narration_script"]
    assert "Verified via" not in ctx["video_project"]["narration_script"]
    assert ctx["articles"][0]["id"] == str(article.id)
    assert ctx["voice_config"]["voice_id"] == "hi-IN-SwaraNeural"

    hb_resp = worker.post(
        f"/api/v1/automation/internal/jobs/{job_id}/heartbeat/",
        {"progress_percent": 55, "status_label": "rendering"},
        format="json",
    )
    assert hb_resp.status_code == 200
    status_resp = client.get(f"/api/v1/videos/{project_id}/status/")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "rendering"
    assert status_resp.json()["progress_percent"] == 55

    media_resp = worker.post(
        f"/api/v1/automation/internal/jobs/{job_id}/register-media/",
        {
            "title": "RBI Repo Rate Reel",
            "asset_type": "video",
            "url": "https://res.cloudinary.com/demo/video/upload/reel_test.mp4",
            "storage_provider": "cloudinary",
            "mime_type": "video/mp4",
            "file_size_bytes": 102400,
            "width": 1080,
            "height": 1920,
            "duration_seconds": 28.4,
            "is_ai_generated": True,
            "attribution_text": f"BBC World | Lang: HI | Article: {article.id}",
        },
        format="json",
    )
    assert media_resp.status_code == 201
    media_id = media_resp.json()["id"]

    # Omit dry_run explicitly to confirm backend defaults dry_run=True safely
    draft_resp = worker.post(
        f"/api/v1/automation/internal/jobs/{job_id}/create-draft/",
        {
            "title": "RBI Repo Rate Reel",
            "post_type": "reel",
            "language": "hi",
            "caption": "Verified Reel draft",
            "hashtags": ["#News"],
            "media_asset_ids": [media_id],
            "subtitles_srt": "1\n00:00:00,000 --> 00:00:03,000\nTest subtitle",
            "actual_duration_seconds": 28.4,
            "ffprobe_report": {"width": 1080, "height": 1920, "duration": 28.4, "video_codec": "h264", "audio_codec": "aac"},
        },
        format="json",
    )
    assert draft_resp.status_code == 201
    assert draft_resp.json()["dry_run"] is True
    assert draft_resp.json()["status"] == ContentDraft.Status.DRAFT
    assert draft_resp.json()["scheduled_post_id"] is None
    assert ScheduledPost.objects.filter(workspace=ws).count() == 0

    comp_resp = worker.post(
        f"/api/v1/automation/internal/jobs/{job_id}/complete/",
        {"succeeded": True, "result": {"video_url": "https://res.cloudinary.com/demo/video/upload/reel_test.mp4"}},
        format="json",
    )
    assert comp_resp.status_code == 200

    # Verify persistence after reload
    project_resp = client.get(f"/api/v1/videos/{project_id}/")
    assert project_resp.status_code == 200
    pdata = project_resp.json()
    assert pdata["status"] == "completed"
    assert pdata["progress_percent"] == 100
    assert pdata["output_media_url"] == "https://res.cloudinary.com/demo/video/upload/reel_test.mp4"
    assert pdata["actual_duration_seconds"] == 28.4
    assert MediaAsset.objects.filter(id=media_id, workspace=ws).exists()


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_workspace_isolation_blocks_cross_workspace_access():
    _, ws_a, client_a = _make_user_workspace("owner-a@newspilot.test", "WS A")
    _, ws_b, client_b = _make_user_workspace("owner-b@newspilot.test", "WS B")
    art_a = _make_article(ws_a, title="Workspace A exclusive story", status="approved")

    gen_resp = client_a.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(art_a.id)], "language": "en"},
        format="json",
    )
    assert gen_resp.status_code == 201
    project_id = gen_resp.json()["id"]

    # User B must not see, status-poll, or render User A's project
    assert client_b.get(f"/api/v1/videos/{project_id}/").status_code == 404
    assert client_b.get(f"/api/v1/videos/{project_id}/status/").status_code == 404
    assert client_b.post(f"/api/v1/videos/{project_id}/render/", {}, format="json").status_code == 404
    assert client_b.post(
        "/api/v1/videos/generate/",
        {"article_ids": [str(art_a.id)], "language": "en"},
        format="json",
    ).status_code == 404


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_classic_boxed_layout_mode_preserved_in_generate_and_context():
    import importlib.util
    from pathlib import Path

    _, ws, client = _make_user_workspace("legacy-boxed@newspilot.test", "Legacy Boxed WS")
    article = _make_article(ws, title="ISRO solar observatory sends telemetry", status="approved", lang="en")

    gen_resp = client.post(
        "/api/v1/videos/generate/",
        {
            "article_ids": [str(article.id)],
            "language": "en",
            "template_id": "breaking_news",
            "design_settings": {
                "layout_mode": "classic_boxed",
                "subtitle_style": "minimal_shadow",
                "intro_outro_style": "broadcast_sting",
            },
        },
        format="json",
    )
    assert gen_resp.status_code == 201, gen_resp.content
    project_data = gen_resp.json()
    project_id = project_data["id"]
    assert project_data["design_settings"]["layout_mode"] == "classic_boxed"
    assert project_data["design_settings"]["subtitle_style"] == "minimal_shadow"
    assert project_data["design_settings"]["intro_outro_style"] == "broadcast_sting"
    assert len(project_data["scenes"]) == 2
    assert all(s["source_article_id"] == str(article.id) for s in project_data["scenes"])
    assert all(s["source_credit"] == "BBC World" for s in project_data["scenes"])
    assert "Verified via" not in project_data["narration_script"]

    render_resp = client.post(f"/api/v1/videos/{project_id}/render/", {"dry_run": True}, format="json")
    assert render_resp.status_code == 202, render_resp.content
    job_id = render_resp.json()["job_id"]

    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    claim_resp = worker.post(
        "/api/v1/automation/internal/claim/",
        {"worker_id": "test-legacy-runner", "job_types": ["render_video"]},
        format="json",
    )
    assert claim_resp.status_code == 200
    assert claim_resp.json()["job"]["id"] == job_id

    ctx_resp = worker.get(f"/api/v1/automation/internal/jobs/{job_id}/context/")
    assert ctx_resp.status_code == 200
    ctx_ds = ctx_resp.json()["video_project"]["design_settings"]
    assert ctx_ds["layout_mode"] == "classic_boxed"
    assert ctx_ds["subtitle_style"] == "minimal_shadow"
    assert ctx_ds["intro_outro_style"] == "broadcast_sting"

    vt_path = Path(__file__).resolve().parents[2] / "workers" / "video_templates.py"
    spec = importlib.util.spec_from_file_location("vt_legacy_pipeline_test", vt_path)
    assert spec and spec.loader
    vt = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = vt
    spec.loader.exec_module(vt)
    resolved = vt.resolve_effective_design("breaking_news", ctx_ds, {}, language="en")
    assert resolved["layout_mode"] == "classic_boxed"
    assert resolved["cinematic_fullscreen"] is False
    assert resolved["subtitle_style"] == "minimal_shadow"
    assert resolved["intro_outro_style"] == "broadcast_sting"
    assert resolved["outro_enabled"] is True
    assert resolved["include_closing_card"] is True
    assert resolved["subtitle_bg_alpha"] == 110
