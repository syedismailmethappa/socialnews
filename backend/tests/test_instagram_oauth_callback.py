"""
Regression tests for Instagram OAuth callback (GET /api/v1/instagram/callback/).

Covers:
- Valid unauthenticated GET callback (Facebook Login & Instagram Login) without JWT
- Strict OAuth state validation: invalid, expired, replayed, revoked member/inactive user
- Failed Meta token exchange preserving existing publishing permissions & encrypted token
- Actual granted permission verification (including instagram_manage_insights)
- Downgraded reauth missing publishing permission preserves existing token & can_publish
- Frontend redirect safety (no tokens, authorization codes, or raw state leaked)
- Sibling Instagram endpoints remain strictly authenticated (global DRF auth unchanged)
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.instagram.models import InstagramAccount, OAuthState
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

EXISTING_TOKEN = "EAAG_EXISTING_WORKING_TOKEN_SECRET_VALUE"
NEW_FB_TOKEN = "EAAG_NEW_REAUTH_TOKEN_SECRET_VALUE"
NEW_IG_SHORT_TOKEN = "IGQW_SHORT_SECRET_TOKEN_VALUE"
NEW_IG_LONG_TOKEN = "IGQW_LONG_SECRET_TOKEN_VALUE"
AUTH_CODE = "AQ_SUPER_SECRET_AUTH_CODE_VALUE"


def _make_response(status_code: int, payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    return resp


def _setup_workspace(role: str = WorkspaceMember.Role.OWNER, *, is_active: bool = True):
    user = User.objects.create_user(
        email=f"ig-oauth-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword123!",
        is_active=is_active,
    )
    ws = Workspace.objects.create(name="IsmaNEWS OAuth WS", owner=user)
    BrandKit.objects.create(workspace=ws, brand_name=ws.name)
    WorkspaceMember.objects.create(workspace=ws, user=user, role=role)
    return user, ws


def _create_state(
    user: User,
    ws: Workspace,
    *,
    login_mode: str = InstagramAccount.LoginMode.FACEBOOK_LOGIN,
    expires_delta: timedelta = timedelta(minutes=10),
    used_at=None,
) -> tuple[str, OAuthState]:
    raw_state = secrets.token_urlsafe(32)
    state_hash = hashlib.sha256(raw_state.encode("utf-8")).hexdigest()
    state_obj = OAuthState.objects.create(
        workspace=ws,
        user=user,
        state_hash=state_hash,
        login_mode=login_mode,
        expires_at=timezone.now() + expires_delta,
        used_at=used_at,
    )
    return raw_state, state_obj


def _make_existing_account(
    ws: Workspace,
    *,
    ig_user_id: str = "1784140099999",
    login_mode: str = InstagramAccount.LoginMode.FACEBOOK_LOGIN,
    granted_scopes: list[str] | None = None,
) -> InstagramAccount:
    acc = InstagramAccount(
        workspace=ws,
        ig_user_id=ig_user_id,
        page_id="page_123",
        username="ismanews.tamil",
        login_mode=login_mode,
        granted_scopes=(
            list(granted_scopes)
            if granted_scopes is not None
            else ["instagram_basic", "instagram_content_publish", "pages_show_list", "pages_read_engagement"]
        ),
        status=InstagramAccount.Status.CONNECTED,
        can_publish=True,
        token_expires_at=timezone.now() + timedelta(days=30),
        last_verified_at=timezone.now(),
    )
    acc.set_access_token(EXISTING_TOKEN)
    acc.save()
    return acc


def _oauth_settings(**extra):
    base = dict(
        FRONTEND_URL="https://app.ismanews.example",
        INSTAGRAM_APP_ID="1234567890",
        INSTAGRAM_APP_SECRET="super-secret-app-secret",
        INSTAGRAM_REDIRECT_URI="https://api.ismanews.example/api/v1/instagram/callback/",
        INSTAGRAM_GRAPH_API_VERSION="v22.0",
        INSTAGRAM_LOGIN_MODE="facebook_login",
        INSTAGRAM_CONFIG_ID="",
        INSTAGRAM_OAUTH_SCOPES=[
            "instagram_basic",
            "instagram_content_publish",
            "pages_show_list",
            "pages_read_engagement",
        ],
    )
    base.update(extra)
    return base


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_valid_facebook_callback_without_jwt_verifies_permissions_and_redirects():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    raw_state, state_obj = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN, "expires_in": 5184000})
        if url.endswith("/debug_token"):
            return _make_response(
                200,
                {"data": {"is_valid": True, "app_id": "1234567890", "scopes": ["instagram_basic", "instagram_content_publish", "instagram_manage_insights"]}},
            )
        if url.endswith("/me/accounts"):
            return _make_response(
                200,
                {
                    "data": [
                        {
                            "id": "page_123",
                            "name": "IsmaNEWS",
                            "instagram_business_account": {"id": existing.ig_user_id, "username": "ismanews.tamil"},
                        }
                    ]
                },
            )
        if url.endswith("/me/permissions"):
            assert kwargs.get("headers", {}).get("Authorization") == f"Bearer {NEW_FB_TOKEN}"
            return _make_response(
                200,
                {
                    "data": [
                        {"permission": "instagram_basic", "status": "granted"},
                        {"permission": "instagram_content_publish", "status": "granted"},
                        {"permission": "instagram_manage_insights", "status": "granted"},
                        {"permission": "pages_show_list", "status": "granted"},
                        {"permission": "pages_read_engagement", "status": "granted"},
                        {"permission": "ads_read", "status": "declined"},
                    ]
                },
            )
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()  # Deliberately NO JWT credentials
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 302
    location = resp["Location"]
    parsed = urlparse(location)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == "https://app.ismanews.example/app/instagram"
    qs = parse_qs(parsed.query)
    assert qs["instagram"] == ["connected"]
    assert qs["insights"] == ["granted"]
    assert qs["permissions_verified"] == ["true"]
    assert qs["account_id"] == [str(existing.id)]
    # Secrets, authorization code, and raw state must never leak in redirect URL
    for secret in (NEW_FB_TOKEN, EXISTING_TOKEN, AUTH_CODE, raw_state, "super-secret-app-secret"):
        assert secret not in location

    state_obj.refresh_from_db()
    assert state_obj.used_at is not None

    existing.refresh_from_db()
    assert existing.get_access_token() == NEW_FB_TOKEN
    assert existing.can_publish is True
    assert "instagram_manage_insights" in existing.granted_scopes
    assert "instagram_content_publish" in existing.granted_scopes
    assert "ads_read" not in existing.granted_scopes


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_LOGIN_MODE="instagram_login"))
def test_valid_instagram_login_callback_without_jwt_reads_actual_permissions():
    user, ws = _setup_workspace()
    raw_state, state_obj = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.INSTAGRAM_LOGIN)

    def _mock_post(url, *args, **kwargs):
        assert url == "https://api.instagram.com/oauth/access_token"
        return _make_response(
            200,
            {
                "access_token": NEW_IG_SHORT_TOKEN,
                "user_id": "1784140055555",
                "permissions": "instagram_business_basic,instagram_business_content_publish",
            },
        )

    def _mock_get(url, *args, **kwargs):
        assert url == "https://graph.instagram.com/access_token"
        return _make_response(200, {"access_token": NEW_IG_LONG_TOKEN, "expires_in": 5184000})

    client = APIClient()  # Deliberately NO JWT credentials
    with patch("apps.instagram.urls.requests.post", side_effect=_mock_post), patch(
        "apps.instagram.urls.requests.get", side_effect=_mock_get
    ):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 302
    qs = parse_qs(urlparse(resp["Location"]).query)
    assert qs["instagram"] == ["connected"]
    assert qs["insights"] == ["missing"]
    assert qs["permissions_verified"] == ["true"]

    state_obj.refresh_from_db()
    assert state_obj.used_at is not None

    acc = InstagramAccount.objects.get(workspace=ws, ig_user_id="1784140055555")
    assert acc.get_access_token() == NEW_IG_LONG_TOKEN
    assert acc.can_publish is True
    assert acc.granted_scopes == ["instagram_business_basic", "instagram_business_content_publish"]


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_invalid_state_rejected_without_touching_existing_account():
    _, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    client = APIClient()

    with patch("apps.instagram.urls.requests.get") as mock_get, patch("apps.instagram.urls.requests.post") as mock_post:
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state=nonexistent-state")

    assert resp.status_code == 400
    assert resp.data["error"] == "invalid_state"
    mock_get.assert_not_called()
    mock_post.assert_not_called()
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_invalid_state_browser_accept_redirects_safely_without_secrets():
    client = APIClient()
    resp = client.get(
        f"/api/v1/instagram/callback/?code={AUTH_CODE}&state=bad-state-value",
        HTTP_ACCEPT="text/html,application/xhtml+xml",
    )
    assert resp.status_code == 302
    location = resp["Location"]
    assert location == "https://app.ismanews.example/app/instagram?instagram=error&reason=invalid_state"
    assert AUTH_CODE not in location
    assert "bad-state-value" not in location


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_expired_state_rejected():
    user, ws = _setup_workspace()
    raw_state, state_obj = _create_state(user, ws, expires_delta=timedelta(seconds=-5))
    client = APIClient()

    with patch("apps.instagram.urls.requests.get") as mock_get:
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "invalid_state"
    mock_get.assert_not_called()
    state_obj.refresh_from_db()
    assert state_obj.used_at is None


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_replayed_state_rejected_after_first_use():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    raw_state, _ = _create_state(user, ws)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN, "expires_in": 5184000})
        if url.endswith("/debug_token"):
            return _make_response(200, {"data": {"is_valid": True, "app_id": "1234567890"}})
        if url.endswith("/me/accounts"):
            return _make_response(
                200,
                {
                    "data": [
                        {
                            "id": "page_123",
                            "instagram_business_account": {"id": existing.ig_user_id, "username": "ismanews.tamil"},
                        }
                    ]
                },
            )
        return _make_response(
            200,
            {
                "data": [
                    {"permission": "instagram_basic", "status": "granted"},
                    {"permission": "instagram_content_publish", "status": "granted"},
                    {"permission": "instagram_manage_insights", "status": "granted"},
                ]
            },
        )

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get) as mock_get:
        first = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")
        first_call_count = mock_get.call_count
        second = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")
        assert mock_get.call_count == first_call_count

    assert first.status_code == 302
    assert second.status_code == 400
    assert second.data["error"] == "invalid_state"


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_failed_exchange_preserves_existing_token_and_publishing_permissions():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    orig_scopes = list(existing.granted_scopes)
    raw_state, state_obj = _create_state(user, ws)

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", return_value=_make_response(400, {"error": {"message": "bad code"}})):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "exchange_failed"
    assert AUTH_CODE not in str(resp.data)
    state_obj.refresh_from_db()
    assert state_obj.used_at is not None

    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True
    assert existing.granted_scopes == orig_scopes
    assert existing.status == InstagramAccount.Status.CONNECTED


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_network_error_during_exchange_returns_400_and_preserves_token():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    raw_state, _ = _create_state(user, ws)

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=requests.Timeout("timeout")):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "exchange_failed"
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_downgraded_reauth_missing_publish_scope_preserves_existing_token():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    orig_scopes = list(existing.granted_scopes)
    raw_state, _ = _create_state(user, ws)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN, "expires_in": 5184000})
        if url.endswith("/debug_token"):
            return _make_response(200, {"data": {"is_valid": True, "app_id": "1234567890"}})
        if url.endswith("/me/accounts"):
            return _make_response(
                200,
                {
                    "data": [
                        {
                            "id": "page_123",
                            "instagram_business_account": {"id": existing.ig_user_id, "username": "ismanews.tamil"},
                        }
                    ]
                },
            )
        return _make_response(
            200,
            {
                "data": [
                    {"permission": "instagram_basic", "status": "granted"},
                    {"permission": "instagram_manage_insights", "status": "granted"},
                    {"permission": "instagram_content_publish", "status": "declined"},
                ]
            },
        )

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "missing_publish_permission"
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True
    assert existing.granted_scopes == orig_scopes


@pytest.mark.django_db
@override_settings(**_oauth_settings())
def test_revoked_member_state_rejected_with_403():
    user, ws = _setup_workspace(role=WorkspaceMember.Role.VIEWER)
    raw_state, _ = _create_state(user, ws)
    client = APIClient()

    with patch("apps.instagram.urls.requests.get") as mock_get:
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 403
    assert resp.data["error"] == "forbidden"
    mock_get.assert_not_called()


@pytest.mark.django_db
def test_other_instagram_endpoints_remain_authenticated():
    client = APIClient()
    assert client.post("/api/v1/instagram/connect/", {}, format="json").status_code == 401
    assert client.get("/api/v1/instagram/accounts/").status_code == 401


UNIFIED_CONFIG_ID = "1610020181168755"


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_connect_uses_unified_login_config_id_without_scope_for_facebook_login():
    user, ws = _setup_workspace()
    _make_existing_account(ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)
    client = APIClient()
    client.force_authenticate(user=user)
    resp = client.post(
        "/api/v1/instagram/connect/",
        {"workspace_id": str(ws.id), "include_insights": True},
        format="json",
        HTTP_X_WORKSPACE_ID=str(ws.id),
    )
    assert resp.status_code == 200, resp.data
    assert resp.data["oauth_flow"] == "unified_login"
    assert resp.data["config_id_configured"] is True
    assert resp.data["login_mode"] == InstagramAccount.LoginMode.FACEBOOK_LOGIN

    parsed = urlparse(resp.data["authorization_url"])
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == "https://www.facebook.com/v22.0/dialog/oauth"
    qs = parse_qs(parsed.query)
    assert qs["config_id"] == [UNIFIED_CONFIG_ID]
    assert "scope" not in qs
    assert qs["response_type"] == ["code"]
    assert qs["client_id"] == ["1234567890"]
    assert qs["redirect_uri"] == ["https://api.ismanews.example/api/v1/instagram/callback/"]
    assert len(qs["state"][0]) >= 32
    assert OAuthState.objects.filter(
        workspace=ws,
        user=user,
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        used_at__isnull=True,
    ).exists()


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=""))
def test_connect_falls_back_to_scope_when_config_id_unset():
    user, ws = _setup_workspace()
    _make_existing_account(ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)
    client = APIClient()
    client.force_authenticate(user=user)
    resp = client.post(
        "/api/v1/instagram/connect/",
        {"workspace_id": str(ws.id), "include_insights": True},
        format="json",
        HTTP_X_WORKSPACE_ID=str(ws.id),
    )
    assert resp.status_code == 200, resp.data
    assert resp.data["oauth_flow"] == "facebook_login"
    assert resp.data["config_id_configured"] is False
    qs = parse_qs(urlparse(resp.data["authorization_url"]).query)
    assert "config_id" not in qs
    assert "instagram_manage_insights" in qs["scope"][0]


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_LOGIN_MODE="instagram_login", INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_connect_keeps_instagram_login_unaffected_when_config_id_set():
    user, ws = _setup_workspace()
    _make_existing_account(ws, login_mode=InstagramAccount.LoginMode.INSTAGRAM_LOGIN, granted_scopes=["instagram_business_basic", "instagram_business_content_publish"])
    client = APIClient()
    client.force_authenticate(user=user)
    resp = client.post(
        "/api/v1/instagram/connect/",
        {"workspace_id": str(ws.id), "include_insights": True},
        format="json",
        HTTP_X_WORKSPACE_ID=str(ws.id),
    )
    assert resp.status_code == 200, resp.data
    assert resp.data["login_mode"] == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
    assert resp.data["oauth_flow"] == "instagram_login"
    parsed = urlparse(resp.data["authorization_url"])
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == "https://www.instagram.com/oauth/authorize"
    qs = parse_qs(parsed.query)
    assert "config_id" not in qs
    assert "instagram_business_manage_insights" in qs["scope"][0]


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_unified_login_reauth_verifies_app_ownership_account_and_insights():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws, ig_user_id="1784140099999")
    raw_state, state_obj = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)

    called_urls: list[str] = []

    def _mock_get(url, *args, **kwargs):
        called_urls.append(url)
        if url.endswith("/oauth/access_token"):
            # Unified Login SUAT often omits expires_in
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            assert kwargs.get("headers", {}).get("Authorization") == "Bearer 1234567890|super-secret-app-secret"
            assert kwargs.get("params") == {"input_token": NEW_FB_TOKEN}
            return _make_response(
                200,
                {
                    "data": {
                        "app_id": "1234567890",
                        "type": "SYSTEM_USER",
                        "is_valid": True,
                        "expires_at": 0,
                        "scopes": ["instagram_basic", "pages_show_list", "pages_read_engagement"],
                        "granular_scopes": [
                            {"scope": "instagram_content_publish", "target_ids": [existing.ig_user_id]},
                            {"scope": "instagram_manage_insights", "target_ids": [existing.ig_user_id]},
                        ],
                    }
                },
            )
        if url.endswith(f"/{existing.ig_user_id}"):
            assert kwargs.get("headers", {}).get("Authorization") == f"Bearer {NEW_FB_TOKEN}"
            return _make_response(200, {"id": existing.ig_user_id, "username": "ismanews.tamil"})
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 302
    assert not any(u.endswith("/me/accounts") for u in called_urls)
    assert not any(u.endswith("/me/permissions") for u in called_urls)
    qs = parse_qs(urlparse(resp["Location"]).query)
    assert qs["instagram"] == ["connected"]
    assert qs["insights"] == ["granted"]
    assert qs["permissions_verified"] == ["true"]
    assert qs["account_id"] == [str(existing.id)]
    for secret in (NEW_FB_TOKEN, EXISTING_TOKEN, AUTH_CODE, raw_state, "super-secret-app-secret"):
        assert secret not in resp["Location"]

    state_obj.refresh_from_db()
    assert state_obj.used_at is not None

    existing.refresh_from_db()
    assert existing.login_mode == InstagramAccount.LoginMode.FACEBOOK_LOGIN
    assert existing.page_id == "page_123"
    assert existing.get_access_token() == NEW_FB_TOKEN
    assert existing.token_expires_at is None
    assert existing.can_publish is True
    assert "instagram_content_publish" in existing.granted_scopes
    assert "instagram_manage_insights" in existing.granted_scopes


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
@pytest.mark.parametrize(
    "debug_payload,expected_error",
    [
        ({"app_id": "9999999999", "is_valid": True, "expires_at": 0}, "app_mismatch"),
        ({"app_id": "1234567890", "is_valid": False, "expires_at": 0}, "invalid_token"),
    ],
)
def test_unified_login_rejects_bad_debug_token_and_preserves_existing_token(debug_payload, expected_error):
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    orig_scopes = list(existing.granted_scopes)
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            return _make_response(200, {"data": debug_payload})
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == expected_error
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True
    assert existing.granted_scopes == orig_scopes


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_unified_login_rejects_when_debug_token_fails_and_preserves_existing_token():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            return _make_response(500, {"error": {"message": "temporary error"}})
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "token_verification_failed"
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_unified_login_rejects_mismatched_ig_account_and_preserves_existing_token():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws, ig_user_id="1784140099999")
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            return _make_response(200, {"data": {"app_id": "1234567890", "is_valid": True, "expires_at": 0}})
        if url.endswith("/me/accounts"):
            return _make_response(
                200,
                {"data": [{"id": "wrong_page", "instagram_business_account": {"id": "1784140000777", "username": "wrong"}}]},
            )
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "account_mismatch"
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_unified_login_rejects_missing_or_wrong_asset_insights_and_preserves_existing_token():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws, ig_user_id="1784140099999")
    orig_scopes = list(existing.granted_scopes)
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            # instagram_manage_insights is granted ONLY for a DIFFERENT asset ID!
            return _make_response(
                200,
                {
                    "data": {
                        "app_id": "1234567890",
                        "is_valid": True,
                        "expires_at": 0,
                        "scopes": ["instagram_basic", "instagram_content_publish"],
                        "granular_scopes": [
                            {"scope": "instagram_manage_insights", "target_ids": ["1784140000888"]},
                        ],
                    }
                },
            )
        if url.endswith("/me/accounts"):
            return _make_response(
                200,
                {"data": [{"id": "page_123", "instagram_business_account": {"id": existing.ig_user_id, "username": "ismanews.tamil"}}]},
            )
        if url.endswith("/me/permissions"):
            return _make_response(
                200,
                {
                    "data": [
                        {"permission": "instagram_basic", "status": "granted"},
                        {"permission": "instagram_content_publish", "status": "granted"},
                        {"permission": "instagram_manage_insights", "status": "granted"},
                    ]
                },
            )
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "missing_insights_permission"
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True
    assert existing.granted_scopes == orig_scopes


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_unified_login_system_user_falls_back_to_assigned_ig_accounts_when_legacy_edges_fail():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws, ig_user_id="1784140099999")
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)
    called_urls: list[str] = []

    def _mock_get(url, *args, **kwargs):
        called_urls.append(url)
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            return _make_response(
                200,
                {
                    "data": {
                        "app_id": "1234567890",
                        "type": "SYSTEM_USER",
                        "is_valid": True,
                        "expires_at": 0,
                        "scopes": ["instagram_basic"],
                        "granular_scopes": [
                            {"scope": "instagram_content_publish", "target_ids": [existing.ig_user_id]},
                            {"scope": "instagram_manage_insights", "target_ids": [existing.ig_user_id]},
                        ],
                    }
                },
            )
        if url.endswith(f"/{existing.ig_user_id}"):
            return _make_response(400, {"error": {"type": "GraphMethodException", "code": 100, "error_subcode": 33}})
        if url.endswith("/me/assigned_instagram_accounts"):
            return _make_response(200, {"data": [{"id": existing.ig_user_id, "username": "ismanews.tamil"}]})
        if url.endswith("/me/accounts") or url.endswith("/me/permissions"):
            raise AssertionError(f"Legacy endpoint should not be called for SYSTEM_USER: {url}")
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.post(
            "/api/v1/instagram/callback/",
            {"code": AUTH_CODE, "state": raw_state},
            format="json",
        )

    assert resp.status_code == 200, resp.data
    assert resp.data["oauth_flow"] == "unified_login"
    assert resp.data["token_type"] == "SYSTEM_USER"
    assert resp.data["has_insights_permission"] is True
    assert resp.data["has_publish_permission"] is True
    assert any(u.endswith("/me/assigned_instagram_accounts") for u in called_urls)
    existing.refresh_from_db()
    assert existing.get_access_token() == NEW_FB_TOKEN
    assert existing.page_id == "page_123"


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_unified_login_retries_once_without_redirect_uri_only_on_subcode_36008():
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws, ig_user_id="1784140099999")
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)
    exchange_calls: list[dict] = []

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            params = dict(kwargs.get("params") or {})
            exchange_calls.append(params)
            if len(exchange_calls) == 1:
                assert "redirect_uri" in params
                return _make_response(
                    400,
                    {
                        "error": {
                            "type": "OAuthException",
                            "code": 100,
                            "error_subcode": 36008,
                            "message": f"secret-message-{AUTH_CODE}",
                        }
                    },
                )
            assert "redirect_uri" not in params
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            return _make_response(
                200,
                {
                    "data": {
                        "app_id": "1234567890",
                        "type": "SYSTEM_USER",
                        "is_valid": True,
                        "expires_at": 0,
                        "scopes": ["instagram_basic"],
                        "granular_scopes": [
                            {"scope": "instagram_content_publish", "target_ids": [existing.ig_user_id]},
                            {"scope": "instagram_manage_insights", "target_ids": [existing.ig_user_id]},
                        ],
                    }
                },
            )
        if url.endswith(f"/{existing.ig_user_id}"):
            return _make_response(200, {"id": existing.ig_user_id, "username": "ismanews.tamil"})
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with patch("apps.instagram.urls.requests.get", side_effect=_mock_get):
        resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 302
    assert len(exchange_calls) == 2
    existing.refresh_from_db()
    assert existing.get_access_token() == NEW_FB_TOKEN


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_unified_login_non_36008_exchange_error_does_not_retry_and_logs_sanitized_metadata(caplog):
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws)
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)
    raw_meta_msg = f"Meta raw diagnostic {AUTH_CODE} super-secret-app-secret"

    client = APIClient()
    with caplog.at_level("WARNING", logger="apps.instagram.urls"):
        with patch(
            "apps.instagram.urls.requests.get",
            return_value=_make_response(
                400,
                {
                    "error": {
                        "type": "OAuthException",
                        "code": 190,
                        "error_subcode": 463,
                        "message": raw_meta_msg,
                    }
                },
            ),
        ) as mock_get:
            resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 400
    assert resp.data["error"] == "exchange_failed"
    assert mock_get.call_count == 1
    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "stage=code_exchange" in log_text
    assert "flow=unified_login" in log_text
    assert "http_status=400" in log_text
    assert "meta_code=190" in log_text
    assert "meta_subcode=463" in log_text
    for forbidden in (AUTH_CODE, "super-secret-app-secret", EXISTING_TOKEN, NEW_FB_TOKEN, raw_meta_msg):
        assert forbidden not in log_text
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN


@pytest.mark.django_db
@override_settings(**_oauth_settings(INSTAGRAM_CONFIG_ID=UNIFIED_CONFIG_ID))
def test_token_persistence_failure_returns_500_and_preserves_existing_token(caplog):
    user, ws = _setup_workspace()
    existing = _make_existing_account(ws, ig_user_id="1784140099999")
    orig_scopes = list(existing.granted_scopes)
    raw_state, _ = _create_state(user, ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)

    def _mock_get(url, *args, **kwargs):
        if url.endswith("/oauth/access_token"):
            return _make_response(200, {"access_token": NEW_FB_TOKEN})
        if url.endswith("/debug_token"):
            return _make_response(
                200,
                {
                    "data": {
                        "app_id": "1234567890",
                        "type": "SYSTEM_USER",
                        "is_valid": True,
                        "expires_at": 0,
                        "scopes": ["instagram_basic"],
                        "granular_scopes": [
                            {"scope": "instagram_content_publish", "target_ids": [existing.ig_user_id]},
                            {"scope": "instagram_manage_insights", "target_ids": [existing.ig_user_id]},
                        ],
                    }
                },
            )
        if url.endswith(f"/{existing.ig_user_id}"):
            return _make_response(200, {"id": existing.ig_user_id, "username": "ismanews.tamil"})
        raise AssertionError(f"Unexpected GET URL: {url}")

    client = APIClient()
    with caplog.at_level("WARNING", logger="apps.instagram.urls"):
        with patch("apps.instagram.urls.requests.get", side_effect=_mock_get), patch(
            "apps.instagram.urls.encrypt_secret",
            side_effect=ValueError(f"encryption failed for {NEW_FB_TOKEN}"),
        ):
            resp = client.get(f"/api/v1/instagram/callback/?code={AUTH_CODE}&state={raw_state}")

    assert resp.status_code == 500
    assert resp.data["error"] == "token_persistence_failed"
    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "stage=token_persistence" in log_text
    assert "exc=ValueError" in log_text
    assert NEW_FB_TOKEN not in log_text
    existing.refresh_from_db()
    assert existing.get_access_token() == EXISTING_TOKEN
    assert existing.can_publish is True
    assert existing.granted_scopes == orig_scopes


@pytest.mark.django_db
def test_refresh_long_lived_token_rejects_facebook_and_system_user_tokens():
    from apps.instagram.client import InstagramAPIError, InstagramGraphClient

    _, ws = _setup_workspace()
    acc = _make_existing_account(ws, login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN)
    with patch("apps.instagram.client.requests.get") as mock_get:
        with pytest.raises(InstagramAPIError) as exc_info:
            InstagramGraphClient(acc).refresh_long_lived_token()
    assert "System User" in str(exc_info.value)
    assert exc_info.value.recoverable is False
    mock_get.assert_not_called()


