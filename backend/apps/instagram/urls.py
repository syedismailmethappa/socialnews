import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone as dt_timezone
from urllib.parse import urlencode, urlparse
import requests
from django.conf import settings
from django.db import transaction
from django.http import HttpResponseRedirect
from django.urls import path
from django.utils import timezone
from rest_framework import permissions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.core.security import encrypt_secret
from apps.workspaces.models import Workspace, WorkspaceMember
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, _parse_uuid
from .client import InstagramAPIError, InstagramGraphClient
from .models import InstagramAccount, OAuthState

logger = logging.getLogger(__name__)

_INSTAGRAM_LOGIN_PUBLISH_SCOPE = "instagram_business_content_publish"
_FACEBOOK_LOGIN_PUBLISH_SCOPE = "instagram_content_publish"
_INSTAGRAM_LOGIN_INSIGHTS_SCOPES = {"instagram_business_manage_insights", "instagram_manage_insights"}
_FACEBOOK_LOGIN_INSIGHTS_SCOPES = {"instagram_manage_insights"}
_ALL_INSIGHTS_SCOPES = _INSTAGRAM_LOGIN_INSIGHTS_SCOPES | _FACEBOOK_LOGIN_INSIGHTS_SCOPES


def _normalize_frontend_base_url() -> str:
    raw = str(getattr(settings, "FRONTEND_URL", "") or "http://localhost:3000").strip().rstrip("/")
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return "http://localhost:3000"
    return raw


def _build_frontend_redirect_url(params: dict[str, str]) -> str:
    base = _normalize_frontend_base_url()
    safe_params = {k: str(v) for k, v in params.items() if v is not None and str(v) != ""}
    query = urlencode(safe_params)
    return f"{base}/app/instagram?{query}" if query else f"{base}/app/instagram"


def _parse_permissions_value(raw_permissions) -> list[str]:
    if not raw_permissions:
        return []
    if isinstance(raw_permissions, str):
        candidates = raw_permissions.split(",")
    elif isinstance(raw_permissions, (list, tuple, set)):
        candidates = raw_permissions
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        scope = ""
        if isinstance(item, dict):
            if str(item.get("status", "")).strip().lower() == "granted":
                scope = str(item.get("permission", "")).strip()
        elif isinstance(item, str):
            scope = item.strip()
        if scope and scope.lower() not in seen:
            seen.add(scope.lower())
            out.append(scope)
    return out


def _get_instagram_config_id() -> str:
    return str(getattr(settings, "INSTAGRAM_CONFIG_ID", "") or "").strip()


def _inspect_facebook_token(access_token: str) -> dict | None:
    """Inspect a Facebook/Unified Login token via Meta's /debug_token endpoint."""
    app_id = str(getattr(settings, "INSTAGRAM_APP_ID", "") or "").strip()
    app_secret = str(getattr(settings, "INSTAGRAM_APP_SECRET", "") or "").strip()
    if not app_id or not app_secret or not access_token:
        return None
    app_access_token = f"{app_id}|{app_secret}"
    try:
        resp = requests.get(
            f"https://graph.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/debug_token",
            params={"input_token": access_token},
            headers={"Authorization": f"Bearer {app_access_token}"},
            timeout=20,
        )
        if resp.status_code == 200:
            payload = resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict):
                return data
    except (requests.RequestException, ValueError):
        logger.warning("Unable to inspect Facebook/Unified Login token via debug_token.")
    return None


def _fetch_facebook_permissions_raw(access_token: str) -> tuple[list[str], set[str]] | None:
    """Fetch granted and explicitly declined permissions from Graph API /me/permissions."""
    try:
        perm_resp = requests.get(
            f"https://graph.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/me/permissions",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        if perm_resp.status_code == 200:
            payload = perm_resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, list):
                granted: list[str] = []
                declined: set[str] = set()
                seen: set[str] = set()
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    scope = str(item.get("permission") or "").strip()
                    st = str(item.get("status") or "").strip().lower()
                    if not scope:
                        continue
                    if st == "granted":
                        if scope.lower() not in seen:
                            seen.add(scope.lower())
                            granted.append(scope)
                    else:
                        declined.add(scope.lower())
                return granted, declined
    except (requests.RequestException, ValueError):
        logger.warning("Unable to verify granted Meta permissions for login_mode=facebook_login")
    return None


