"""Comprehensive Django authentication, HttpOnly refresh cookie, CSRF, and workspace isolation tests."""
import pytest
from django.conf import settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember


def _browser_headers(origin: str = "http://localhost:3000") -> dict:
    return {
        "HTTP_X_REQUESTED_WITH": "XMLHttpRequest",
        "HTTP_ORIGIN": origin,
    }


@pytest.mark.django_db
def test_register_creates_user_workspace_brandkit_and_httponly_cookie():
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/register/",
        {
            "email": "Alice.Editor@Example.COM",
            "password": "StrongPassword!1234",
            "full_name": "Alice Editor",
            "workspace_name": "Chennai Desk",
        },
        format="json",
        **_browser_headers(),
    )
    assert resp.status_code == 201
    assert "access" in resp.data
    assert "refresh" not in resp.data  # Browser mode uses HttpOnly cookie only
    assert resp.data["user"]["email"] == "alice.editor@example.com"
    assert len(resp.data["workspaces"]) == 1

    cookie = resp.cookies.get(settings.JWT_REFRESH_COOKIE_NAME)
    assert cookie is not None
    assert cookie["httponly"] is True
    assert cookie["path"] == settings.JWT_REFRESH_COOKIE_PATH

    user = User.objects.get(email="alice.editor@example.com")
    ws = Workspace.objects.get(owner=user)
    assert ws.name == "Chennai Desk"
    assert ws.timezone == "Asia/Kolkata"
    assert ws.automation_mode == Workspace.AutomationMode.APPROVAL
    assert WorkspaceMember.objects.filter(workspace=ws, user=user, role=WorkspaceMember.Role.OWNER).exists()
    assert BrandKit.objects.filter(workspace=ws).exists()


@pytest.mark.django_db
def test_duplicate_email_registration_rejected():
    client = APIClient()
    payload = {
        "email": "duplicate@example.com",
        "password": "StrongPassword!1234",
        "full_name": "First User",
        "workspace_name": "First Desk",
    }
    assert client.post("/api/v1/auth/register/", payload, format="json", **_browser_headers()).status_code == 201
    dup = client.post(
        "/api/v1/auth/register/",
        {**payload, "email": "DUPLICATE@example.com"},
        format="json",
        **_browser_headers(),
    )
    assert dup.status_code == 400
    assert "email" in dup.data


@pytest.mark.django_db
def test_login_success_and_wrong_password_rejected():
    client = APIClient()
    client.post(
        "/api/v1/auth/register/",
        {
            "email": "editor@example.com",
            "password": "CorrectPassword!99",
            "full_name": "News Editor",
            "workspace_name": "Editorial Desk",
        },
        format="json",
        **_browser_headers(),
    )
    client.cookies.clear()

    bad = client.post(
        "/api/v1/auth/login/",
        {"email": "editor@example.com", "password": "WrongPassword!00"},
        format="json",
        **_browser_headers(),
    )
    assert bad.status_code == 401

    ok = client.post(
        "/api/v1/auth/login/",
        {"email": "EDITOR@example.com", "password": "CorrectPassword!99"},
        format="json",
        **_browser_headers(),
    )
    assert ok.status_code == 200
    assert "access" in ok.data
    assert "refresh" not in ok.data
    assert ok.data["user"]["email"] == "editor@example.com"
    assert len(ok.data["workspaces"]) == 1
    assert settings.JWT_REFRESH_COOKIE_NAME in ok.cookies


@pytest.mark.django_db
def test_protected_endpoint_requires_valid_token():
    client = APIClient()
    assert client.get("/api/v1/auth/profile/").status_code == 401
    assert client.get("/api/v1/workspaces/").status_code == 401


@pytest.mark.django_db
def test_cookie_refresh_rotation_csrf_and_logout_revocation():
    client = APIClient()
    reg = client.post(
        "/api/v1/auth/register/",
        {
            "email": "session@example.com",
            "password": "StrongPassword!55",
            "full_name": "Session User",
            "workspace_name": "Session Desk",
        },
        format="json",
        **_browser_headers(),
    )
    assert reg.status_code == 201
    old_refresh = reg.cookies[settings.JWT_REFRESH_COOKIE_NAME].value

    # Untrusted Origin must be rejected on cookie refresh
    csrf_bad = client.post(
        "/api/v1/auth/refresh/",
        {},
        format="json",
        HTTP_ORIGIN="https://evil.example.net",
    )
    assert csrf_bad.status_code == 403

    # Trusted Origin rotates cookie & returns new short-lived access token
    ref = client.post("/api/v1/auth/refresh/", {}, format="json", **_browser_headers())
    assert ref.status_code == 200
    assert "access" in ref.data
    assert "refresh" not in ref.data
    new_refresh = ref.cookies[settings.JWT_REFRESH_COOKIE_NAME].value
    assert new_refresh != old_refresh

    # Old rotated refresh token must be blacklisted
    replay = APIClient()
    replay.cookies[settings.JWT_REFRESH_COOKIE_NAME] = old_refresh
    assert replay.post("/api/v1/auth/refresh/", {}, format="json", **_browser_headers()).status_code == 401

    # Logout works even with an expired/invalid access token header and revokes cookie refresh token
    client.credentials(HTTP_AUTHORIZATION="Bearer invalid-expired-token")
    out = client.post("/api/v1/auth/logout/", {}, format="json", **_browser_headers())
    assert out.status_code == 200

    # Revoked refresh token must fail after logout
    after_logout = APIClient()
    after_logout.cookies[settings.JWT_REFRESH_COOKIE_NAME] = new_refresh
    assert after_logout.post("/api/v1/auth/refresh/", {}, format="json", **_browser_headers()).status_code == 401


@pytest.mark.django_db
def test_workspace_creation_and_cross_workspace_prevention():
    client = APIClient()
    r1 = client.post(
        "/api/v1/auth/register/",
        {"email": "owner1@example.com", "password": "StrongPassword!11", "workspace_name": "Desk One"},
        format="json",
        **_browser_headers(),
    )
    r2 = client.post(
        "/api/v1/auth/register/",
        {"email": "owner2@example.com", "password": "StrongPassword!22", "workspace_name": "Desk Two"},
        format="json",
        **_browser_headers(),
    )
    ws2_id = r2.data["workspaces"][0]["id"]

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {r1.data['access']}")
    created = client.post("/api/v1/workspaces/", {"name": "Desk One Secondary"}, format="json")
    assert created.status_code == 201
    assert created.data["timezone"] == "Asia/Kolkata"
    assert created.data["automation_mode"] == "approval"
    assert created.data["role"] == "owner"

    # Cross-workspace access via detail route and X-Workspace-Id header must be denied
    assert client.get(f"/api/v1/workspaces/{ws2_id}/").status_code == 404
    assert client.get("/api/v1/workspaces/members/", HTTP_X_WORKSPACE_ID=ws2_id).status_code == 403
    assert client.get("/api/v1/workspaces/members/", HTTP_X_WORKSPACE_ID="not-a-uuid").status_code == 403
