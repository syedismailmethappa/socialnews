"""Comprehensive data persistence, CRUD, workspace isolation, and refresh restoration tests."""
import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import UserProfile
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.models import ContentDraft
from apps.sources.models import NewsSource
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

User = get_user_model()


def _create_user_and_workspace(email: str, password: str, ws_name: str):
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/register/",
        {
            "email": email,
            "password": password,
            "full_name": ws_name,
            "workspace_name": ws_name,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content
    access = resp.data["access"]
    ws_id = resp.data["workspaces"][0]["id"]
    client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {access}",
        HTTP_X_WORKSPACE_ID=ws_id,
    )
    return client, resp.data["user"], ws_id


@pytest.mark.django_db
def test_news_source_crud_persistence_and_duplicate_validation():
    client, _, ws_id = _create_user_and_workspace("editor1@example.com", "StrongPass!1234", "Desk One")

    # Create without repeating workspace in body (resolved via X-Workspace-Id)
    create_resp = client.post(
        "/api/v1/news/sources/",
        {
            "name": "ISRO Feed",
            "url": "https://www.isro.gov.in/rss.xml",
            "source_type": "rss",
            "category": "science",
            "region": "India",
            "language": "en",
            "enabled": True,
        },
        format="json",
    )
    assert create_resp.status_code == 201, create_resp.content
    source_id = create_resp.data["id"]
    assert str(create_resp.data["workspace"]) == str(ws_id)

    # Duplicate URL in same workspace returns clean 400 validation error
    dup_resp = client.post(
        "/api/v1/news/sources/",
        {
            "name": "ISRO Duplicate",
            "url": "https://www.isro.gov.in/rss.xml",
            "source_type": "rss",
            "category": "science",
        },
        format="json",
    )
    assert dup_resp.status_code == 400

    # List returns persisted source
    list_resp = client.get("/api/v1/news/sources/")
    assert list_resp.status_code == 200
    rows = list_resp.data["results"] if isinstance(list_resp.data, dict) else list_resp.data
    assert any(r["id"] == source_id and r["name"] == "ISRO Feed" for r in rows)

    # Edit & pause via PATCH
    patch_resp = client.patch(
        f"/api/v1/news/sources/{source_id}/",
        {"name": "ISRO Official RSS", "enabled": False},
        format="json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.data["name"] == "ISRO Official RSS"
    assert patch_resp.data["enabled"] is False

    # Re-fetch after logout/login to confirm permanent persistence
    client.post("/api/v1/auth/logout/", format="json")
    fresh = APIClient()
    login_resp = fresh.post(
        "/api/v1/auth/login/",
        {"email": "editor1@example.com", "password": "StrongPass!1234"},
        format="json",
    )
    assert login_resp.status_code == 200
    fresh.credentials(
        HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}",
        HTTP_X_WORKSPACE_ID=ws_id,
    )
    after_login = fresh.get(f"/api/v1/news/sources/{source_id}/")
    assert after_login.status_code == 200
    assert after_login.data["name"] == "ISRO Official RSS"
    assert after_login.data["enabled"] is False

    # Delete source
    del_resp = fresh.delete(f"/api/v1/news/sources/{source_id}/")
    assert del_resp.status_code == 204
    assert NewsSource.objects.filter(id=source_id).exists() is False


@pytest.mark.django_db
def test_cross_workspace_isolation_and_spoof_rejection():
    client_a, _, ws_a = _create_user_and_workspace("alice@example.com", "StrongPass!1234", "Alice Desk")
    client_b, _, ws_b = _create_user_and_workspace("bob@example.com", "StrongPass!1234", "Bob Desk")

    # Alice creates a source in workspace A
    src_resp = client_a.post(
        "/api/v1/news/sources/",
        {
            "name": "Alice Feed",
            "url": "https://example.org/alice-rss.xml",
            "source_type": "rss",
            "category": "india",
        },
        format="json",
    )
    assert src_resp.status_code == 201
    alice_src_id = src_resp.data["id"]

    # Bob cannot read, modify, or delete Alice's source
    assert client_b.get(f"/api/v1/news/sources/{alice_src_id}/").status_code == 404
    assert client_b.patch(f"/api/v1/news/sources/{alice_src_id}/", {"name": "Hacked"}, format="json").status_code == 404
    assert client_b.delete(f"/api/v1/news/sources/{alice_src_id}/").status_code == 404

    # Bob cannot spoof Alice's workspace ID in request body while passing Bob's header
    spoof_resp = client_b.post(
        "/api/v1/news/sources/",
        {
            "workspace": ws_a,
            "name": "Spoofed Feed",
            "url": "https://example.org/spoof.xml",
            "source_type": "rss",
        },
        format="json",
    )
    assert spoof_resp.status_code == 403

    # Bob cannot switch X-Workspace-Id header to Alice's workspace
    client_b.credentials(
        HTTP_AUTHORIZATION=client_b._credentials["HTTP_AUTHORIZATION"],
        HTTP_X_WORKSPACE_ID=ws_a,
    )
    assert client_b.get("/api/v1/news/sources/").status_code == 403
    assert ws_b != ws_a


