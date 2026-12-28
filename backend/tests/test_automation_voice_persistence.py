"""
Regression tests for per-workspace default automation voice persistence:
1. Default automation voice persists in Django per workspace (Owner/Admin-only).
2. Invalid / cross-workspace voice IDs are rejected; generic PATCH cannot bypass policy action.
3. Login / profile / workspace list APIs restore the persisted voice setting.
4. Migration 0006 sets Valluvar (ta-IN-ValluvarNeural) for existing IsmaNEWS workspaces only,
   leaving unrelated workspaces and existing VideoProject records untouched.
5. prepare_cycle_content() and automated Reel jobs use the saved workspace voice.
6. Changing default automation voice applies to future Reels only (existing projects unaffected).
7. WorkerJobContextView respects explicit project voice_config (manual override), then job payload
   voice_id, then workspace default_automation_voice_id (and exposes it to workers/video_worker.py).
8. Independent manual video voice selection stays preserved.
"""
from __future__ import annotations

import importlib
from datetime import datetime, timezone as dt_timezone
from unittest.mock import MagicMock, patch

import pytest
from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.automation.models import AutomationJob
from apps.news.models import NewsArticle, NewsSource, NewsSummary
from apps.publishing.daily_reels import (
    _create_single_article_tamil_reel_project,
    ensure_daily_reel_slots,
    prepare_cycle_content,
)
from apps.videos.models import VideoProject, VoiceConfiguration
from apps.videos.voice_defaults import ensure_workspace_default_voices, resolve_workspace_default_voice_id
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

WORKER_TOKEN = "test-voice-worker-secret"


def _make_user_workspace(
    email: str,
    ws_name: str,
    *,
    role: str = WorkspaceMember.Role.OWNER,
    default_voice_id: str = "",
) -> tuple[object, Workspace, APIClient]:
    user = get_user_model().objects.create_user(email=email, password="StrongPassword!123")
    ws = Workspace.objects.create(
        name=ws_name,
        owner=user,
        timezone="Asia/Kolkata",
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        auto_24_7_enabled=True,
        auto_approve_verified_content=True,
        auto_discover_licensed_images=False,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
        preferred_languages=["ta"],
        default_automation_voice_id=default_voice_id,
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=role)
    BrandKit.objects.create(workspace=ws, brand_name=ws_name)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))
    return user, ws, client


def _make_verified_tamil_article(workspace: Workspace, idx: int) -> NewsArticle:
    src, _ = NewsSource.objects.get_or_create(
        workspace=workspace,
        url=f"https://example.org/rss-voice-{workspace.id}.xml",
        defaults={"name": "Tamil Wire", "source_type": "rss", "language": "ta", "reliability_tier": 1},
    )
    art = NewsArticle.objects.create(
        workspace=workspace,
        primary_source=src,
        title=f"சென்னை மெட்ரோ விரிவாக்கம் {idx}",
        excerpt="சென்னை மெட்ரோ ரயில் இரண்டாம் கட்ட பணி வேகமாக நடைபெறுகிறது.",
        canonical_url=f"https://example.org/news-voice-{workspace.id}-{idx}",
        content_hash=f"voice-hash-{workspace.id}-{idx}",
        publisher_name="Tamil Wire",
        category="tamil_nadu",
        language="ta",
        published_at=timezone.now(),
        verification_status=NewsArticle.VerificationStatus.APPROVED,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        is_sensitive=False,
        text_only_approved=True,
        text_only_reason="Editorial test fixture",
    )
    NewsSummary.objects.create(
        article=art,
        language="ta",
        headline=f"சென்னை மெட்ரோ முக்கிய தகவல் {idx}",
        summary="சென்னை மெட்ரோ ரயில் இரண்டாம் கட்ட பணிகள் குறித்த முக்கிய அறிவிப்பு வெளியாகியுள்ளது.",
        key_facts=["சென்னை மெட்ரோ", "இரண்டாம் கட்ட பணி"],
        caption="சென்னை மெட்ரோ விரிவாக்கம்",
        hashtags=["#ChennaiMetro", "#IsmaNEWS"],
    )
    return art


