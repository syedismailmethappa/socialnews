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
_IG_TARGET_SCOPES = {
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_insights",
    "instagram_manage_comments",
    "instagram_manage_messages",
}
_PAGE_TARGET_SCOPES = {
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_metadata",
    "pages_read_user_content",
}


def _extract_meta_error_meta(resp) -> dict[str, int | str | None]:
    """Extract only safe numeric/type Meta error fields (never free-form messages or tokens)."""
    http_status = getattr(resp, "status_code", None)
    meta_type: str | None = None
    meta_code: int | None = None
    meta_subcode: int | None = None
    try:
        payload = resp.json()
        err = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(err, dict):
            raw_type = err.get("type")
            if isinstance(raw_type, str) and raw_type.strip():
                meta_type = raw_type.strip()[:64]
            raw_code = err.get("code")
            if isinstance(raw_code, int) and not isinstance(raw_code, bool):
                meta_code = raw_code
            elif isinstance(raw_code, str) and raw_code.strip().isdigit():
                meta_code = int(raw_code.strip())
            raw_subcode = err.get("error_subcode")
            if isinstance(raw_subcode, int) and not isinstance(raw_subcode, bool):
                meta_subcode = raw_subcode
            elif isinstance(raw_subcode, str) and raw_subcode.strip().isdigit():
                meta_subcode = int(raw_subcode.strip())
    except Exception:
        pass
    return {
        "http_status": http_status if isinstance(http_status, int) else None,
        "meta_type": meta_type,
        "meta_code": meta_code,
        "meta_subcode": meta_subcode,
    }


def _log_oauth_stage_failure(
    *,
    stage: str,
    login_mode: str,
    flow: str,
    reason: str,
    token_type: str = "",
    error_meta: dict[str, int | str | None] | None = None,
    exc: Exception | None = None,
) -> None:
    meta = error_meta or {}
    logger.warning(
        "Instagram OAuth failed | stage=%s login_mode=%s flow=%s token_type=%s reason=%s "
        "http_status=%s meta_type=%s meta_code=%s meta_subcode=%s exc=%s",
        stage,
        login_mode or "unknown",
        flow or "unknown",
        token_type or "unknown",
        reason,
        meta.get("http_status"),
        meta.get("meta_type"),
        meta.get("meta_code"),
        meta.get("meta_subcode"),
        type(exc).__name__ if exc is not None else None,
    )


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


def _get_graph_api_version() -> str:
    return str(getattr(settings, "INSTAGRAM_GRAPH_API_VERSION", "") or "").strip()


def _exchange_facebook_code(
    *,
    graph_version: str,
    app_id: str,
    app_secret: str,
    redirect_uri: str,
    code: str,
    use_unified_login: bool,
) -> tuple[dict | None, str]:
    """
    Exchange authorization code for a Facebook Login or Meta Unified Login access token.
    For Unified Login (config_id), retry once without redirect_uri ONLY on Meta code=100, subcode=36008.
    """
    flow = "unified_login" if use_unified_login else "facebook_login"
    token_url = f"https://graph.facebook.com/{graph_version}/oauth/access_token"
    base_params = {
        "client_id": app_id,
        "client_secret": app_secret,
        "code": code,
    }
    attempts = [True]
    for include_redirect in attempts:
        params = dict(base_params)
        if include_redirect and redirect_uri:
            params["redirect_uri"] = redirect_uri
        try:
            resp = requests.get(token_url, params=params, timeout=20)
        except requests.RequestException as exc:
            _log_oauth_stage_failure(
                stage="code_exchange",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                reason="request_exception",
                exc=exc,
            )
            return None, "Facebook Login token exchange failed."

        if resp.status_code >= 400:
            err_meta = _extract_meta_error_meta(resp)
            if (
                include_redirect
                and use_unified_login
                and err_meta.get("meta_code") == 100
                and err_meta.get("meta_subcode") == 36008
            ):
                _log_oauth_stage_failure(
                    stage="code_exchange",
                    login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                    flow=flow,
                    reason="retry_without_redirect_uri",
                    error_meta=err_meta,
                )
                attempts.append(False)
                continue
            _log_oauth_stage_failure(
                stage="code_exchange",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                reason="meta_http_error",
                error_meta=err_meta,
            )
            return None, "Facebook Login token exchange failed."

        try:
            payload = resp.json()
        except ValueError as exc:
            _log_oauth_stage_failure(
                stage="code_exchange",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                reason="invalid_json",
                exc=exc,
            )
            return None, "Facebook Login token exchange failed."

        if not isinstance(payload, dict) or not str(payload.get("access_token") or "").strip():
            _log_oauth_stage_failure(
                stage="code_exchange",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                reason="incomplete_token_response",
            )
            return None, "Facebook Login token response was incomplete."
        return payload, ""

    return None, "Facebook Login token exchange failed."