@pytest.mark.django_db
def test_brand_kit_templates_articles_workflows_and_preferences_persist():
    client, user_data, ws_id = _create_user_and_workspace("owner@example.com", "StrongPass!1234", "Primary Desk")

    # 1. Brand Kit update persists
    bk_list = client.get("/api/v1/workspaces/brand-kits/")
    assert bk_list.status_code == 200
    bk_rows = bk_list.data["results"] if isinstance(bk_list.data, dict) else bk_list.data
    bk_id = bk_rows[0]["id"]
    bk_patch = client.patch(
        f"/api/v1/workspaces/brand-kits/{bk_id}/",
        {"brand_name": "Tamil Tech Brief", "accent_color": "#10B981", "default_hashtags": ["#Tech", "#India"]},
        format="json",
    )
    assert bk_patch.status_code == 200
    assert BrandKit.objects.get(id=bk_id).brand_name == "Tamil Tech Brief"

    # 2. Content template create, update (increments version), delete
    tpl_resp = client.post(
        "/api/v1/templates/",
        {
            "name": "Morning Dark Card",
            "category": "daily_headline",
            "format": "1080x1350",
            "language": "ta",
            "canvas_json": {"bgColor": "#090D16", "accentColor": "#3B82F6"},
        },
        format="json",
    )
    assert tpl_resp.status_code == 201, tpl_resp.content
    tpl_id = tpl_resp.data["id"]
    tpl_patch = client.patch(f"/api/v1/templates/{tpl_id}/", {"name": "Morning Dark Card v2"}, format="json")
    assert tpl_patch.status_code == 200
    assert tpl_patch.data["version"] == 2
    assert client.delete(f"/api/v1/templates/{tpl_id}/").status_code == 204

    # 3. Article edit, approve, reject persist
    article = NewsArticle.objects.create(
        workspace_id=ws_id,
        title="Original Headline",
        canonical_url="https://example.org/story-1",
        content_hash="abc123",
        publisher_name="Example Times",
        category="india",
        published_at=timezone.now(),
    )
    edit_art = client.patch(f"/api/v1/news/{article.id}/", {"title": "Edited Headline"}, format="json")
    assert edit_art.status_code == 200
    assert edit_art.data["title"] == "Edited Headline"
    approve_art = client.post(f"/api/v1/news/{article.id}/approve/")
    assert approve_art.status_code == 200
    assert approve_art.data["editorial_status"] == "approved"
    assert client.post(f"/api/v1/news/{article.id}/reject/").data["editorial_status"] == "rejected"

    # 4. Automation workflow DAG save & cycle rejection
    wf_ok = client.post(
        "/api/v1/automation/workflows/",
        {
            "name": "Daily DAG",
            "cron_expression_ist": "0 6 * * *",
            "enabled": True,
            "nodes_json": [{"id": "a"}, {"id": "b"}],
            "edges_json": [{"id": "e1", "source": "a", "target": "b"}],
        },
        format="json",
    )
    assert wf_ok.status_code == 201, wf_ok.content
    wf_cycle = client.post(
        "/api/v1/automation/workflows/",
        {
            "name": "Cyclic DAG",
            "nodes_json": [{"id": "a"}, {"id": "b"}],
            "edges_json": [{"id": "e1", "source": "a", "target": "b"}, {"id": "e2", "source": "b", "target": "a"}],
        },
        format="json",
    )
    assert wf_cycle.status_code == 400

    # 5. Media asset record & delete
    asset_resp = client.post(
        "/api/v1/media/",
        {
            "title": "Sample Card",
            "asset_type": "image",
            "url": "https://res.cloudinary.com/demo/image/upload/sample.jpg",
        },
        format="json",
    )
    assert asset_resp.status_code == 201, asset_resp.content
    assert client.delete(f"/api/v1/media/{asset_resp.data['id']}/").status_code == 204
    assert MediaAsset.objects.filter(id=asset_resp.data["id"]).exists() is False

    # 6. Draft & ScheduledPost persistence + cross-workspace check
    draft_resp = client.post(
        "/api/v1/publishing/drafts/",
        {
            "title": "Evening Post",
            "post_type": "image",
            "language": "en",
            "caption": "Verified evening news.",
            "hashtags": ["#News"],
        },
        format="json",
    )
    assert draft_resp.status_code == 201
    approve_draft_resp = client.post(f"/api/v1/publishing/drafts/{draft_resp.data['id']}/approve/")
    assert approve_draft_resp.status_code == 200, approve_draft_resp.content
    assert approve_draft_resp.data["status"] == ContentDraft.Status.APPROVED
    ig = InstagramAccount.objects.create(
        workspace_id=ws_id,
        ig_user_id="178414000000001",
        username="desk_official",
        status=InstagramAccount.Status.CONNECTED,
        can_publish=True,
    )
    sched_resp = client.post(
        "/api/v1/publishing/schedule/",
        {
            "draft": draft_resp.data["id"],
            "instagram_account": str(ig.id),
            "scheduled_for": (timezone.now() + timezone.timedelta(hours=2)).isoformat(),
        },
        format="json",
    )
    assert sched_resp.status_code == 201, sched_resp.content
    assert sched_resp.data["account_handle"] == "desk_official"
    assert ContentDraft.objects.filter(id=draft_resp.data["id"]).exists()

    # 7. Workspace preferences & user preferences PATCH (including missing UserProfile recovery)
    ws_patch = client.patch(
        f"/api/v1/workspaces/{ws_id}/",
        {"name": "Renamed Desk", "daily_news_limit": 8, "default_region": "Tamil Nadu"},
        format="json",
    )
    assert ws_patch.status_code == 200
    assert Workspace.objects.get(id=ws_id).daily_news_limit == 8

    UserProfile.objects.filter(user_id=user_data["id"]).delete()
    prof_get = client.get("/api/v1/auth/profile/")
    assert prof_get.status_code == 200
    assert prof_get.data["profile"]["timezone"] == "Asia/Kolkata"

    prof_patch = client.patch(
        "/api/v1/auth/profile/",
        {"full_name": "Updated Editor", "profile": {"preferred_language": "ta", "theme": "light"}},
        format="json",
    )
    assert prof_patch.status_code == 200
    assert prof_patch.data["full_name"] == "Updated Editor"
    assert prof_patch.data["profile"]["preferred_language"] == "ta"
    assert prof_patch.data["profile"]["theme"] == "light"