@pytest.mark.django_db
def test_workspace_default_automation_voice_persists_per_workspace_and_restores_on_profile():
    owner_a, ws_a, client_a = _make_user_workspace("owner-a@ismanews.test", "IsmaNEWS Tamil Desk")
    _, ws_b, client_b = _make_user_workspace("owner-b@other.test", "Other Newsroom")

    # Owner saves Valluvar for Workspace A
    save_resp = client_a.post(
        f"/api/v1/workspaces/{ws_a.id}/set_default_automation_voice/",
        {"default_automation_voice_id": "ta-IN-ValluvarNeural"},
        format="json",
    )
    assert save_resp.status_code == 200, save_resp.content
    assert save_resp.json()["default_automation_voice_id"] == "ta-IN-ValluvarNeural"

    # Workspace B remains completely isolated
    ws_b.refresh_from_db()
    assert ws_b.default_automation_voice_id == ""

    # Restored via workspace list endpoint (refresh) and /auth/profile/ (session/login restore)
    list_resp = client_a.get("/api/v1/workspaces/")
    assert list_resp.status_code == 200
    assert list_resp.json()["results"][0]["default_automation_voice_id"] == "ta-IN-ValluvarNeural"

    profile_resp = client_a.get("/api/v1/auth/profile/")
    assert profile_resp.status_code == 200
    ws_from_profile = [w for w in profile_resp.json()["workspaces"] if w["id"] == str(ws_a.id)][0]
    assert ws_from_profile["default_automation_voice_id"] == "ta-IN-ValluvarNeural"

    # Editor cannot change workspace default automation voice
    editor = get_user_model().objects.create_user(email="editor@ismanews.test", password="StrongPassword!123")
    WorkspaceMember.objects.create(workspace=ws_a, user=editor, role=WorkspaceMember.Role.EDITOR)
    editor_client = APIClient()
    editor_client.force_authenticate(user=editor)
    editor_client.credentials(HTTP_X_WORKSPACE_ID=str(ws_a.id))
    denied = editor_client.post(
        f"/api/v1/workspaces/{ws_a.id}/set_default_automation_voice/",
        {"default_automation_voice_id": "ta-IN-PallaviNeural"},
        format="json",
    )
    assert denied.status_code == 403

    # Generic PATCH cannot silently overwrite read-only default_automation_voice_id
    patch_resp = client_a.patch(
        f"/api/v1/workspaces/{ws_a.id}/",
        {"default_automation_voice_id": "ta-IN-PallaviNeural"},
        format="json",
    )
    assert patch_resp.status_code == 200
    ws_a.refresh_from_db()
    assert ws_a.default_automation_voice_id == "ta-IN-ValluvarNeural"

    # Unsupported voice IDs are rejected with 400
    invalid = client_a.post(
        f"/api/v1/workspaces/{ws_a.id}/set_default_automation_voice/",
        {"default_automation_voice_id": "ta-IN-UnknownEvilVoice"},
        format="json",
    )
    assert invalid.status_code == 400

    # Cross-workspace custom VoiceConfiguration IDs are rejected
    VoiceConfiguration.objects.create(
        workspace=ws_b,
        name="Other Custom Tamil",
        provider="edge_tts",
        language="ta",
        voice_id="ta-IN-CustomOtherWS",
    )
    cross_ws = client_a.post(
        f"/api/v1/workspaces/{ws_a.id}/set_default_automation_voice/",
        {"default_automation_voice_id": "ta-IN-CustomOtherWS"},
        format="json",
    )
    assert cross_ws.status_code == 400
    assert owner_a.email == "owner-a@ismanews.test"
    assert client_b.get("/api/v1/workspaces/").status_code == 200


@pytest.mark.django_db
def test_migration_0006_sets_valluvar_only_for_ismanews_workspaces():
    migration_mod = importlib.import_module("apps.workspaces.migrations.0006_workspace_default_automation_voice")
    _, isma_ws, _ = _make_user_workspace("mig-isma@test.local", "IsmaNEWS Official", default_voice_id="")
    _, other_ws, _ = _make_user_workspace("mig-other@test.local", "General Daily Desk", default_voice_id="")

    ensure_workspace_default_voices(isma_ws)
    pallavi = VoiceConfiguration.objects.get(workspace=isma_ws, voice_id="ta-IN-PallaviNeural")
    existing_reel = VideoProject.objects.create(
        workspace=isma_ws,
        title="Previously Prepared Reel",
        language="ta",
        voice_config=pallavi,
    )

    migration_mod.set_ismanews_default_voice(django_apps, None)

    isma_ws.refresh_from_db()
    other_ws.refresh_from_db()
    existing_reel.refresh_from_db()
    assert isma_ws.default_automation_voice_id == "ta-IN-ValluvarNeural"
    assert other_ws.default_automation_voice_id == ""
    # Existing VideoProject rows must remain untouched (future Reels only)
    assert existing_reel.voice_config.voice_id == "ta-IN-PallaviNeural"