def _inspect_facebook_token(
    access_token: str,
    *,
    flow: str = "facebook_login",
) -> tuple[dict | None, dict[str, int | str | None]]:
    """Inspect a Facebook/Unified Login token via Meta's /debug_token endpoint."""
    app_id = str(getattr(settings, "INSTAGRAM_APP_ID", "") or "").strip()
    app_secret = str(getattr(settings, "INSTAGRAM_APP_SECRET", "") or "").strip()
    graph_version = _get_graph_api_version()
    if not app_id or not app_secret or not access_token:
        _log_oauth_stage_failure(
            stage="token_debug",
            login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            flow=flow,
            reason="missing_credentials",
        )
        return None, {}
    app_access_token = f"{app_id}|{app_secret}"
    try:
        resp = requests.get(
            f"https://graph.facebook.com/{graph_version}/debug_token",
            params={"input_token": access_token},
            headers={"Authorization": f"Bearer {app_access_token}"},
            timeout=20,
        )
        if resp.status_code == 200:
            payload = resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict):
                return data, {}
            _log_oauth_stage_failure(
                stage="token_debug",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                reason="invalid_debug_payload",
            )
            return None, {}
        err_meta = _extract_meta_error_meta(resp)
        _log_oauth_stage_failure(
            stage="token_debug",
            login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            flow=flow,
            reason="meta_http_error",
            error_meta=err_meta,
        )
        return None, err_meta
    except (requests.RequestException, ValueError) as exc:
        _log_oauth_stage_failure(
            stage="token_debug",
            login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            flow=flow,
            reason="request_exception" if isinstance(exc, requests.RequestException) else "invalid_json",
            exc=exc,
        )
    return None, {}


def _merge_discovered_account(
    discovered: list[dict[str, str]],
    index_by_ig: dict[str, int],
    *,
    ig_user_id: str,
    page_id: str = "",
    username: str = "",
    source: str,
) -> None:
    clean_ig = str(ig_user_id or "").strip()
    if not clean_ig:
        return
    clean_page = str(page_id or "").strip()
    clean_user = str(username or "").strip()
    existing_idx = index_by_ig.get(clean_ig)
    if existing_idx is not None:
        entry = discovered[existing_idx]
        if not entry["page_id"] and clean_page:
            entry["page_id"] = clean_page
        if not entry["username"] and clean_user:
            entry["username"] = clean_user
        return
    index_by_ig[clean_ig] = len(discovered)
    discovered.append(
        {
            "page_id": clean_page,
            "ig_user_id": clean_ig,
            "username": clean_user,
            "source": source,
        }
    )


