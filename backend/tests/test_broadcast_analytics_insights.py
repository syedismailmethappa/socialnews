"""
Regression tests for Broadcast Analytics real Instagram Graph API insights.

All Meta Graph API HTTP calls are mocked — no live network calls or production writes.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsSnapshot
from apps.analytics.services import (
    FACEBOOK_LOGIN_INSIGHTS_SCOPE,
    INSTAGRAM_LOGIN_INSIGHTS_SCOPE,
    build_analytics_overview,
    build_reauth_scopes,
    diagnose_insights_permissions,
    sync_instagram_insights,
)
from apps.instagram.client import InstagramAPIError, InstagramGraphClient
from apps.instagram.models import InstagramAccount
from apps.publishing.models import ContentDraft, PublishedPost
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

User = get_user_model()
FAKE_SECRET_TOKEN = "IGQWRP_SUPER_SECRET_TEST_TOKEN_DO_NOT_LEAK"


def _make_workspace_with_user(
    email: str,
    role: str = WorkspaceMember.Role.OWNER,
    workspace: Workspace | None = None,
):
    user = User.objects.create_user(email=email, password="StrongPassword123!")
    if workspace is None:
        workspace = Workspace.objects.create(name="IsmaNEWS Analytics WS", owner=user)
        BrandKit.objects.create(workspace=workspace, brand_name=workspace.name)
    WorkspaceMember.objects.create(workspace=workspace, user=user, role=role)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_WORKSPACE_ID=str(workspace.id))
    return user, workspace, client


def _make_instagram_account(
    workspace: Workspace,
    *,
    login_mode: str = InstagramAccount.LoginMode.INSTAGRAM_LOGIN,
    granted_scopes: list[str] | None = None,
    status: str = InstagramAccount.Status.CONNECTED,
    expires_delta_days: int = 30,
) -> InstagramAccount:
    acc = InstagramAccount(
        workspace=workspace,
        ig_user_id=f"17841400{uuid.uuid4().hex[:8]}",
        username="ismanews.tamil",
        login_mode=login_mode,
        granted_scopes=(
            list(granted_scopes)
            if granted_scopes is not None
            else ["instagram_business_basic", "instagram_business_content_publish", INSTAGRAM_LOGIN_INSIGHTS_SCOPE]
        ),
        status=status,
        can_publish=True,
        token_expires_at=timezone.now() + timedelta(days=expires_delta_days),
        last_verified_at=timezone.now(),
    )
    acc.set_access_token(FAKE_SECRET_TOKEN)
    acc.save()
    return acc


def _make_published_post(
    workspace: Workspace,
    account: InstagramAccount,
    *,
    post_type: str = ContentDraft.PostType.REEL,
    title: str = "தமிழ் செய்தி ரீல்",
    days_ago: int = 1,
    ig_media_id: str | None = None,
) -> PublishedPost:
    draft = ContentDraft.objects.create(
        workspace=workspace,
        title=title,
        post_type=post_type,
        language="ta",
        caption=f"{title} #IsmaNEWS",
        status=ContentDraft.Status.PUBLISHED,
    )
    media_id = f"ig_{uuid.uuid4().hex[:14]}" if ig_media_id is None else ig_media_id
    return PublishedPost.objects.create(
        workspace=workspace,
        draft=draft,
        instagram_account=account,
        post_type=post_type,
        ig_media_id=media_id,
        ig_container_id=f"cnt_{uuid.uuid4().hex[:10]}",
        permalink=f"https://www.instagram.com/reel/{media_id}/" if post_type == ContentDraft.PostType.REEL else f"https://www.instagram.com/p/{media_id}/",
        published_at=timezone.now() - timedelta(days=days_ago),
    )


def test_parse_insights_payload_preserves_zero_and_null_and_total_value():
    payload = {
        "data": [
            {"name": "views", "total_value": {"value": 1250}},
            {"name": "reach", "values": [{"value": 0}]},
            {"name": "likes", "values": [{"value": 84}]},
            {"name": "comments", "values": [{"value": None}]},
            {"name": "saved", "total_value": {"value": 0}},
            {"name": "shares", "values": [{"value": "bad-value"}]},
        ]
    }
    parsed = InstagramGraphClient._parse_insights_payload(payload)
    assert parsed == {
        "views": 1250,
        "reach": 0,
        "likes": 84,
        "comments": None,
        "saved": 0,
        "shares": None,
    }


def test_diagnose_permissions_by_login_mode_and_preserve_publishing_scopes():
    ig_scopes = build_reauth_scopes(
        InstagramAccount.LoginMode.INSTAGRAM_LOGIN,
        ["instagram_business_basic", "instagram_business_content_publish"],
        include_insights=True,
    )
    assert "instagram_business_basic" in ig_scopes
    assert "instagram_business_content_publish" in ig_scopes
    assert INSTAGRAM_LOGIN_INSIGHTS_SCOPE in ig_scopes

    fb_scopes = build_reauth_scopes(
        InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        ["instagram_basic", "instagram_content_publish"],
        include_insights=True,
    )
    assert "instagram_basic" in fb_scopes
    assert "instagram_content_publish" in fb_scopes
    assert "pages_show_list" in fb_scopes
    assert "pages_read_engagement" in fb_scopes
    assert FACEBOOK_LOGIN_INSIGHTS_SCOPE in fb_scopes


@pytest.mark.django_db
def test_sync_and_overview_persist_real_metrics_preserve_zero_and_rank_top_reels():
    cache.clear()
    _, ws, _ = _make_workspace_with_user("analytics-sync@ismanews.test")
    acc = _make_instagram_account(ws)
    reel_low = _make_published_post(ws, acc, post_type=ContentDraft.PostType.REEL, title="Reel Low", days_ago=2)
    reel_top = _make_published_post(ws, acc, post_type=ContentDraft.PostType.REEL, title="Reel Top", days_ago=1)
    img_post = _make_published_post(ws, acc, post_type=ContentDraft.PostType.IMAGE, title="Image Post", days_ago=1)
    old_reel = _make_published_post(ws, acc, post_type=ContentDraft.PostType.REEL, title="Old Reel", days_ago=45)

    def fake_media_insights(self, media_id, metrics):
        if media_id == reel_top.ig_media_id:
            return {"views": 5000, "reach": 2500, "likes": 200, "comments": 20, "saved": 30, "shares": 50}
        if media_id == reel_low.ig_media_id:
            return {"views": 400, "reach": 200, "likes": 0, "comments": 0, "saved": 0, "shares": 0}
        if media_id == img_post.ig_media_id:
            return {"views": None, "reach": 600, "likes": 30, "comments": 3, "saved": 5, "shares": 2}
        return {"views": 9999, "reach": 9999, "likes": 999, "comments": 99, "saved": 99, "shares": 99}

    with (
        patch.object(InstagramGraphClient, "get_account_profile_metrics", return_value={"followers_count": 1420}),
        patch.object(InstagramGraphClient, "get_account_insights", return_value={"views": 6200, "reach": 3300}),
        patch.object(InstagramGraphClient, "get_media_insights", autospec=True, side_effect=fake_media_insights),
    ):
        res = sync_instagram_insights(ws, days=30, force=True)

    assert res["synced"] is True
    assert res["account_synced"] is True
    assert res["media_synced"] == 3
    assert FAKE_SECRET_TOKEN not in str(res)

    acct_snap = AnalyticsSnapshot.objects.get(workspace=ws, published_post__isnull=True)
    assert acct_snap.followers_count == 1420
    assert acct_snap.views == 6200
    assert acct_snap.reach == 3300

    low_snap = AnalyticsSnapshot.objects.get(workspace=ws, published_post=reel_low)
    assert low_snap.likes == 0
    assert low_snap.comments == 0
    assert low_snap.saves == 0
    assert low_snap.shares == 0

    assert not AnalyticsSnapshot.objects.filter(workspace=ws, published_post=old_reel).exists()

    overview = build_analytics_overview(ws, days=30, post_type="all", use_cache=False)
    assert overview["published_reels_count"] == 3
    assert overview["published_images_count"] == 1
    assert overview["account_insights"]["followers_count"] == 1420
    assert overview["top_reels"][0]["published_post_id"] == str(reel_top.id)
    assert overview["top_reels"][1]["published_post_id"] == str(reel_low.id)
    assert overview["top_reels"][1]["likes"] == 0
    assert overview["top_reels"][1]["engagement_rate"] == 0.0
    assert overview["summary"]["reel_views"] == 5400
    assert overview["summary"]["total_engagement"] == 340
    assert overview["summary"]["engagement_rate"] == round((340 / 3300) * 100.0, 2)

    img_row = next(r for r in overview["media_performance"] if r["published_post_id"] == str(img_post.id))
    assert img_row["views"] is None
    assert img_row["status"] == "partial"
    assert "views" in img_row["unavailable_metrics"]

    # Date filter & post_type filter
    reels_only = build_analytics_overview(ws, days=30, post_type="reel", use_cache=False)
    assert all(item["post_type"] == "reel" for item in reels_only["media_performance"])
    assert len(reels_only["media_performance"]) == 2

    # Unsynced / missing data stays None (not 0)
    _, ws_empty, _ = _make_workspace_with_user("empty-ws@ismanews.test")
    empty_overview = build_analytics_overview(ws_empty, days=30, use_cache=False)
    assert empty_overview["account_insights"]["reach"] is None
    assert empty_overview["summary"]["reel_views"] is None
    assert empty_overview["summary"]["engagement_rate"] is None


@pytest.mark.django_db
def test_sync_unsupported_metric_fallback_keeps_views_none():
    cache.clear()
    _, ws, _ = _make_workspace_with_user("fallback@ismanews.test")
    acc = _make_instagram_account(ws)
    post = _make_published_post(ws, acc, post_type=ContentDraft.PostType.IMAGE)

    def flaky_media(self, media_id, metrics):
        if "views" in metrics:
            raise InstagramAPIError(
                "(#100) Metric views is not supported for this media",
                status_code=400,
                error_code=100,
            )
        return {"reach": 500, "likes": 25, "comments": 4, "saved": 6, "shares": 1}

    with (
        patch.object(InstagramGraphClient, "get_account_profile_metrics", return_value={"followers_count": 300}),
        patch.object(InstagramGraphClient, "get_account_insights", return_value={"views": None, "reach": 500}),
        patch.object(InstagramGraphClient, "get_media_insights", autospec=True, side_effect=flaky_media),
    ):
        res = sync_instagram_insights(ws, days=30, force=True)

    assert res["media_synced"] == 1
    snap = AnalyticsSnapshot.objects.get(workspace=ws, published_post=post)
    assert snap.views is None
    assert snap.reach == 500
    assert snap.likes == 25


@pytest.mark.django_db
def test_sync_rate_limit_stops_batch_and_uses_cooldown_cache():
    cache.clear()
    _, ws, _ = _make_workspace_with_user("ratelimit@ismanews.test")
    acc = _make_instagram_account(ws)
    _make_published_post(ws, acc, title="Post 1")
    _make_published_post(ws, acc, title="Post 2")

    calls = {"count": 0}

    def rate_limited_media(self, media_id, metrics):
        calls["count"] += 1
        raise InstagramAPIError("User request limit reached", status_code=429, error_code=17, error_class="rate_limit")

    with (
        patch.object(InstagramGraphClient, "get_account_profile_metrics", return_value={"followers_count": 100}),
        patch.object(InstagramGraphClient, "get_account_insights", return_value={"views": 10, "reach": 10}),
        patch.object(InstagramGraphClient, "get_media_insights", autospec=True, side_effect=rate_limited_media),
    ):
        first = sync_instagram_insights(ws, days=30, force=True)
        second = sync_instagram_insights(ws, days=30, force=True)

    assert first["rate_limited"] is True
    assert first["status"] == "rate_limited"
    assert calls["count"] == 1  # Stopped batch immediately on 429
    assert second["cached"] is True
    assert second["rate_limited"] is True
    assert calls["count"] == 1  # Cooldown blocked repeat Meta call


@pytest.mark.django_db
def test_sync_non_forced_uses_cache_window():
    cache.clear()
    _, ws, _ = _make_workspace_with_user("cache-hit@ismanews.test")
    acc = _make_instagram_account(ws)
    _make_published_post(ws, acc)

    mock_media = MagicMock(return_value={"views": 100, "reach": 80, "likes": 10, "comments": 1, "saved": 2, "shares": 1})
    with (
        patch.object(InstagramGraphClient, "get_account_profile_metrics", return_value={"followers_count": 50}),
        patch.object(InstagramGraphClient, "get_account_insights", return_value={"views": 100, "reach": 80}),
        patch.object(InstagramGraphClient, "get_media_insights", mock_media),
    ):
        first = sync_instagram_insights(ws, days=30, force=False)
        second = sync_instagram_insights(ws, days=30, force=False)

    assert first["synced"] is True
    assert second["cached"] is True
    assert second["status"] == "cached"
    assert mock_media.call_count == 1


@pytest.mark.django_db
def test_permission_diagnosis_and_reauth_connect_preserves_publishing_scopes():
    cache.clear()
    _, ws, client = _make_workspace_with_user("reauth-ig@ismanews.test")
    ig_acc = _make_instagram_account(
        ws,
        login_mode=InstagramAccount.LoginMode.INSTAGRAM_LOGIN,
        granted_scopes=["instagram_business_basic", "instagram_business_content_publish"],
    )
    diag = diagnose_insights_permissions(ig_acc)
    assert diag["reauth_required"] is True
    assert diag["missing_scopes"] == [INSTAGRAM_LOGIN_INSIGHTS_SCOPE]
    assert "instagram_business_content_publish" in diag["preserved_publishing_scopes"]

    with override_settings(
        INSTAGRAM_APP_ID="123456789",
        INSTAGRAM_REDIRECT_URI="https://app.ismanews.test/oauth/callback",
        INSTAGRAM_OAUTH_SCOPES=["instagram_business_basic", "instagram_business_content_publish"],
    ):
        resp = client.post(
            "/api/v1/instagram/connect/",
            {"workspace_id": str(ws.id), "include_insights": True},
            format="json",
        )
    assert resp.status_code == 200
    assert "instagram_business_content_publish" in resp.data["requested_scopes"]
    assert INSTAGRAM_LOGIN_INSIGHTS_SCOPE in resp.data["requested_scopes"]
    assert "instagram_business_manage_insights" in resp.data["authorization_url"]
    assert FAKE_SECRET_TOKEN not in str(resp.data)

    # Facebook Login account mode check
    _, ws_fb, client_fb = _make_workspace_with_user("reauth-fb@ismanews.test")
    fb_acc = _make_instagram_account(
        ws_fb,
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_basic", "instagram_content_publish"],
    )
    fb_diag = diagnose_insights_permissions(fb_acc)
    assert fb_diag["reauth_required"] is True
    assert fb_diag["missing_scopes"] == [FACEBOOK_LOGIN_INSIGHTS_SCOPE]
    with override_settings(
        INSTAGRAM_APP_ID="123456789",
        INSTAGRAM_REDIRECT_URI="https://app.ismanews.test/oauth/callback",
        INSTAGRAM_OAUTH_SCOPES=["instagram_basic", "instagram_content_publish"],
    ):
        fb_resp = client_fb.post(
            "/api/v1/instagram/connect/",
            {"workspace_id": str(ws_fb.id), "include_insights": True},
            format="json",
        )
    assert fb_resp.status_code == 200
    assert "instagram_content_publish" in fb_resp.data["requested_scopes"]
    assert FACEBOOK_LOGIN_INSIGHTS_SCOPE in fb_resp.data["requested_scopes"]
    assert "facebook.com" in fb_resp.data["authorization_url"]


@pytest.mark.django_db
def test_workspace_isolation_and_viewer_cannot_refresh_insights():
    cache.clear()
    _, ws_a, client_a = _make_workspace_with_user("owner-a@ismanews.test")
    _make_instagram_account(ws_a)
    _, _, client_viewer = _make_workspace_with_user(
        "viewer-a@ismanews.test",
        role=WorkspaceMember.Role.VIEWER,
        workspace=ws_a,
    )
    _, _, client_b = _make_workspace_with_user("owner-b@ismanews.test")

    # Cross-workspace read denied
    client_b.credentials(HTTP_X_WORKSPACE_ID=str(ws_a.id))
    assert client_b.get(f"/api/v1/analytics/?workspace_id={ws_a.id}").status_code in {403, 404}
    assert client_b.post("/api/v1/analytics/refresh/", {"workspace_id": str(ws_a.id)}, format="json").status_code in {403, 404}

    # Viewer can read overview, cannot trigger refresh
    assert client_viewer.get(f"/api/v1/analytics/?workspace_id={ws_a.id}").status_code == 200
    assert client_viewer.post("/api/v1/analytics/refresh/", {"workspace_id": str(ws_a.id)}, format="json").status_code == 403

    # Owner response never leaks token
    resp_a = client_a.get(f"/api/v1/analytics/?workspace_id={ws_a.id}")
    assert resp_a.status_code == 200
    assert FAKE_SECRET_TOKEN not in str(resp_a.data)
