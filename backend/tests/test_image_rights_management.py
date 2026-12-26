"""
Regression tests for Image Rights Management across News Editorial, Video Studio,
Worker automation, and Instagram publishing preflight.

Safe by design: DRY_RUN stays True and ALLOW_LIVE_PUBLISHING stays False.
Run locally with: pytest backend/tests/test_image_rights_management.py -v
"""
from __future__ import annotations

import io
import uuid
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.analytics.models import AuditLog
from apps.instagram.client import _validate_media_and_image_rights
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.news.rights import (
    check_article_rights_for_publishing,
    clear_video_rerender_flag,
    get_article_effective_rights_status,
    validate_permission_evidence,
)
from apps.publishing.models import ContentDraft, ScheduledPost
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject, VideoScene
from apps.workspaces.models import Workspace, WorkspaceMember


def _make_workspace_with_role(
    name: str,
    role: str = WorkspaceMember.Role.OWNER,
    *,
    existing_ws: Workspace | None = None,
) -> tuple[User, Workspace]:
    user = User.objects.create_user(
        email=f"rights-{uuid.uuid4().hex[:8]}@example.com",
        password="strong-password-123!",
    )
    if existing_ws is None:
        ws = Workspace.objects.create(
            name=name,
            owner=user,
            automation_mode=Workspace.AutomationMode.APPROVAL,
        )
    else:
        ws = existing_ws
    WorkspaceMember.objects.create(workspace=ws, user=user, role=role)
    return user, ws


def _make_source(ws: Workspace) -> NewsSource:
    return NewsSource.objects.create(
        workspace=ws,
        name="Test Desk",
        url=f"https://news.example/{uuid.uuid4().hex[:6]}/rss.xml",
        source_type=NewsSource.SourceType.RSS,
        language="en",
    )


def _make_article(
    ws: Workspace,
    src: NewsSource,
    *,
    title: str = "Budget Session Begins",
    image_url: str = "",
    image_license: str = "",
    image_rights_status: str = "",
    image_source: str = "",
    image_credit: str = "",
    image_license_type: str = "",
    image_permission_evidence: str = "",
    approved_by: User | None = None,
) -> NewsArticle:
    now = timezone.now()
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=title,
        canonical_url=f"https://news.example/{uuid.uuid4().hex[:10]}",
        content_hash=f"hash-{uuid.uuid4().hex[:16]}",
        publisher_name="Test Desk",
        category="politics",
        language="en",
        published_at=now,
        image_url=image_url,
        image_source=image_source,
        image_credit=image_credit,
        image_license=image_license,
        image_license_type=image_license_type,
        image_permission_evidence=image_permission_evidence,
        image_rights_status=image_rights_status,
        image_rights_approved_by=approved_by,
        image_rights_approved_at=now if approved_by else None,
        editorial_status=NewsArticle.EditorialStatus.APPROVED,
        verification_status=NewsArticle.VerificationStatus.APPROVED,
    )


def _make_png_bytes(width: int = 320, height: int = 200) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(30, 80, 140))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_rendered_project(ws: Workspace, article: NewsArticle, *, rights_status: str = "authorized") -> tuple[VideoProject, VideoScene, MediaAsset]:
    video_asset = MediaAsset.objects.create(
        workspace=ws,
        title="Rendered Reel",
        asset_type=MediaAsset.AssetType.VIDEO,
        url=f"https://res.cloudinary.com/demo/video/upload/{uuid.uuid4().hex[:8]}.mp4",
        mime_type="video/mp4",
        license_name="Owned studio production",
    )
    project = VideoProject.objects.create(
        workspace=ws,
        title="Reel Project",
        video_type="single",
        language="en",
        status=VideoProject.Status.COMPLETED,
        progress_percent=100,
        output_media=video_asset,
        ffprobe_report={
            "image_diagnostics": [
                {
                    "scene_index": 1,
                    "source_article_id": str(article.id),
                    "source_url": article.image_url,
                    "status": "rendered",
                    "rendered": True,
                    "rights_status": rights_status,
                }
            ]
        },
    )
    project.source_articles.add(article)
    scene = VideoScene.objects.create(
        project=project,
        source_article=article,
        order_index=1,
        headline=article.title,
        narration_text="Narration line.",
        source_credit=article.image_credit or "Initial Credit",
    )
    return project, scene, video_asset


