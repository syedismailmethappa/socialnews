"""
Regression tests for the Text-Only Coverage rendering pipeline:
- NewsArticle text_only_approved propagates into VideoProject & WorkerJobContextView
- Worker disables all article photo downloads, cached photos, and OG fallbacks
- Original category graphics + Tamil/English narration/headlines render cleanly
- Outdated MP4s containing unauthorized publisher photos remain blocked even after
  text_only_approved is enabled
- Fresh text-only MP4 attaches to the existing non-published draft, clears
  requires_rerender, updates image diagnostics accurately, and passes publishing
  preflight without bypassing licensing protections.

Safe by design: DRY_RUN stays True and ALLOW_LIVE_PUBLISHING stays False.
Run locally with: pytest backend/tests/test_text_only_rendering_pipeline.py -v
"""
from __future__ import annotations

import socket
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.instagram.client import _validate_media_and_image_rights
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.models import ContentDraft, ScheduledPost
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject, VideoScene
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-text-only"


def _make_workspace(name: str = "Text-Only WS") -> tuple[User, Workspace]:
    user = User.objects.create_user(
        email=f"textonly-{uuid.uuid4().hex[:8]}@example.com",
        password="strong-password-123!",
    )
    ws = Workspace.objects.create(
        name=name,
        owner=user,
        automation_mode=Workspace.AutomationMode.APPROVAL,
    )
    WorkspaceMember.objects.create(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER)
    return user, ws


def _make_bbc_article(ws: Workspace, *, text_only: bool = False, language: str = "en") -> NewsArticle:
    src = NewsSource.objects.create(
        workspace=ws,
        name="BBC News",
        url=f"https://feeds.bbci.co.uk/news/{uuid.uuid4().hex[:6]}/rss.xml",
        source_type=NewsSource.SourceType.RSS,
        language=language,
    )
    now = timezone.now()
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title="Parliament Debates New Energy Bill" if language == "en" else "நாடாளுமன்றத்தில் புதிய எரிசக்தி மசோதா விவாதம்",
        canonical_url=f"https://www.bbc.com/news/articles/{uuid.uuid4().hex[:10]}",
        content_hash=f"hash-{uuid.uuid4().hex[:16]}",
        publisher_name="BBC News",
        category="politics",
        language=language,
        published_at=now,
        image_url="https://ichef.bbci.co.uk/news/1024/branded_news/original_bbc_photo.jpg",
        image_source="rss",
        image_license="Unverified (rss) — verify editorial rights",
        image_rights_status="text_only_approved" if text_only else "rights_pending",
        text_only_approved=text_only,
        text_only_reason="No licensed BBC photo available" if text_only else "",
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
    )


def _make_video_asset(ws: Workspace, name: str = "bbc_reel.mp4") -> MediaAsset:
    return MediaAsset.objects.create(
        workspace=ws,
        title=name,
        asset_type=MediaAsset.AssetType.VIDEO,
        url=f"https://res.cloudinary.com/demo/video/upload/{uuid.uuid4().hex[:8]}.mp4",
        mime_type="video/mp4",
        license_name="Broadcast Reel (Modern News) / TTS: edge_tts",
    )