def _verify_facebook_permissions(
    access_token: str,
    *,
    debug_data: dict | None,
    page_id: str,
    ig_user_id: str,
) -> tuple[list[str] | None, bool]:
    """
    Combine /me/permissions and /debug_token (scopes + asset-level granular_scopes)
    so declined or wrong-asset permissions are never treated as granted.
    """
    raw_perms = _fetch_facebook_permissions_raw(access_token)
    granted: list[str] = []
    seen_lower: set[str] = set()
    explicitly_declined: set[str] = set()
    verified = False

    if raw_perms is not None:
        verified = True
        perm_granted, perm_declined = raw_perms
        explicitly_declined.update(perm_declined)
        for scope in perm_granted:
            low = scope.lower()
            if low not in seen_lower:
                seen_lower.add(low)
                granted.append(scope)

    restricted_out: set[str] = set()
    if isinstance(debug_data, dict):
        debug_scopes = _parse_permissions_value(debug_data.get("scopes"))
        granular_raw = debug_data.get("granular_scopes")
        granular_scopes: list[str] = []
        if isinstance(granular_raw, list):
            for entry in granular_raw:
                if not isinstance(entry, dict):
                    continue
                scope = str(entry.get("scope") or "").strip()
                if not scope:
                    continue
                low = scope.lower()
                target_ids = entry.get("target_ids")
                if isinstance(target_ids, list) and len(target_ids) > 0:
                    allowed_ids = {str(tid).strip() for tid in target_ids if str(tid).strip()}
                    if ig_user_id not in allowed_ids and page_id not in allowed_ids:
                        restricted_out.add(low)
                        continue
                granular_scopes.append(scope)

        if debug_scopes or granular_scopes or isinstance(granular_raw, list):
            verified = True
        for scope in [*debug_scopes, *granular_scopes]:
            low = scope.lower()
            if low in explicitly_declined or low in restricted_out or low in seen_lower:
                continue
            seen_lower.add(low)
            granted.append(scope)

    if not verified:
        return None, False

    final_scopes = [
        scope for scope in granted if scope.lower() not in explicitly_declined and scope.lower() not in restricted_out
    ]
    return final_scopes, True


def _fetch_granted_permissions(
    login_mode: str,
    access_token: str,
    token_payload: dict | None = None,
) -> tuple[list[str] | None, bool]:
    """Query Meta for the actual granted permissions; never fabricate insights scopes."""
    if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN and isinstance(token_payload, dict):
        if "permissions" in token_payload and token_payload.get("permissions") is not None:
            parsed = _parse_permissions_value(token_payload.get("permissions"))
            return parsed, True

    if login_mode == InstagramAccount.LoginMode.FACEBOOK_LOGIN:
        return _verify_facebook_permissions(access_token, debug_data=None, page_id="", ig_user_id="")

    try:
        perm_resp = requests.get(
            f"https://graph.instagram.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/me/permissions",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        if perm_resp.status_code == 200:
            payload = perm_resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, list):
                return _parse_permissions_value(data), True
    except (requests.RequestException, ValueError):
        logger.warning("Unable to verify granted Meta permissions for login_mode=%s", login_mode)
    return None, False


def _required_publish_scope(login_mode: str) -> str:
    if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
        return _INSTAGRAM_LOGIN_PUBLISH_SCOPE
    return _FACEBOOK_LOGIN_PUBLISH_SCOPE


def _accepted_insights_scopes(login_mode: str) -> set[str]:
    if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
        return _INSTAGRAM_LOGIN_INSIGHTS_SCOPES
    return _FACEBOOK_LOGIN_INSIGHTS_SCOPES


class InstagramAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = InstagramAccount
        exclude = ("encrypted_access_token",)