def test_validate_permission_evidence_blocks_unsafe_schemes():
    ok, _, err = validate_permission_evidence("")
    assert not ok and err
    for bad in ("javascript:alert(1)", "data:text/html,hi", "vbscript:x", "file:///etc/passwd", "https://user:pass@example.com/license"):
        ok, _, _ = validate_permission_evidence(bad)
        assert not ok, f"Expected unsafe evidence to be rejected: {bad}"
    ok, cleaned, _ = validate_permission_evidence("https://commons.wikimedia.org/wiki/File:Example.jpg")
    assert ok and cleaned.startswith("https://")
    ok, cleaned, _ = validate_permission_evidence("Publisher email permission ref #2026-44")
    assert ok and "#2026-44" in cleaned


@pytest.mark.django_db
def test_retry_image_never_auto_approves_and_invalidates_prior_rights():
    owner, ws = _make_workspace_with_role("Rights Retry WS")
    src = _make_source(ws)
    art = _make_article(
        ws,
        src,
        image_url="https://old.example/photo.jpg",
        image_rights_status="approved",
        image_credit="Original Photographer",
        image_license_type="owned",
        image_permission_evidence="Studio shoot #12",
        approved_by=owner,
    )
    project, _, _ = _make_rendered_project(ws, art)

    client = APIClient()
    client.force_authenticate(user=owner)

    with patch("apps.news.urls.resolve_article_image") as mock_resolve:
        mock_resolve.return_value = {
            "status": "found",
            "image_url": "https://new.example/og-photo.jpg",
            "image_license": "Open Graph (Test Desk) — verify editorial rights",
            "origin": "og_image",
            "rights_status": "rights_pending",
            "reason": "",
            "dimensions": "1200x675",
        }
        resp = client.post(f"/api/v1/news/{art.id}/retry-image/", {"force": True}, format="json")

    assert resp.status_code == 200, resp.data
    art.refresh_from_db()
    project.refresh_from_db()
    assert art.image_url == "https://new.example/og-photo.jpg"
    assert art.image_rights_status == "rights_pending"
    assert art.image_rights_approved_by_id is None
    assert art.image_rights_approved_at is None
    assert art.image_permission_evidence == ""
    assert project.design_settings.get("requires_rerender") is True
    assert AuditLog.objects.filter(workspace=ws, target_id=str(art.id), action="news_image_replaced").exists()


@pytest.mark.django_db
def test_replace_image_and_patch_url_invalidate_approval_and_flag_rerender():
    owner, ws = _make_workspace_with_role("Rights Replace WS")
    src = _make_source(ws)
    art = _make_article(
        ws,
        src,
        image_url="https://approved.example/original.jpg",
        image_rights_status="approved",
        image_credit="Licensed Agency",
        image_license_type="licensed_agency",
        image_permission_evidence="Invoice #9921",
        approved_by=owner,
    )
    project, scene, _ = _make_rendered_project(ws, art)

    client = APIClient()
    client.force_authenticate(user=owner)

    with patch("apps.news.urls.validate_external_url", side_effect=lambda u, **kw: u):
        resp = client.post(
            f"/api/v1/news/{art.id}/replace-image/",
            {
                "image_url": "https://replacement.example/updated.jpg",
                "image_source": "manual_url",
                "credit": "Photo by New Desk",
            },
            format="json",
        )
    assert resp.status_code == 200, resp.data
    art.refresh_from_db()
    project.refresh_from_db()
    scene.refresh_from_db()
    assert art.image_rights_status == "rights_pending"
    assert art.image_rights_approved_by_id is None
    assert art.image_credit == "Photo by New Desk"
    assert scene.source_credit == "Photo by New Desk"
    assert project.design_settings.get("requires_rerender") is True
    assert AuditLog.objects.filter(workspace=ws, target_id=str(art.id), action="news_image_replaced").exists()

    # Clear flag to simulate a completed re-render, then verify PATCH image_url also invalidates
    clear_video_rerender_flag(project)
    project.refresh_from_db()
    assert not project.design_settings.get("requires_rerender")

    art.image_rights_status = "approved"
    art.image_rights_approved_by = owner
    art.image_rights_approved_at = timezone.now()
    art.image_license_type = "owned"
    art.image_permission_evidence = "Shoot #77"
    art.save()

    with patch("apps.news.urls.validate_external_url", side_effect=lambda u, **kw: u):
        patch_resp = client.patch(
            f"/api/v1/news/{art.id}/",
            {"image_url": "https://patched.example/third.jpg"},
            format="json",
        )
    assert patch_resp.status_code == 200, patch_resp.data
    art.refresh_from_db()
    project.refresh_from_db()
    assert art.image_rights_status == "rights_pending"
    assert art.image_rights_approved_by_id is None
    assert project.design_settings.get("requires_rerender") is True
    assert AuditLog.objects.filter(workspace=ws, target_id=str(art.id), action="news_image_rights_invalidated").exists()