@pytest.mark.django_db
@override_settings(GEMINI_API_KEY="", WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_prepare_cycle_content_and_worker_context_use_saved_voice_and_apply_to_future_reels_only():
    _, ws, client = _make_user_workspace(
        "auto-voice@ismanews.test",
        "IsmaNEWS Tamil",
        default_voice_id="ta-IN-ValluvarNeural",
    )
    ensure_workspace_default_voices(ws)
    pallavi = VoiceConfiguration.objects.get(workspace=ws, voice_id="ta-IN-PallaviNeural")

    # Existing project keeps its previous voice even after workspace default is Valluvar
    old_project = VideoProject.objects.create(
        workspace=ws,
        title="Legacy Reel",
        language="ta",
        voice_config=pallavi,
    )

    for idx in range(1, 5):
        _make_verified_tamil_article(ws, idx)

    prep_now = datetime(2026, 12, 28, 3, 25, tzinfo=dt_timezone.utc)
    res = prepare_cycle_content(ws, cycle_index=0, dry_run=True, now=prep_now)
    assert res["reels_prepared"] == 1

    reel_slot_info = [s for s in res["slots"] if s["post_type"] == "reel"][0]
    project = VideoProject.objects.select_related("voice_config").get(id=reel_slot_info["video_project_id"])
    assert project.voice_config is not None
    assert project.voice_config.voice_id == "ta-IN-ValluvarNeural"

    job = AutomationJob.objects.get(idempotency_key=f"reel_render:{reel_slot_info['slot_id']}")
    assert job.payload["voice_id"] == "ta-IN-ValluvarNeural"

    # Worker context returns Valluvar and exposes workspace default_automation_voice_id
    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    ctx_resp = worker.get(f"/api/v1/automation/internal/jobs/{job.id}/context/")
    assert ctx_resp.status_code == 200
    ctx = ctx_resp.json()
    assert ctx["voice_config"]["voice_id"] == "ta-IN-ValluvarNeural"
    assert ctx["workspace"]["default_automation_voice_id"] == "ta-IN-ValluvarNeural"

    # Switching workspace default to Pallavi does NOT alter the already-created Valluvar Reel
    upd = client.post(
        f"/api/v1/workspaces/{ws.id}/set_default_automation_voice/",
        {"default_automation_voice_id": "ta-IN-PallaviNeural"},
        format="json",
    )
    assert upd.status_code == 200
    project.refresh_from_db()
    old_project.refresh_from_db()
    assert project.voice_config.voice_id == "ta-IN-ValluvarNeural"
    assert old_project.voice_config.voice_id == "ta-IN-PallaviNeural"

    # Manual project creation with explicit Valluvar voice remains independent of Pallavi default
    art = _make_verified_tamil_article(ws, 99)
    valluvar = VoiceConfiguration.objects.get(workspace=ws, voice_id="ta-IN-ValluvarNeural")
    manual_resp = client.post(
        "/api/v1/videos/generate/",
        {
            "article_ids": [str(art.id)],
            "language": "ta",
            "voice_config": str(valluvar.id),
        },
        format="json",
    )
    assert manual_resp.status_code == 201, manual_resp.content
    assert manual_resp.json()["voice_id"] == "ta-IN-ValluvarNeural"

    # Future automated Reel after switching workspace default picks up Pallavi
    ws.refresh_from_db()
    slots = ensure_daily_reel_slots(ws, now=prep_now)
    future_slot = [s for s in slots if s.post_type == "reel" and str(s.id) != reel_slot_info["slot_id"]][0]
    future_proj = _create_single_article_tamil_reel_project(ws, art, future_slot)
    assert future_proj.voice_config.voice_id == "ta-IN-PallaviNeural"


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_worker_context_falls_back_to_workspace_default_when_project_has_no_voice_config():
    _, ws, _ = _make_user_workspace(
        "fallback-voice@ismanews.test",
        "IsmaNEWS Fallback Desk",
        default_voice_id="ta-IN-ValluvarNeural",
    )
    art = _make_verified_tamil_article(ws, 1)
    vp = VideoProject.objects.create(workspace=ws, title="No Voice Set Yet", language="ta", voice_config=None)
    vp.source_articles.add(art)
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        status=AutomationJob.Status.LEASED,
        payload={"video_project_id": str(vp.id), "article_ids": [str(art.id)], "language": "ta"},
        idempotency_key=f"voice-fallback-{vp.id}",
        run_after=timezone.now(),
    )

    worker = APIClient()
    worker.credentials(HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}")
    ctx = worker.get(f"/api/v1/automation/internal/jobs/{job.id}/context/").json()
    assert ctx["voice_config"]["voice_id"] == "ta-IN-ValluvarNeural"
    assert ctx["workspace"]["default_automation_voice_id"] == "ta-IN-ValluvarNeural"
    assert resolve_workspace_default_voice_id(ws, "en") == "en-IN-NeerjaNeural"
    assert resolve_workspace_default_voice_id(ws, "ta") == "ta-IN-ValluvarNeural"