class InstagramConnectView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request):
        if not settings.INSTAGRAM_APP_ID or not settings.INSTAGRAM_REDIRECT_URI:
            return Response(
                {"detail": "Instagram App credentials are not configured on the backend."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        raw_ws = request.headers.get("X-Workspace-Id") or request.data.get("workspace_id")
        ws_id = _parse_uuid(raw_ws)
        if not ws_id:
            return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        workspace = Workspace.objects.filter(
            id=ws_id,
            members__user=request.user,
            members__role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).first()
        if not workspace:
            return Response({"detail": "Workspace not found or insufficient permissions."}, status=status.HTTP_404_NOT_FOUND)

        raw_state = secrets.token_urlsafe(32)
        state_hash = hashlib.sha256(raw_state.encode("utf-8")).hexdigest()
        include_insights = bool(request.data.get("include_insights", False))
        existing_account = InstagramAccount.objects.filter(workspace=workspace).order_by("-updated_at").first()
        login_mode = (
            existing_account.login_mode
            if existing_account and existing_account.login_mode in {
                InstagramAccount.LoginMode.INSTAGRAM_LOGIN,
                InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            }
            else settings.INSTAGRAM_LOGIN_MODE
        )
        OAuthState.objects.create(
            workspace=workspace,
            user=request.user,
            state_hash=state_hash,
            login_mode=login_mode,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        if include_insights:
            from apps.analytics.services import build_reauth_scopes

            base_scopes = list(settings.INSTAGRAM_OAUTH_SCOPES)
            if existing_account and existing_account.granted_scopes:
                base_scopes = [*existing_account.granted_scopes, *base_scopes]
            scopes_list = build_reauth_scopes(login_mode, base_scopes, include_insights=True)
        else:
            scopes_list = list(settings.INSTAGRAM_OAUTH_SCOPES)
        config_id = _get_instagram_config_id()
        use_unified_login = bool(config_id) and login_mode == InstagramAccount.LoginMode.FACEBOOK_LOGIN
        scopes = ",".join(scopes_list)
        if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
            auth_base = "https://www.instagram.com/oauth/authorize"
            query_params = {
                "client_id": settings.INSTAGRAM_APP_ID,
                "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                "response_type": "code",
                "scope": scopes,
                "state": raw_state,
            }
        elif use_unified_login:
            # Official Meta Unified Login / Facebook Login for Business: config_id replaces scope.
            auth_base = f"https://www.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/dialog/oauth"
            query_params = {
                "client_id": settings.INSTAGRAM_APP_ID,
                "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                "response_type": "code",
                "config_id": config_id,
                "state": raw_state,
            }
        else:
            auth_base = f"https://www.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/dialog/oauth"
            query_params = {
                "client_id": settings.INSTAGRAM_APP_ID,
                "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                "response_type": "code",
                "scope": scopes,
                "state": raw_state,
            }
        query = urlencode(query_params)
        return Response({
            "authorization_url": f"{auth_base}?{query}",
            "login_mode": login_mode,
            "oauth_flow": "unified_login" if use_unified_login else login_mode,
            "config_id_configured": use_unified_login,
            "requested_scopes": scopes_list,
        })


class InstagramCallbackView(APIView):
    """Handles both GET browser OAuth redirects and POST SPA exchanges with single-use state."""

    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    @staticmethod
    def _prefers_html_redirect(request) -> bool:
        accept = str(request.headers.get("Accept", "")).lower()
        return "text/html" in accept

    def _error_response(
        self,
        *,
        is_browser_redirect: bool,
        detail: str,
        reason_code: str,
        http_status: int,
    ):
        if is_browser_redirect:
            return HttpResponseRedirect(
                _build_frontend_redirect_url({"instagram": "error", "reason": reason_code})
            )
        return Response({"detail": detail, "error": reason_code}, status=http_status)

    def _consume_state(self, raw_state: str) -> tuple[OAuthState | None, str, int]:
        """Atomically validate and consume a single-use, unexpired state bound to user & workspace."""
        state_hash = hashlib.sha256(raw_state.encode("utf-8")).hexdigest()
        now = timezone.now()
        with transaction.atomic():
            state_obj = (
                OAuthState.objects.select_for_update()
                .select_related("user", "workspace")
                .filter(
                    state_hash=state_hash,
                    used_at__isnull=True,
                    expires_at__gt=now,
                )
                .first()
            )
            if not state_obj:
                return None, "invalid_state", status.HTTP_400_BAD_REQUEST
            initiating_user = state_obj.user
            workspace = state_obj.workspace
            if (
                not initiating_user
                or not initiating_user.is_active
                or not workspace
                or not WorkspaceMember.objects.filter(
                    workspace=workspace,
                    user=initiating_user,
                    role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
                ).exists()
            ):
                return None, "forbidden", status.HTTP_403_FORBIDDEN
            updated = OAuthState.objects.filter(
                id=state_obj.id,
                used_at__isnull=True,
                expires_at__gt=now,
            ).update(used_at=now)
            if updated != 1:
                return None, "state_replayed", status.HTTP_400_BAD_REQUEST
        return state_obj, "", 0

    def _exchange(
        self,
        raw_state: str,
        code: str,
        *,
        is_get: bool,
        is_browser_error_redirect: bool,
        provider_error: str = "",
    ):
        if provider_error:
            if raw_state:
                # Best-effort consume so cancelled authorization states cannot be replayed.
                self._consume_state(raw_state)
            return self._error_response(
                is_browser_redirect=is_browser_error_redirect,
                detail="Instagram authorization was cancelled or denied.",
                reason_code="access_denied",
                http_status=status.HTTP_400_BAD_REQUEST,
            )

        if not raw_state or not code:
            return self._error_response(
                is_browser_redirect=is_browser_error_redirect,
                detail="Missing OAuth code or state.",
                reason_code="missing_params",
                http_status=status.HTTP_400_BAD_REQUEST,
            )

        state_obj, err_code, err_status = self._consume_state(raw_state)
        if not state_obj:
            detail = (
                "Insufficient workspace permissions to connect Instagram."
                if err_code == "forbidden"
                else "Invalid, expired, or already used OAuth state."
            )
            return self._error_response(
                is_browser_redirect=is_browser_error_redirect,
                detail=detail,
                reason_code=err_code,
                http_status=err_status,
            )

        login_mode = state_obj.login_mode
        use_unified_login = False
        if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
            try:
                token_resp = requests.post(
                    "https://api.instagram.com/oauth/access_token",
                    data={
                        "client_id": settings.INSTAGRAM_APP_ID,
                        "client_secret": settings.INSTAGRAM_APP_SECRET,
                        "grant_type": "authorization_code",
                        "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                        "code": code,
                    },
                    timeout=20,
                )
                if token_resp.status_code >= 400:
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail="Instagram Login token exchange failed.",
                        reason_code="exchange_failed",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
                short_payload = token_resp.json()
            except (requests.RequestException, ValueError):
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail="Instagram Login token exchange failed.",
                    reason_code="exchange_failed",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )

            access_token = str(short_payload.get("access_token") or "").strip()
            ig_user_id = str(short_payload.get("user_id") or "").strip()
            if not access_token or not ig_user_id:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail="Instagram Login token response was incomplete.",
                    reason_code="exchange_failed",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )
            expires_at = timezone.now() + timedelta(hours=1)
            # Upgrade to 60-day long-lived token (best-effort; preserve short-lived token if upgrade fails).
            try:
                long_resp = requests.get(
                    "https://graph.instagram.com/access_token",
                    params={
                        "grant_type": "ig_exchange_token",
                        "client_secret": settings.INSTAGRAM_APP_SECRET,
                        "access_token": access_token,
                    },
                    timeout=20,
                )
                if long_resp.status_code == 200:
                    long_data = long_resp.json()
                    if isinstance(long_data, dict) and long_data.get("access_token"):
                        access_token = str(long_data["access_token"]).strip()
                        expires_at = timezone.now() + timedelta(
                            seconds=int(long_data.get("expires_in", 60 * 86400))
                        )
            except (requests.RequestException, ValueError, TypeError):
                logger.warning("Instagram long-lived token upgrade failed; keeping short-lived token.")
            raw_username = str(short_payload.get("username") or "").strip()
            page_id = ""
            verified_scopes, permissions_verified = _fetch_granted_permissions(
                login_mode, access_token, token_payload=short_payload
            )
        else:
            # Facebook Login / Meta Unified Login (config_id): exchange code, verify token via
            # /debug_token, discover linked IG Business Account, and verify granted permissions.
            use_unified_login = bool(_get_instagram_config_id())
            try:
                fb_token_resp = requests.get(
                    f"https://graph.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/oauth/access_token",
                    params={
                        "client_id": settings.INSTAGRAM_APP_ID,
                        "client_secret": settings.INSTAGRAM_APP_SECRET,
                        "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                        "code": code,
                    },
                    timeout=20,
                )
                if fb_token_resp.status_code >= 400:
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail="Facebook Login token exchange failed.",
                        reason_code="exchange_failed",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
                fb_data = fb_token_resp.json()
            except (requests.RequestException, ValueError):
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail="Facebook Login token exchange failed.",
                    reason_code="exchange_failed",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )

            access_token = str(fb_data.get("access_token") or "").strip()
            if not access_token:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail="Facebook Login token response was incomplete.",
                    reason_code="exchange_failed",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )
            expires_at = None
            raw_expires_in = fb_data.get("expires_in")
            if raw_expires_in is not None:
                try:
                    expires_in_seconds = int(raw_expires_in)
                    if expires_in_seconds > 0:
                        expires_at = timezone.now() + timedelta(seconds=expires_in_seconds)
                except (ValueError, TypeError):
                    expires_at = None

            debug_data = _inspect_facebook_token(access_token)
            if debug_data is not None:
                if debug_data.get("is_valid") is not True:
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail="Returned Meta token is invalid. Existing connection and token have been preserved.",
                        reason_code="invalid_token",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
                token_app_id = str(debug_data.get("app_id") or "").strip()
                expected_app_id = str(getattr(settings, "INSTAGRAM_APP_ID", "") or "").strip()
                if not token_app_id or token_app_id != expected_app_id:
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail=(
                            "Returned Meta token does not belong to this app. "
                            "Existing connection and token have been preserved."
                        ),
                        reason_code="app_mismatch",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
                raw_debug_exp = debug_data.get("expires_at")
                if raw_debug_exp is not None:
                    try:
                        debug_exp_ts = int(raw_debug_exp)
                        # Unified Login System User Access Tokens report expires_at=0 (non-expiring).
                        expires_at = (
                            datetime.fromtimestamp(debug_exp_ts, tz=dt_timezone.utc)
                            if debug_exp_ts > 0
                            else None
                        )
                    except (ValueError, TypeError, OSError):
                        pass
            elif use_unified_login:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail=(
                        "Unable to verify Meta Unified Login token ownership and validity. "
                        "Existing connection and token have been preserved."
                    ),
                    reason_code="token_verification_failed",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )
            elif expires_at is None:
                expires_at = timezone.now() + timedelta(days=60)

            try:
                pages_resp = requests.get(
                    f"https://graph.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/me/accounts",
                    params={"fields": "id,name,instagram_business_account{id,username}"},
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=20,
                )
                pages_payload = pages_resp.json() if pages_resp.status_code == 200 else {}
                pages = pages_payload.get("data", []) if isinstance(pages_payload, dict) else []
            except (requests.RequestException, ValueError):
                pages = []

            linked_pages = [
                p
                for p in pages
                if isinstance(p, dict)
                and isinstance(p.get("instagram_business_account"), dict)
                and str(p["instagram_business_account"].get("id") or "").strip()
            ]
            if not linked_pages:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail="No Instagram Professional account linked to any accessible Facebook Page.",
                    reason_code="no_business_account",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )

            existing_workspace_fb = (
                InstagramAccount.objects.filter(
                    workspace=state_obj.workspace,
                    login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                    status__in=[InstagramAccount.Status.CONNECTED, InstagramAccount.Status.EXPIRING],
                )
                .order_by("-updated_at")
                .first()
            )
            linked = None
            if existing_workspace_fb:
                linked = next(
                    (
                        p
                        for p in linked_pages
                        if str(p["instagram_business_account"].get("id") or "").strip()
                        == str(existing_workspace_fb.ig_user_id).strip()
                    ),
                    None,
                )
                if (
                    linked is None
                    and existing_workspace_fb.can_publish
                    and existing_workspace_fb.encrypted_access_token
                ):
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail=(
                            "Authorized Instagram business account does not match the currently connected account. "
                            "Existing connection and token have been preserved."
                        ),
                        reason_code="account_mismatch",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
            if linked is None:
                linked = linked_pages[0]

            page_id = str(linked.get("id") or "")
            ig_biz = linked["instagram_business_account"]
            ig_user_id = str(ig_biz.get("id") or "").strip()
            raw_username = str(ig_biz.get("username") or "").strip()
            verified_scopes, permissions_verified = _verify_facebook_permissions(
                access_token,
                debug_data=debug_data,
                page_id=page_id,
                ig_user_id=ig_user_id,
            )

        existing_account = InstagramAccount.objects.filter(
            workspace=state_obj.workspace,
            ig_user_id=ig_user_id,
        ).first()
        required_pub_scope = _required_publish_scope(login_mode)
        accepted_insights = _accepted_insights_scopes(login_mode)
        has_working_existing = bool(
            existing_account and existing_account.can_publish and existing_account.encrypted_access_token
        )

        if permissions_verified and verified_scopes is not None:
            effective_scopes = verified_scopes
            granted_lower = {s.lower() for s in effective_scopes}
            has_publish_permission = required_pub_scope in granted_lower
            has_insights_permission = bool(granted_lower & accepted_insights)
            # Never replace a working publishing token with a downgraded token missing publish rights.
            if has_working_existing and not has_publish_permission:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail=(
                        f"Reauthorization is missing required publishing permission '{required_pub_scope}'. "
                        "Your existing connection and encrypted token have been preserved."
                    ),
                    reason_code="missing_publish_permission",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )
            # For Unified Login reauthorization of a working connection, require verified insights access too.
            if use_unified_login and has_working_existing and not has_insights_permission:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail=(
                        "Reauthorization is missing verified 'instagram_manage_insights' permission for this "
                        "Instagram business account. Your existing connection and encrypted token have been preserved."
                    ),
                    reason_code="missing_insights_permission",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )
            can_publish = has_publish_permission
        else:
            if use_unified_login and has_working_existing:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail=(
                        "Unable to verify granted permissions from Meta Unified Login. "
                        "Your existing connection and encrypted token have been preserved."
                    ),
                    reason_code="permissions_unverified",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )
            # Permissions could not be verified from Meta: never fabricate insights permissions.
            if existing_account and existing_account.granted_scopes:
                effective_scopes = [str(s).strip() for s in existing_account.granted_scopes if str(s).strip()]
            else:
                effective_scopes = [
                    str(s).strip()
                    for s in settings.INSTAGRAM_OAUTH_SCOPES
                    if str(s).strip() and str(s).strip().lower() not in _ALL_INSIGHTS_SCOPES
                ]
            granted_lower = {s.lower() for s in effective_scopes}
            has_publish_permission = required_pub_scope in granted_lower
            has_insights_permission = bool(granted_lower & accepted_insights)
            can_publish = (
                existing_account.can_publish
                if existing_account and existing_account.encrypted_access_token
                else has_publish_permission
            )

        username = raw_username or (existing_account.username if existing_account else f"ig_{ig_user_id}")
        encrypted_token = encrypt_secret(access_token)
        with transaction.atomic():
            account, _ = InstagramAccount.objects.update_or_create(
                workspace=state_obj.workspace,
                ig_user_id=ig_user_id,
                defaults={
                    "page_id": page_id or (existing_account.page_id if existing_account else ""),
                    "username": username,
                    "login_mode": login_mode,
                    "status": InstagramAccount.Status.CONNECTED,
                    "granted_scopes": effective_scopes,
                    "token_expires_at": expires_at,
                    "can_publish": can_publish,
                    "last_verified_at": timezone.now(),
                    "last_error": "",
                    "encrypted_access_token": encrypted_token,
                },
            )

        try:
            from apps.analytics.services import invalidate_analytics_cache

            invalidate_analytics_cache(state_obj.workspace_id)
        except Exception:
            pass

        missing_scopes = []
        if not has_insights_permission:
            missing_scopes.append(
                "instagram_business_manage_insights"
                if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
                else "instagram_manage_insights"
            )
        if not has_publish_permission:
            missing_scopes.append(required_pub_scope)

        if is_get:
            return HttpResponseRedirect(
                _build_frontend_redirect_url(
                    {
                        "instagram": "connected",
                        "insights": "granted" if has_insights_permission else "missing",
                        "permissions_verified": "true" if permissions_verified else "false",
                        "account_id": str(account.id),
                    }
                )
            )

        data = InstagramAccountSerializer(account).data
        data["oauth_flow"] = "unified_login" if use_unified_login else login_mode
        data["permissions_verified"] = permissions_verified
        data["has_insights_permission"] = has_insights_permission
        data["has_publish_permission"] = has_publish_permission
        data["missing_scopes"] = missing_scopes
        return Response(data)

    def get(self, request):
        return self._exchange(
            request.query_params.get("state", ""),
            request.query_params.get("code", ""),
            is_get=True,
            is_browser_error_redirect=self._prefers_html_redirect(request),
            provider_error=request.query_params.get("error", ""),
        )

    def post(self, request):
        return self._exchange(
            request.data.get("state", ""),
            request.data.get("code", ""),
            is_get=False,
            is_browser_error_redirect=False,
        )