def _make_bbc_rendered_project(ws: Workspace, article: NewsArticle) -> tuple[VideoProject, VideoScene, MediaAsset, MediaAsset]:
    old_mp4 = _make_video_asset(ws, "old_bbc_photo_reel.mp4")
    cached_bbc_img = MediaAsset.objects.create(
        workspace=ws,
        title="Cached BBC Photo",
        asset_type=MediaAsset.AssetType.IMAGE,
        url="https://ichef.bbci.co.uk/news/1024/branded_news/cached_bbc_photo.jpg",
        mime_type="image/jpeg",
        license_name="Unverified BBC — verify editorial rights",
    )
    project = VideoProject.objects.create(
        workspace=ws,
        title="BBC Energy Reel",
        video_type="single",
        language=article.language,
        status=VideoProject.Status.COMPLETED,
        progress_percent=100,
        output_media=old_mp4,
        narration_script="Parliament began debate on the new energy bill today.",
        design_settings={
            "background_image_url": "https://ichef.bbci.co.uk/news/1024/branded_news/bg_bbc.jpg",
            "scene_image_overrides": {},
        },
        ffprobe_report={
            "image_diagnostics": [
                {
                    "scene_index": 1,
                    "source_article_id": str(article.id),
                    "origin": "article_image",
                    "source_url": article.image_url,
                    "status": "rendered",
                    "downloaded": True,
                    "rendered": True,
                    "rights_status": "rights_pending",
                    "photo_credit": "BBC News — verify editorial rights",
                }
            ]
        },
    )
    project.source_articles.add(article)
    scene = VideoScene.objects.create(
        project=project,
        source_article=article,
        media_asset=cached_bbc_img,
        order_index=1,
        headline=article.title,
        narration_text="Parliament began debate on the new energy bill today.",
        source_credit="BBC News",
    )
    project.design_settings["scene_image_overrides"] = {str(scene.id): cached_bbc_img.url}
    project.save(update_fields=["design_settings"])
    return project, scene, old_mp4, cached_bbc_img


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_approve_text_only_clears_cached_photos_invalidates_old_mp4_and_propagates_to_worker_context():
    owner, ws = _make_workspace("Text-Only Context WS")
    article = _make_bbc_article(ws, text_only=False, language="ta")
    project, scene, old_mp4, _ = _make_bbc_rendered_project(ws, article)

    user_client = APIClient()
    user_client.force_authenticate(user=owner)

    # Approve text-only coverage on the article
    resp = user_client.post(
        f"/api/v1/news/{article.id}/approve-text-only/",
        {"enabled": True, "reason": "No licensed press photo available", "confirmed": True},
        format="json",
    )
    assert resp.status_code == 200, resp.data

    project.refresh_from_db()
    scene.refresh_from_db()
    assert scene.media_asset_id is None
    assert str(scene.id) not in (project.design_settings.get("scene_image_overrides") or {})
    assert project.design_settings.get("text_only_approved") is True
    assert project.design_settings.get("requires_rerender") is True
    assert str(old_mp4.id) in (project.design_settings.get("invalidated_media_asset_ids") or [])

    # Refresh images must skip Open Graph lookups for text-only articles
    with patch("apps.videos.urls.resolve_article_image") as mock_resolve:
        rf = user_client.post(f"/api/v1/videos/{project.id}/refresh-images/", {}, format="json")
        assert rf.status_code == 200, rf.data
        mock_resolve.assert_not_called()
        assert rf.data["results"][0]["status"] == "text_only_approved"

    # Worker job context must propagate text_only_approved and suppress ALL BBC photo URLs
    job = AutomationJob.objects.create(
        workspace=ws,
        job_type=AutomationJob.JobType.RENDER_VIDEO,
        status=AutomationJob.Status.LEASED,
        payload={"video_project_id": str(project.id), "article_ids": [str(article.id)], "language": "ta"},
        idempotency_key=f"ctx-{uuid.uuid4().hex[:8]}",
        run_after=timezone.now(),
    )
    worker_client = APIClient()
    ctx = worker_client.get(
        f"/api/v1/automation/internal/jobs/{job.id}/context/",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert ctx.status_code == 200, ctx.data
    assert ctx.data["video_project"]["text_only_approved"] is True
    assert ctx.data["video_project"]["design_settings"]["background_image_url"] == ""
    assert ctx.data["articles"][0]["text_only_approved"] is True
    assert ctx.data["articles"][0]["image_url"] == ""
    assert ctx.data["articles"][0]["image_rights_status"] == "text_only_approved"
    sc_ctx = ctx.data["scenes"][0]
    assert sc_ctx["text_only_approved"] is True
    assert sc_ctx["image_url"] == ""
    assert sc_ctx["article_image_url"] == ""
    assert sc_ctx["article_url"] == ""
    assert sc_ctx["image_origin"] == "text_only_graphic"
    assert sc_ctx["image_rights_status"] == "text_only_approved"


@pytest.mark.django_db
@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False, WORKER_SERVICE_TOKEN=WORKER_TOKEN)
def test_old_bbc_mp4_stays_blocked_after_text_only_approval_while_fresh_text_only_mp4_passes():
    def _fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if str(host).lower() == "res.cloudinary.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        raise socket.gaierror(f"Unexpected DNS lookup in offline test: {host}")

    with patch("apps.core.security.socket.getaddrinfo", side_effect=_fake_getaddrinfo):
        owner, ws = _make_workspace("Text-Only Gate WS")
        article = _make_bbc_article(ws, text_only=True)
        project, _, old_mp4, _ = _make_bbc_rendered_project(ws, article)

        draft = ContentDraft.objects.create(
            workspace=ws,
            title="Energy Bill Reel",
            post_type=ContentDraft.PostType.REEL,
            language="en",
            status=ContentDraft.Status.APPROVED,
        )
        draft.articles.add(article)
        draft.media_assets.add(old_mp4)
        sched = ScheduledPost(workspace=ws, draft=draft)

        # 1. Old MP4 still attached to project (even WITHOUT invalidated_media_asset_ids) MUST be blocked
        issues_old, _ = _validate_media_and_image_rights(sched, draft, [old_mp4], is_explicitly_approved=True)
        assert any("unauthorized photograph" in i.lower() or "before text-only approval" in i.lower() for i in issues_old), issues_old

        # 2. Simulate worker registering a fresh text-only MP4 and attaching it to the draft
        job = AutomationJob.objects.create(
            workspace=ws,
            job_type=AutomationJob.JobType.RENDER_VIDEO,
            status=AutomationJob.Status.LEASED,
            payload={
                "video_project_id": str(project.id),
                "article_ids": [str(article.id)],
                "target_draft_id": str(draft.id),
                "text_only_approved": True,
                "dry_run": True,
            },
            idempotency_key=f"rerender-{uuid.uuid4().hex[:8]}",
            run_after=timezone.now(),
        )
        project.design_settings["requires_rerender"] = True
        project.design_settings["text_only_approved"] = True
        project.save(update_fields=["design_settings"])

        worker_client = APIClient()
        reg = worker_client.post(
            f"/api/v1/automation/internal/jobs/{job.id}/register-media/",
            {
                "title": "Energy Bill Reel (Text-Only)",
                "asset_type": "video",
                "url": f"https://res.cloudinary.com/demo/video/upload/textonly_{uuid.uuid4().hex[:8]}.mp4",
                "mime_type": "video/mp4",
                "license_name": "Text-Only Graphic Reel (Modern News) / TTS: edge_tts",
                "attribution_text": "BBC News | Mode: text_only_graphic",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
        )
        assert reg.status_code == 201, reg.data
        fresh_mp4 = MediaAsset.objects.get(id=reg.data["id"])

        fresh_report = {
            "text_only_mode": True,
            "text_only_scenes": 1,
            "images_rendered": 0,
            "rights_pending_count": 0,
            "image_diagnostics": [
                {
                    "scene_index": 1,
                    "source_article_id": str(article.id),
                    "origin": "text_only_graphic",
                    "source_url": "",
                    "status": "text_only_approved",
                    "downloaded": False,
                    "rendered": False,
                    "text_only_approved": True,
                    "rights_status": "text_only_approved",
                    "photo_credit": "",
                }
            ],
        }
        draft_resp = worker_client.post(
            f"/api/v1/automation/internal/jobs/{job.id}/create-draft/",
            {
                "title": "Energy Bill Reel",
                "post_type": "reel",
                "language": "en",
                "article_ids": [str(article.id)],
                "media_asset_ids": [str(fresh_mp4.id)],
                "target_draft_id": str(draft.id),
                "dry_run": True,
                "ffprobe_report": fresh_report,
            },
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
        )
        assert draft_resp.status_code == 201, draft_resp.data
        assert draft_resp.data["draft_id"] == str(draft.id)

        draft.refresh_from_db()
        project.refresh_from_db()
        assert list(draft.media_assets.values_list("id", flat=True)) == [fresh_mp4.id]
        assert project.output_media_id == fresh_mp4.id
        assert not project.design_settings.get("requires_rerender")
        assert str(old_mp4.id) in (project.design_settings.get("invalidated_media_asset_ids") or [])

        # 3. Old invalidated MP4 MUST STILL be blocked even though project.output_media is now fresh_mp4
        issues_stale, _ = _validate_media_and_image_rights(sched, draft, [old_mp4], is_explicitly_approved=True)
        assert any("outdated video blocked" in i.lower() or "invalidated" in i.lower() for i in issues_stale), issues_stale

        # 4. Fresh text-only MP4 passes image rights preflight cleanly
        issues_fresh, media_ok = _validate_media_and_image_rights(sched, draft, [fresh_mp4], is_explicitly_approved=True)
        assert media_ok is True, issues_fresh
        assert issues_fresh == [], issues_fresh


def test_video_worker_disables_all_downloads_and_og_lookups_for_text_only_scenes(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from workers import video_worker

    fake_context = {
        "workspace": {"id": "ws-1", "name": "IsmaNews", "automation_mode": "approval"},
        "brand_kit": {"brand_name": "IsmaNews", "default_hashtags": ["#news"]},
        "articles": [
            {
                "id": "art-1",
                "title": "BBC Story",
                "publisher_name": "BBC News",
                "category": "politics",
                "canonical_url": "https://www.bbc.com/news/articles/123",
                "image_url": "https://ichef.bbci.co.uk/news/1024/bbc_leak.jpg",
                "image_license": "BBC — verify editorial rights",
                "image_rights_status": "text_only_approved",
                "text_only_approved": True,
            }
        ],
        "video_project": {
            "id": "vp-1",
            "title": "Text-Only Tamil Reel",
            "language": "ta",
            "template_id": "modern_news",
            "text_only_approved": True,
            "design_settings": {
                "text_only_approved": True,
                "background_image_url": "https://ichef.bbci.co.uk/news/1024/bg_leak.jpg",
                "scene_image_overrides": {"sc-1": "https://ichef.bbci.co.uk/news/1024/override_leak.jpg"},
            },
            "narration_script": "நாடாளுமன்றத்தில் இன்று புதிய எரிசக்தி மசோதா குறித்து விவாதம் தொடங்கியது.",
        },
        "scenes": [
            {
                "id": "sc-1",
                "order_index": 1,
                "source_article_id": "art-1",
                "headline": "நாடாளுமன்றத்தில் புதிய எரிசக்தி மசோதா",
                "on_screen_text": "விவாதம் தொடங்கியது",
                "narration_text": "நாடாளுமன்றத்தில் இன்று புதிய எரிசக்தி மசோதா குறித்து விவாதம் தொடங்கியது.",
                "source_credit": "BBC News",
                "category": "politics",
                "image_url": "https://ichef.bbci.co.uk/news/1024/scene_leak.jpg",
                "article_image_url": "https://ichef.bbci.co.uk/news/1024/art_leak.jpg",
                "article_url": "https://www.bbc.com/news/articles/123",
                "image_origin": "article_image",
                "image_rights_status": "rights_pending",
                "text_only_approved": True,
            }
        ],
        "voice_config": {"provider": "edge_tts", "language": "ta", "voice_id": "ta-IN-PallaviNeural"},
    }

    fake_client = MagicMock()
    fake_client.fetch_job_context.return_value = fake_context
    fake_client.register_media_asset.return_value = {"id": "media-new"}
    fake_client.create_draft_and_schedule.return_value = {"draft_id": "draft-1"}

    fake_tts = MagicMock()
    fake_tts.synthesize.return_value = MagicMock(
        provider_name="edge_tts",
        voice_id="ta-IN-PallaviNeural",
        duration_seconds=5.0,
        word_timings=[],
    )

    stage_bg_args = []
    cinematic_overlay_calls = []
    cinematic_cta_calls = []
    cinematic_clip_calls = []

    def fake_cinematic_photo(output_path: Path, **kwargs):
        stage_bg_args.append(kwargs.get("background_image_path"))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"PNG")
        return output_path, False, (0, 0), "editorial_backdrop"

    def fake_cinematic_overlay(output_path: Path, **kwargs):
        cinematic_overlay_calls.append(kwargs)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"PNG")
        return output_path

    def fake_cinematic_cta(output_path: Path, **kwargs):
        cinematic_cta_calls.append(kwargs)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"PNG")
        return output_path

    def fake_cinematic_clip(photo_png: Path, overlay_png: Path, out_mp4: Path, **kwargs):
        cinematic_clip_calls.append(kwargs)
        out_mp4.write_bytes(b"MP4")

    monkeypatch.delenv("LICENSED_BGM_URL", raising=False)
    with (
        patch.object(
            video_worker,
            "_require_cloudinary_config",
            return_value={"cloud_name": "demo", "api_key": "test-key", "api_secret": "test-secret"},
        ),
        patch.object(
            video_worker,
            "_try_download_diag",
            return_value=(None, "", "fallback_no_url", ""),
        ) as mock_dl_diag,
        patch.object(video_worker, "download_secure_asset") as mock_secure_dl,
        patch.object(video_worker, "inspect_and_normalize_image") as mock_norm,
        patch.object(video_worker, "fetch_og_image_candidates") as mock_og,
        patch.object(video_worker, "get_tts_provider", return_value=fake_tts),
        patch.object(video_worker, "render_cinematic_photo_layer", side_effect=fake_cinematic_photo),
        patch.object(video_worker, "render_cinematic_overlay_layer", side_effect=fake_cinematic_overlay),
        patch.object(video_worker, "render_cinematic_cta_overlay_layer", side_effect=fake_cinematic_cta),
        patch.object(video_worker, "_render_cinematic_scene_clip", side_effect=fake_cinematic_clip),
        patch.object(video_worker, "render_media_stage_layer", side_effect=AssertionError("Legacy boxed stage should not run in cinematic mode")),
        patch.object(video_worker, "render_closing_card_layers", side_effect=AssertionError("Legacy closing card should not run in cinematic mode")),
        patch.object(video_worker, "_join_scene_clips", return_value=5.0),
        patch.object(video_worker, "_mux_final_broadcast_mp4", lambda **kw: kw["final_mp4"].write_bytes(b"MP4")),
        patch.object(
            video_worker,
            "validate_video_with_ffprobe",
            return_value={"duration": 5.0, "width": 1080, "height": 1920, "file_size_bytes": 12345},
        ),
        patch.object(video_worker, "upload_to_cloudinary", return_value={"secure_url": "https://res.cloudinary.com/demo/video/upload/to.mp4", "public_id": "to"}),
        patch.object(video_worker, "_verify_public_video_url"),
    ):
        video_worker._process_video_job(
            fake_client,
            {
                "id": "job-text-only-1",
                "payload": {"video_project_id": "vp-1", "language": "ta", "dry_run": True, "text_only_approved": True},
            },
        )

    # Zero non-empty asset downloads, zero Open Graph lookups, zero image normalizations, and cinematic layer ALWAYS rendered without photo!
    non_empty_dl_urls = [c.args[0] for c in mock_dl_diag.call_args_list if c.args and str(c.args[0] or "").strip()]
    assert non_empty_dl_urls == [], non_empty_dl_urls
    mock_secure_dl.assert_not_called()
    mock_norm.assert_not_called()
    mock_og.assert_not_called()
    assert stage_bg_args == [None]
    assert len(cinematic_overlay_calls) == 1
    assert cinematic_overlay_calls[0]["mandatory_credit"] == ""
    assert len(cinematic_cta_calls) == 1
    assert len(cinematic_clip_calls) == 1
    assert cinematic_clip_calls[0]["stage_is_video"] is False
    fake_client.complete.assert_called_once()
    assert fake_client.complete.call_args.args[0] == "job-text-only-1"
    assert fake_client.complete.call_args.kwargs["succeeded"] is True
    assert fake_client.complete.call_args.kwargs["result"]["closing_card"] is False

    sent_draft_payload = fake_client.create_draft_and_schedule.call_args.args[1]
    report = sent_draft_payload["ffprobe_report"]
    assert report["cinematic_fullscreen"] is True
    assert report["layout_mode"] == "cinematic_fullscreen"
    assert report["outro_card_enabled"] is False
    assert report["follow_cta_overlay"] is True
    assert report["photo_fit_modes"] == ["editorial_backdrop"]
    assert report["text_only_mode"] is True
    assert report["images_rendered"] == 0
    assert report["rights_pending_count"] == 0
    diag = report["image_diagnostics"][0]
    assert diag["origin"] == "text_only_graphic"
    assert diag["status"] == "text_only_approved"
    assert diag["rights_status"] == "text_only_approved"
    assert diag["rendered"] is False
    assert diag["downloaded"] is False
    assert diag["source_url"] == ""
    assert diag["photo_credit"] == ""