@pytest.mark.django_db
def test_upload_photo_requires_reapproval_and_clears_text_only():
    owner, ws = _make_workspace_with_role("Rights Upload WS")
    src = _make_source(ws)
    art = _make_article(ws, src, image_url="")
    art.text_only_approved = True
    art.text_only_reason = "No photo initially"
    art.image_rights_status = "text_only_approved"
    art.save()
    project, _, _ = _make_rendered_project(ws, art)

    client = APIClient()
    client.force_authenticate(user=owner)

    png_file = SimpleUploadedFile("licensed.png", _make_png_bytes(), content_type="image/png")
    with (
        patch("apps.news.urls._configure_cloudinary", return_value=True),
        patch(
            "apps.news.urls.cloudinary.uploader.upload",
            return_value={
                "secure_url": "https://res.cloudinary.com/demo/image/upload/licensed.png",
                "public_id": "licensed",
                "width": 320,
                "height": 200,
            },
        ),
    ):
        resp = client.post(
            f"/api/v1/news/{art.id}/upload-photo/",
            {"file": png_file, "credit": "Staff Photographer"},
            format="multipart",
        )

    assert resp.status_code == 201, resp.data
    art.refresh_from_db()
    project.refresh_from_db()
    assert art.image_url == "https://res.cloudinary.com/demo/image/upload/licensed.png"
    assert art.image_rights_status == "rights_pending"
    assert art.text_only_approved is False
    assert project.design_settings.get("requires_rerender") is True
    assert AuditLog.objects.filter(workspace=ws, target_id=str(art.id), action="news_image_uploaded").exists()


@pytest.mark.django_db
def test_approve_image_rights_validates_required_fields_and_syncs_scene():
    owner, ws = _make_workspace_with_role("Rights Approve WS")
    src = _make_source(ws)
    art = _make_article(
        ws,
        src,
        image_url="https://res.cloudinary.com/demo/image/upload/story.png",
        image_rights_status="rights_pending",
        image_source="manual_upload",
    )
    asset = MediaAsset.objects.create(
        workspace=ws,
        title="Story photo",
        asset_type=MediaAsset.AssetType.IMAGE,
        url=art.image_url,
        mime_type="image/png",
    )
    _, scene, _ = _make_rendered_project(ws, art, rights_status="rights_pending")

    client = APIClient()
    client.force_authenticate(user=owner)

    # Missing confirmation
    r1 = client.post(
        f"/api/v1/news/{art.id}/approve-image-rights/",
        {
            "decision": "approve",
            "license_type": "publisher_permission",
            "attribution": "Photo by Jane Doe",
            "permission_evidence": "Email ref #881",
            "confirmed": False,
        },
        format="json",
    )
    assert r1.status_code == 400

    # Unsafe permission evidence URL
    r2 = client.post(
        f"/api/v1/news/{art.id}/approve-image-rights/",
        {
            "decision": "approve",
            "license_type": "publisher_permission",
            "attribution": "Photo by Jane Doe",
            "permission_evidence": "javascript:alert(1)",
            "confirmed": True,
        },
        format="json",
    )
    assert r2.status_code == 400

    # Missing attribution
    r3 = client.post(
        f"/api/v1/news/{art.id}/approve-image-rights/",
        {
            "decision": "approve",
            "license_type": "publisher_permission",
            "attribution": "",
            "permission_evidence": "Email ref #881",
            "confirmed": True,
        },
        format="json",
    )
    assert r3.status_code == 400

    # Valid approval
    r4 = client.post(
        f"/api/v1/news/{art.id}/approve-image-rights/",
        {
            "decision": "approve",
            "license_type": "publisher_permission",
            "attribution": "Photo by Jane Doe / Test Desk",
            "permission_evidence": "https://news.example/permissions/881",
            "confirmed": True,
        },
        format="json",
    )
    assert r4.status_code == 200, r4.data
    art.refresh_from_db()
    asset.refresh_from_db()
    scene.refresh_from_db()
    assert get_article_effective_rights_status(art) == "authorized"
    assert art.image_rights_approved_by_id == owner.id
    assert asset.attribution_text == "Photo by Jane Doe / Test Desk"
    assert scene.source_credit == "Photo by Jane Doe / Test Desk"
    assert AuditLog.objects.filter(workspace=ws, target_id=str(art.id), action="news_image_rights_approved").exists()