class InstagramAccountsListView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get(self, request):
        raw_ws = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
        if raw_ws:
            ws_id = _parse_uuid(raw_ws)
            if not ws_id:
                return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
            qs = InstagramAccount.objects.filter(workspace_id=ws_id, workspace__members__user=request.user)
        else:
            qs = InstagramAccount.objects.filter(workspace__members__user=request.user)
        return Response(InstagramAccountSerializer(qs.distinct(), many=True).data)


class InstagramRefreshTokenView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request, pk):
        account = InstagramAccount.objects.filter(
            id=pk,
            workspace__members__user=request.user,
            workspace__members__role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).first()
        if not account:
            return Response({"detail": "Account not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            InstagramGraphClient(account).refresh_long_lived_token()
            return Response(InstagramAccountSerializer(account).data)
        except InstagramAPIError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class InstagramDisconnectView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request, pk):
        account = InstagramAccount.objects.filter(
            id=pk,
            workspace__members__user=request.user,
            workspace__members__role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).first()
        if not account:
            return Response({"detail": "Account not found."}, status=status.HTTP_404_NOT_FOUND)
        account.status = InstagramAccount.Status.DISCONNECTED
        account.encrypted_access_token = ""
        account.can_publish = False
        account.save(update_fields=["status", "encrypted_access_token", "can_publish", "updated_at"])
        return Response({"disconnected": True})


urlpatterns = [
    path("connect/", InstagramConnectView.as_view(), name="ig-connect"),
    path("callback/", InstagramCallbackView.as_view(), name="ig-callback"),
    path("accounts/", InstagramAccountsListView.as_view(), name="ig-accounts"),
    path("refresh/<uuid:pk>/", InstagramRefreshTokenView.as_view(), name="ig-refresh"),
    path("disconnect/<uuid:pk>/", InstagramDisconnectView.as_view(), name="ig-disconnect"),
]