@pytest.mark.django_db
def test_workspace_viewer_cannot_mutate_sources_or_pause():
    owner_client, _, ws_id = _create_user_and_workspace("w_owner@example.com", "StrongPass!1234", "Team WS")
    viewer = User.objects.create_user(email="viewer@example.com", password="StrongPass!1234", full_name="Viewer")
    WorkspaceMember.objects.create(workspace_id=ws_id, user=viewer, role=WorkspaceMember.Role.VIEWER)

    viewer_client = APIClient()
    login_resp = viewer_client.post(
        "/api/v1/auth/login/",
        {"email": "viewer@example.com", "password": "StrongPass!1234"},
        format="json",
    )
    viewer_client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}",
        HTTP_X_WORKSPACE_ID=ws_id,
    )

    assert viewer_client.get("/api/v1/news/sources/").status_code == 200
    assert (
        viewer_client.post(
            "/api/v1/news/sources/",
            {"name": "Denied", "url": "https://example.org/denied.xml", "source_type": "rss"},
            format="json",
        ).status_code
        == 403
    )
    assert viewer_client.post("/api/v1/automation/pause/", {"workspace_id": ws_id}, format="json").status_code == 403
    assert owner_client.post("/api/v1/automation/pause/", {"workspace_id": ws_id}, format="json").status_code == 200