@pytest.mark.django_db
def test_unauthorized_roles_cross_workspace_and_patch_tampering_blocked():
    owner, ws = _make_workspace_with_role("Rights Auth WS")
    viewer, _ = _make_workspace_with_role("Rights Auth WS", role=WorkspaceMember.Role.VIEWER, existing_ws=ws)
    outsider, _ = _make_workspace_with_role("Other WS")
    src = _make_source(ws)
    art = _make_article(ws, src, image_url="https://news.example/p.jpg", image_rights_status="rights_pending")

    # Viewer cannot approve or replace
    viewer_client = APIClient()
    viewer_client.force_authenticate(user=viewer)
    assert viewer_client.post(f"/api/v1/news/{art.id}/approve-image-rights/", {"decision": "approve", "confirmed": True}, format="json").status_code == 403
    assert viewer_client.post(f"/api/v1/news/{art.id}/replace-image/", {"image_url": "https://evil.example/a.jpg"}, format="json").status_code == 403

    # Cross-workspace user cannot see or modify
    outsider_client = APIClient()
    outsider_client.force_authenticate(user=outsider)
    assert outsider_client.post(f"/api/v1/news/{art.id}/approve-image-rights/", {"decision": "approve", "confirmed": True}, format="json").status_code in {403, 404}
    assert outsider_client.get(f"/api/v1/news/{art.id}/image-rights-audit/").status_code in {403, 404}

    # Owner cannot bypass approval workflow by PATCHing read-only rights fields directly
    owner_client = APIClient()
    owner_client.force_authenticate(user=owner)
    patch_resp = owner_client.patch(
        f"/api/v1/news/{art.id}/",
        {
            "image_rights_status": "approved",
            "image_rights_approved_by": str(owner.id),
            "text_only_approved": True,
        },
        format="json",
    )
    assert patch_resp.status_code == 200, patch_resp.data
    art.refresh_from_db()
    assert art.image_rights_status == "rights_pending"
    assert art.image_rights_approved_by_id is None
    assert art.text_only_approved is False


@pytest.mark.django_db
@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
def test_publishing_preflight_blocks_pending_rejected_and_rerender_allows_approved_and_text_only():
    owner, ws = _make_workspace_with_role("Rights Publish Gate WS")
    src = _make_source(ws)

    # 1. Pending rights -> blocked
    pending_art = _make_article(
        ws,
        src,
        image_url="https://news.example/pending.jpg",
        image_rights_status="rights_pending",
    )
    vp_pending, _, video_asset = _make_rendered_project(ws, pending_art, rights_status="authorized")
    draft = ContentDraft.objects.create(
        workspace=ws,
        title="Pending Rights Draft",
        post_type=ContentDraft.PostType.REEL,
        language="en",
        status=ContentDraft.Status.APPROVED,
    )
    draft.articles.add(pending_art)
    draft.media_assets.add(video_asset)
    sched = ScheduledPost(workspace=ws, draft=draft)

    issues, _ = _validate_media_and_image_rights(sched, draft, [video_asset], is_explicitly_approved=True)
    assert any("unresolved" in i.lower() or "rights" in i.lower() for i in issues)

    # 2. Approved rights, but requires_rerender=True -> blocked
    pending_art.image_rights_status = "approved"
    pending_art.image_license_type = "owned"
    pending_art.image_credit = "Studio Staff"
    pending_art.image_permission_evidence = "Shoot #10"
    pending_art.image_rights_approved_by = owner
    pending_art.image_rights_approved_at = timezone.now()
    pending_art.save()

    vp_pending.design_settings = {"requires_rerender": True, "rerender_reason": "Source photo changed."}
    vp_pending.save(update_fields=["design_settings"])
    issues_rerender, _ = _validate_media_and_image_rights(sched, draft, [video_asset], is_explicitly_approved=True)
    assert any("source photo changed" in i.lower() or "re-render" in i.lower() for i in issues_rerender)

    # 3. After re-render clears flag and rights are approved -> passes
    clear_video_rerender_flag(vp_pending)
    issues_ok, media_ok = _validate_media_and_image_rights(sched, draft, [video_asset], is_explicitly_approved=True)
    assert media_ok is True
    assert issues_ok == []

    # 4. Rejected rights -> blocked even if previously rendered
    pending_art.image_rights_status = "rejected"
    pending_art.save(update_fields=["image_rights_status"])
    issues_rej, _ = _validate_media_and_image_rights(sched, draft, [video_asset], is_explicitly_approved=True)
    assert any("rejected" in i.lower() for i in issues_rej)

    # 5. Explicitly approved text-only coverage -> allowed without photo
    text_art = _make_article(ws, src, image_url="")
    text_art.text_only_approved = True
    text_art.text_only_reason = "No authorized press photo available"
    text_art.text_only_approved_by = owner
    text_art.text_only_approved_at = timezone.now()
    text_art.image_rights_status = "text_only_approved"
    text_art.save()
    ok_text, err_text = check_article_rights_for_publishing(text_art)
    assert ok_text and err_text == ""