def _fetch_page_edge_accounts(
    url: str,
    access_token: str,
    *,
    source: str,
    flow: str,
    token_type: str,
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    try:
        resp = requests.get(
            url,
            params={"fields": "id,name,instagram_business_account{id,username}"},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        if resp.status_code >= 400:
            _log_oauth_stage_failure(
                stage="account_discovery",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                token_type=token_type,
                reason=f"{source}_http_error",
                error_meta=_extract_meta_error_meta(resp),
            )
            return out
        payload = resp.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            return out
        for row in rows:
            if not isinstance(row, dict):
                continue
            ig_biz = row.get("instagram_business_account")
            if not isinstance(ig_biz, dict):
                continue
            ig_id = str(ig_biz.get("id") or "").strip()
            if not ig_id:
                continue
            out.append(
                {
                    "page_id": str(row.get("id") or "").strip(),
                    "ig_user_id": ig_id,
                    "username": str(ig_biz.get("username") or "").strip(),
                    "source": source,
                }
            )
    except (requests.RequestException, ValueError) as exc:
        _log_oauth_stage_failure(
            stage="account_discovery",
            login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            flow=flow,
            token_type=token_type,
            reason=f"{source}_exception",
            exc=exc,
        )
    return out


def _fetch_assigned_ig_accounts(
    graph_version: str,
    access_token: str,
    *,
    flow: str,
    token_type: str,
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    try:
        resp = requests.get(
            f"https://graph.facebook.com/{graph_version}/me/assigned_instagram_accounts",
            params={"fields": "id,username"},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        if resp.status_code >= 400:
            _log_oauth_stage_failure(
                stage="account_discovery",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                token_type=token_type,
                reason="assigned_instagram_accounts_http_error",
                error_meta=_extract_meta_error_meta(resp),
            )
            return out
        payload = resp.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            return out
        for row in rows:
            if not isinstance(row, dict):
                continue
            ig_id = str(row.get("id") or "").strip()
            if not ig_id:
                continue
            out.append(
                {
                    "page_id": "",
                    "ig_user_id": ig_id,
                    "username": str(row.get("username") or "").strip(),
                    "source": "assigned_instagram_accounts",
                }
            )
    except (requests.RequestException, ValueError) as exc:
        _log_oauth_stage_failure(
            stage="account_discovery",
            login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            flow=flow,
            token_type=token_type,
            reason="assigned_instagram_accounts_exception",
            exc=exc,
        )
    return out


def _fetch_accounts_from_granular_scopes(
    graph_version: str,
    access_token: str,
    debug_data: dict | None,
    *,
    flow: str,
    token_type: str,
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not isinstance(debug_data, dict):
        return out
    granular_raw = debug_data.get("granular_scopes")
    if not isinstance(granular_raw, list):
        return out

    ig_target_ids: list[str] = []
    page_target_ids: list[str] = []
    seen_ig: set[str] = set()
    seen_page: set[str] = set()
    for entry in granular_raw:
        if not isinstance(entry, dict):
            continue
        scope = str(entry.get("scope") or "").strip().lower()
        target_ids = entry.get("target_ids")
        if not isinstance(target_ids, list):
            continue
        for raw_tid in target_ids:
            tid = str(raw_tid or "").strip()
            if not tid:
                continue
            if scope in _IG_TARGET_SCOPES and tid not in seen_ig:
                seen_ig.add(tid)
                ig_target_ids.append(tid)
            elif scope in _PAGE_TARGET_SCOPES and tid not in seen_page:
                seen_page.add(tid)
                page_target_ids.append(tid)

    headers = {"Authorization": f"Bearer {access_token}"}
    for ig_id in ig_target_ids:
        try:
            resp = requests.get(
                f"https://graph.facebook.com/{graph_version}/{ig_id}",
                params={"fields": "id,username"},
                headers=headers,
                timeout=20,
            )
            if resp.status_code >= 400:
                _log_oauth_stage_failure(
                    stage="account_discovery",
                    login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                    flow=flow,
                    token_type=token_type,
                    reason="granular_ig_http_error",
                    error_meta=_extract_meta_error_meta(resp),
                )
                continue
            payload = resp.json()
            if isinstance(payload, dict) and str(payload.get("id") or "").strip():
                out.append(
                    {
                        "page_id": "",
                        "ig_user_id": str(payload["id"]).strip(),
                        "username": str(payload.get("username") or "").strip(),
                        "source": "granular_ig",
                    }
                )
        except (requests.RequestException, ValueError) as exc:
            _log_oauth_stage_failure(
                stage="account_discovery",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                token_type=token_type,
                reason="granular_ig_exception",
                exc=exc,
            )

    for pid in page_target_ids:
        try:
            resp = requests.get(
                f"https://graph.facebook.com/{graph_version}/{pid}",
                params={"fields": "id,name,instagram_business_account{id,username}"},
                headers=headers,
                timeout=20,
            )
            if resp.status_code >= 400:
                _log_oauth_stage_failure(
                    stage="account_discovery",
                    login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                    flow=flow,
                    token_type=token_type,
                    reason="granular_page_http_error",
                    error_meta=_extract_meta_error_meta(resp),
                )
                continue
            payload = resp.json()
            ig_biz = payload.get("instagram_business_account") if isinstance(payload, dict) else None
            if isinstance(ig_biz, dict) and str(ig_biz.get("id") or "").strip():
                out.append(
                    {
                        "page_id": str(payload.get("id") or "").strip(),
                        "ig_user_id": str(ig_biz["id"]).strip(),
                        "username": str(ig_biz.get("username") or "").strip(),
                        "source": "granular_page",
                    }
                )
        except (requests.RequestException, ValueError) as exc:
            _log_oauth_stage_failure(
                stage="account_discovery",
                login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
                flow=flow,
                token_type=token_type,
                reason="granular_page_exception",
                exc=exc,
            )
    return out


def _discover_facebook_ig_accounts(
    access_token: str,
    *,
    debug_data: dict | None,
    token_type: str,
    use_unified_login: bool,
    graph_version: str,
) -> list[dict[str, str]]:
    """
    Discover authorized Instagram Business Accounts without assuming /me/accounts works
    for Meta Unified Login SYSTEM_USER tokens.
    """
    flow = "unified_login" if use_unified_login else "facebook_login"
    discovered: list[dict[str, str]] = []
    index_by_ig: dict[str, int] = {}

    def _add_all(items: list[dict[str, str]]) -> None:
        for item in items:
            _merge_discovered_account(
                discovered,
                index_by_ig,
                ig_user_id=item.get("ig_user_id", ""),
                page_id=item.get("page_id", ""),
                username=item.get("username", ""),
                source=item.get("source", "unknown"),
            )

    if token_type == "SYSTEM_USER":
        _add_all(
            _fetch_accounts_from_granular_scopes(
                graph_version, access_token, debug_data, flow=flow, token_type=token_type
            )
        )
        if not discovered:
            _add_all(_fetch_assigned_ig_accounts(graph_version, access_token, flow=flow, token_type=token_type))
        if not discovered:
            _add_all(
                _fetch_page_edge_accounts(
                    f"https://graph.facebook.com/{graph_version}/me/assigned_pages",
                    access_token,
                    source="assigned_pages",
                    flow=flow,
                    token_type=token_type,
                )
            )
        if not discovered:
            _add_all(
                _fetch_page_edge_accounts(
                    f"https://graph.facebook.com/{graph_version}/me/accounts",
                    access_token,
                    source="me_accounts",
                    flow=flow,
                    token_type=token_type,
                )
            )
        return discovered

    _add_all(
        _fetch_page_edge_accounts(
            f"https://graph.facebook.com/{graph_version}/me/accounts",
            access_token,
            source="me_accounts",
            flow=flow,
            token_type=token_type,
        )
    )
    if not discovered and use_unified_login:
        _add_all(
            _fetch_accounts_from_granular_scopes(
                graph_version, access_token, debug_data, flow=flow, token_type=token_type
            )
        )
        if not discovered:
            _add_all(_fetch_assigned_ig_accounts(graph_version, access_token, flow=flow, token_type=token_type))
        if not discovered:
            _add_all(
                _fetch_page_edge_accounts(
                    f"https://graph.facebook.com/{graph_version}/me/assigned_pages",
                    access_token,
                    source="assigned_pages",
                    flow=flow,
                    token_type=token_type,
                )
            )
    return discovered


def _fetch_facebook_permissions_raw(
    access_token: str,
    *,
    flow: str = "facebook_login",
    token_type: str = "",
) -> tuple[list[str], set[str]] | None:
    """Fetch granted and explicitly declined permissions from Graph API /me/permissions."""
    graph_version = _get_graph_api_version()
    try:
        perm_resp = requests.get(
            f"https://graph.facebook.com/{graph_version}/me/permissions",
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
        _log_oauth_stage_failure(
            stage="permission_verification",
            login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            flow=flow,
            token_type=token_type,
            reason="me_permissions_http_error",
            error_meta=_extract_meta_error_meta(perm_resp),
        )
    except (requests.RequestException, ValueError) as exc:
        _log_oauth_stage_failure(
            stage="permission_verification",
            login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            flow=flow,
            token_type=token_type,
            reason="me_permissions_exception",
            exc=exc,
        )
    return None


def _verify_facebook_permissions(
    access_token: str,
    *,
    debug_data: dict | None,
    page_id: str,
    ig_user_id: str,
    token_type: str = "",
    flow: str = "facebook_login",
) -> tuple[list[str] | None, bool]:
    """
    Verify granted permissions for Facebook Login and Unified Login tokens.
    For SYSTEM_USER tokens, treat /debug_token scopes + asset-level granular_scopes as
    authoritative and skip legacy /me/permissions when debug_token already supplies them.
    """
    granted: list[str] = []
    seen_lower: set[str] = set()
    explicitly_declined: set[str] = set()
    restricted_out: set[str] = set()
    verified = False

    has_debug_scopes = False
    debug_scopes: list[str] = []
    granular_scopes: list[str] = []
    if isinstance(debug_data, dict):
        debug_scopes = _parse_permissions_value(debug_data.get("scopes"))
        granular_raw = debug_data.get("granular_scopes")
        if isinstance(granular_raw, list):
            has_debug_scopes = True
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
                    matches_ig = bool(ig_user_id and ig_user_id in allowed_ids)
                    matches_page = bool(page_id and page_id in allowed_ids)
                    if not matches_ig and not matches_page:
                        restricted_out.add(low)
                        continue
                granular_scopes.append(scope)
        if debug_scopes:
            has_debug_scopes = True

    should_query_me_permissions = token_type != "SYSTEM_USER" or not has_debug_scopes
    if should_query_me_permissions:
        raw_perms = _fetch_facebook_permissions_raw(access_token, flow=flow, token_type=token_type)
        if raw_perms is not None:
            verified = True
            perm_granted, perm_declined = raw_perms
            explicitly_declined.update(perm_declined)
            for scope in perm_granted:
                low = scope.lower()
                if low not in seen_lower:
                    seen_lower.add(low)
                    granted.append(scope)

    if has_debug_scopes:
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
            f"https://graph.instagram.com/{_get_graph_api_version()}/me/permissions",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        if perm_resp.status_code == 200:
            payload = perm_resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, list):
                return _parse_permissions_value(data), True
        _log_oauth_stage_failure(
            stage="permission_verification",
            login_mode=login_mode,
            flow=login_mode,
            reason="me_permissions_http_error",
            error_meta=_extract_meta_error_meta(perm_resp),
        )
    except (requests.RequestException, ValueError) as exc:
        _log_oauth_stage_failure(
            stage="permission_verification",
            login_mode=login_mode,
            flow=login_mode,
            reason="me_permissions_exception",
            exc=exc,
        )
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
        app_id = str(getattr(settings, "INSTAGRAM_APP_ID", "") or "").strip()
        redirect_uri = str(getattr(settings, "INSTAGRAM_REDIRECT_URI", "") or "").strip()
        graph_version = _get_graph_api_version()
        if not app_id or not redirect_uri:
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
                "client_id": app_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": scopes,
                "state": raw_state,
            }
        elif use_unified_login:
            # Official Meta Unified Login / Facebook Login for Business: config_id replaces scope.
            auth_base = f"https://www.facebook.com/{graph_version}/dialog/oauth"
            query_params = {
                "client_id": app_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "config_id": config_id,
                "state": raw_state,
            }
        else:
            auth_base = f"https://www.facebook.com/{graph_version}/dialog/oauth"
            query_params = {
                "client_id": app_id,
                "redirect_uri": redirect_uri,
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
        raw_state = str(raw_state or "").strip()
        code = str(code or "").strip()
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

        app_id = str(getattr(settings, "INSTAGRAM_APP_ID", "") or "").strip()
        app_secret = str(getattr(settings, "INSTAGRAM_APP_SECRET", "") or "").strip()
        redirect_uri = str(getattr(settings, "INSTAGRAM_REDIRECT_URI", "") or "").strip()
        graph_version = _get_graph_api_version()
        login_mode = state_obj.login_mode
        use_unified_login = False
        token_type = ""
        oauth_flow = login_mode
        if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
            try:
                token_resp = requests.post(
                    "https://api.instagram.com/oauth/access_token",
                    data={
                        "client_id": app_id,
                        "client_secret": app_secret,
                        "grant_type": "authorization_code",
                        "redirect_uri": redirect_uri,
                        "code": code,
                    },
                    timeout=20,
                )
                if token_resp.status_code >= 400:
                    _log_oauth_stage_failure(
                        stage="code_exchange",
                        login_mode=login_mode,
                        flow=oauth_flow,
                        reason="meta_http_error",
                        error_meta=_extract_meta_error_meta(token_resp),
                    )
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail="Instagram Login token exchange failed.",
                        reason_code="exchange_failed",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
                short_payload = token_resp.json()
            except (requests.RequestException, ValueError) as exc:
                _log_oauth_stage_failure(
                    stage="code_exchange",
                    login_mode=login_mode,
                    flow=oauth_flow,
                    reason="request_exception" if isinstance(exc, requests.RequestException) else "invalid_json",
                    exc=exc,
                )
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail="Instagram Login token exchange failed.",
                    reason_code="exchange_failed",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )

            access_token = str(short_payload.get("access_token") or "").strip()
            ig_user_id = str(short_payload.get("user_id") or "").strip()
            if not access_token or not ig_user_id:
                _log_oauth_stage_failure(
                    stage="code_exchange",
                    login_mode=login_mode,
                    flow=oauth_flow,
                    reason="incomplete_token_response",
                )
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
                        "client_secret": app_secret,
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
            # Facebook Login / Meta Unified Login (config_id): exchange code, detect token type,
            # verify ownership via /debug_token, discover IG Business Account (SYSTEM_USER aware),
            # and verify asset-scoped granted permissions.
            use_unified_login = bool(_get_instagram_config_id())
            oauth_flow = "unified_login" if use_unified_login else "facebook_login"
            fb_data, exchange_error_detail = _exchange_facebook_code(
                graph_version=graph_version,
                app_id=app_id,
                app_secret=app_secret,
                redirect_uri=redirect_uri,
                code=code,
                use_unified_login=use_unified_login,
            )
            if fb_data is None:
                return self._error_response(
                    is_browser_redirect=is_browser_error_redirect,
                    detail=exchange_error_detail,
                    reason_code="exchange_failed",
                    http_status=status.HTTP_400_BAD_REQUEST,
                )

            access_token = str(fb_data.get("access_token") or "").strip()
            expires_at = None
            raw_expires_in = fb_data.get("expires_in")
            if raw_expires_in is not None:
                try:
                    expires_in_seconds = int(raw_expires_in)
                    if expires_in_seconds > 0:
                        expires_at = timezone.now() + timedelta(seconds=expires_in_seconds)
                except (ValueError, TypeError):
                    expires_at = None

            debug_data, _debug_err_meta = _inspect_facebook_token(access_token, flow=oauth_flow)
            if debug_data is not None:
                token_type = str(debug_data.get("type") or "").strip().upper()
                if debug_data.get("is_valid") is not True:
                    _log_oauth_stage_failure(
                        stage="token_debug",
                        login_mode=login_mode,
                        flow=oauth_flow,
                        token_type=token_type,
                        reason="invalid_token",
                    )
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail="Returned Meta token is invalid. Existing connection and token have been preserved.",
                        reason_code="invalid_token",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
                token_app_id = str(debug_data.get("app_id") or "").strip()
                if not token_app_id or token_app_id != app_id:
                    _log_oauth_stage_failure(
                        stage="token_debug",
                        login_mode=login_mode,
                        flow=oauth_flow,
                        token_type=token_type,
                        reason="app_mismatch",
                    )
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
                _log_oauth_stage_failure(
                    stage="token_debug",
                    login_mode=login_mode,
                    flow=oauth_flow,
                    reason="token_verification_failed",
                )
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

            discovered_accounts = _discover_facebook_ig_accounts(
                access_token,
                debug_data=debug_data,
                token_type=token_type,
                use_unified_login=use_unified_login,
                graph_version=graph_version,
            )
            if not discovered_accounts:
                _log_oauth_stage_failure(
                    stage="account_discovery",
                    login_mode=login_mode,
                    flow=oauth_flow,
                    token_type=token_type,
                    reason="no_business_account",
                )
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
            selected = None
            if existing_workspace_fb:
                expected_ig_id = str(existing_workspace_fb.ig_user_id).strip()
                selected = next(
                    (acc for acc in discovered_accounts if acc["ig_user_id"] == expected_ig_id),
                    None,
                )
                if (
                    selected is None
                    and existing_workspace_fb.can_publish
                    and existing_workspace_fb.encrypted_access_token
                ):
                    _log_oauth_stage_failure(
                        stage="account_matching",
                        login_mode=login_mode,
                        flow=oauth_flow,
                        token_type=token_type,
                        reason="account_mismatch",
                    )
                    return self._error_response(
                        is_browser_redirect=is_browser_error_redirect,
                        detail=(
                            "Authorized Instagram business account does not match the currently connected account. "
                            "Existing connection and token have been preserved."
                        ),
                        reason_code="account_mismatch",
                        http_status=status.HTTP_400_BAD_REQUEST,
                    )
            if selected is None:
                selected = discovered_accounts[0]

            page_id = str(selected.get("page_id") or "").strip()
            ig_user_id = str(selected.get("ig_user_id") or "").strip()
            raw_username = str(selected.get("username") or "").strip()
            verified_scopes, permissions_verified = _verify_facebook_permissions(
                access_token,
                debug_data=debug_data,
                page_id=page_id,
                ig_user_id=ig_user_id,
                token_type=token_type,
                flow=oauth_flow,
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
                _log_oauth_stage_failure(
                    stage="permission_verification",
                    login_mode=login_mode,
                    flow=oauth_flow,
                    token_type=token_type,
                    reason="missing_publish_permission",
                )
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
                _log_oauth_stage_failure(
                    stage="permission_verification",
                    login_mode=login_mode,
                    flow=oauth_flow,
                    token_type=token_type,
                    reason="missing_insights_permission",
                )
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
                _log_oauth_stage_failure(
                    stage="permission_verification",
                    login_mode=login_mode,
                    flow=oauth_flow,
                    token_type=token_type,
                    reason="permissions_unverified",
                )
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
        try:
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
        except Exception as exc:
            _log_oauth_stage_failure(
                stage="token_persistence",
                login_mode=login_mode,
                flow=oauth_flow,
                token_type=token_type,
                reason="persistence_failed",
                exc=exc,
            )
            return self._error_response(
                is_browser_redirect=is_browser_error_redirect,
                detail=(
                    "Unable to securely persist the new Instagram token. "
                    "Your existing connection and encrypted token have been preserved."
                ),
                reason_code="token_persistence_failed",
                http_status=status.HTTP_500_INTERNAL_SERVER_ERROR,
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
        data["oauth_flow"] = oauth_flow
        data["token_type"] = token_type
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
