"""
Real Instagram Graph API insights sync, caching, permission diagnostics,
and AnalyticsSnapshot aggregation for Broadcast Analytics.

Invariants:
- Reuses the existing connected InstagramAccount and its encrypted server-side token.
- Never exposes access tokens in API responses, cache, or error messages.
- Preserves real 0 values strictly; unavailable/unsupported metrics stay None (null in JSON).
- Never fabricates metrics or modifies publishing jobs/schedules.
- Reuses the existing AnalyticsSnapshot model (zero schema/migration changes).
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time as dt_time, timedelta, timezone as dt_timezone
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.ai_agents.services import _ist_day_bounds_utc
from apps.instagram.client import InstagramAPIError, InstagramGraphClient, sanitize_meta_error
from apps.instagram.models import InstagramAccount
from apps.news.models import NewsArticle
from apps.publishing.models import ContentDraft, PublishedPost, ScheduledPost
from apps.workspaces.models import Workspace
from .models import AnalyticsSnapshot

logger = logging.getLogger(__name__)
_IST_TZ = ZoneInfo("Asia/Kolkata")

# Meta Graph API v22.0 media & account insight metric sets
REEL_INSIGHT_METRICS_PRIMARY = ["views", "reach", "likes", "comments", "saved", "shares"]
REEL_INSIGHT_METRICS_FALLBACK = ["reach", "likes", "comments", "saved", "shares"]
MEDIA_INSIGHT_METRICS_PRIMARY = ["views", "reach", "likes", "comments", "saved", "shares"]
MEDIA_INSIGHT_METRICS_FALLBACK = ["reach", "likes", "comments", "saved", "shares"]
ACCOUNT_INSIGHT_METRICS_PRIMARY = ["views", "reach"]
ACCOUNT_INSIGHT_METRICS_FALLBACK = ["reach"]

# Required insight permissions by existing login mode (never drops publishing scopes)
INSTAGRAM_LOGIN_INSIGHTS_SCOPE = "instagram_business_manage_insights"
INSTAGRAM_LOGIN_PRESERVED_SCOPES = [
    "instagram_business_basic",
    "instagram_business_content_publish",
]
FACEBOOK_LOGIN_INSIGHTS_SCOPE = "instagram_manage_insights"
FACEBOOK_LOGIN_PRESERVED_SCOPES = [
    "instagram_basic",
    "instagram_content_publish",
    "pages_show_list",
    "pages_read_engagement",
]

_PERMISSION_ERROR_CODES = {10, 190, 200, 299}
_RATE_LIMIT_ERROR_CODES = {4, 17, 32, 613}
_UNSUPPORTED_METRIC_TOKENS = (
    "does not support",
    "not supported",
    "valid insights metric",
    "must be one of",
    "invalid metric",
    "deprecated",
    "unavailable",
    "cannot be retrieved",
)
_PERMISSION_ERROR_TOKENS = (
    "permission",
    "not authorized",
    "insufficient",
    "oauthexception",
    "requires instagram_manage_insights",
    "requires instagram_business_manage_insights",
    "capability",
    "access token",
    "session has expired",
)

_SYNC_META_CACHE_TTL = 300  # 5 min cache for sync status
_RATE_LIMIT_COOLDOWN_SECONDS = 300  # 5 min cooldown after Meta 429/rate-limit
_DEFAULT_AUTO_CACHE_SECONDS = 300  # 5 min cache window for non-forced refresh


def _ist_today(now: datetime | None = None) -> date:
    ref = now or timezone.now()
    if not timezone.is_aware(ref):
        ref = timezone.make_aware(ref, dt_timezone.utc)
    return ref.astimezone(_IST_TZ).date()


def _sync_meta_key(workspace_id: Any) -> str:
    return f"analytics:ig_sync_meta:{workspace_id}"


def _overview_cache_key(
    workspace_id: Any,
    days: int | None,
    start_date: str,
    end_date: str,
    post_type: str,
) -> str:
    return f"analytics:overview:{workspace_id}:{days}:{start_date}:{end_date}:{post_type}"


def invalidate_analytics_cache(workspace_id: Any) -> None:
    """Clear known overview cache variants after a real insights refresh."""
    for d in (7, 14, 30, 90, 365, None):
        for pt in ("all", "reel", "image", "carousel"):
            cache.delete(_overview_cache_key(workspace_id, d, "", "", pt))


def get_required_insights_scope(login_mode: str) -> str:
    if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
        return INSTAGRAM_LOGIN_INSIGHTS_SCOPE
    return FACEBOOK_LOGIN_INSIGHTS_SCOPE


def build_reauth_scopes(login_mode: str, existing_scopes: list[str] | None = None, *, include_insights: bool = True) -> list[str]:
    """
    Build the OAuth scopes list while strictly preserving every existing publishing
    and basic scope. Adds the login-mode-appropriate insights scope only when requested.
    """
    base = list(
        INSTAGRAM_LOGIN_PRESERVED_SCOPES
        if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
        else FACEBOOK_LOGIN_PRESERVED_SCOPES
    )
    merged: list[str] = []
    seen: set[str] = set()
    for s in [*(existing_scopes or []), *base]:
        cleaned = str(s or "").strip()
        if cleaned and cleaned not in seen:
            merged.append(cleaned)
            seen.add(cleaned)
    if include_insights:
        ins_scope = get_required_insights_scope(login_mode)
        if ins_scope not in seen:
            merged.append(ins_scope)
    return merged


def diagnose_insights_permissions(
    account: InstagramAccount | None,
    *,
    meta_permission_error: str = "",
) -> dict[str, Any]:
    """
    Diagnose whether the connected account has the insights scope required by its
    existing login method (Instagram Login vs Facebook Login).
    Never exposes access tokens.
    """
    if account is None:
        return {
            "account_connected": False,
            "login_mode": "",
            "granted_scopes": [],
            "required_insights_scope": "",
            "missing_scopes": [],
            "has_insights_permission": False,
            "reauth_required": False,
            "recommended_scopes": [],
            "preserved_publishing_scopes": [],
            "reason": "No connected Instagram professional account found for this workspace.",
        }

    login_mode = str(account.login_mode or InstagramAccount.LoginMode.INSTAGRAM_LOGIN)
    granted = [str(s).strip() for s in (account.granted_scopes or []) if str(s).strip()]
    granted_lower = {s.lower() for s in granted}
    required_scope = get_required_insights_scope(login_mode)
    accepted = (
        {INSTAGRAM_LOGIN_INSIGHTS_SCOPE, FACEBOOK_LOGIN_INSIGHTS_SCOPE}
        if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
        else {FACEBOOK_LOGIN_INSIGHTS_SCOPE}
    )
    has_scope = bool(granted_lower & accepted)
    if meta_permission_error:
        has_scope = False

    missing = [] if has_scope else [required_scope]
    preserved_pub = [
        s for s in (
            INSTAGRAM_LOGIN_PRESERVED_SCOPES
            if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
            else FACEBOOK_LOGIN_PRESERVED_SCOPES
        )
        if s.lower() in granted_lower or s.endswith("content_publish") or s.endswith("basic")
    ]
    recommended = build_reauth_scopes(login_mode, granted, include_insights=True)

    reason = ""
    if meta_permission_error:
        reason = meta_permission_error
    elif not has_scope:
        mode_label = "Instagram Login" if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN else "Facebook Login"
        reason = (
            f"Missing '{required_scope}' permission for {mode_label}. "
            "Reauthorize to read real Instagram insights while keeping existing publishing permissions."
        )

    return {
        "account_connected": account.status in {InstagramAccount.Status.CONNECTED, InstagramAccount.Status.EXPIRING},
        "login_mode": login_mode,
        "granted_scopes": granted,
        "required_insights_scope": required_scope,
        "missing_scopes": missing,
        "has_insights_permission": has_scope,
        "reauth_required": not has_scope,
        "recommended_scopes": recommended,
        "preserved_publishing_scopes": preserved_pub,
        "reason": reason,
    }


def _is_permission_error(exc: InstagramAPIError) -> bool:
    if exc.error_code in _PERMISSION_ERROR_CODES or exc.status_code in {401, 403}:
        return True
    msg_low = str(exc).lower()
    return any(tok in msg_low for tok in _PERMISSION_ERROR_TOKENS)


def _is_rate_limit_error(exc: InstagramAPIError) -> bool:
    return (
        exc.error_class == "rate_limit"
        or exc.status_code == 429
        or exc.error_code in _RATE_LIMIT_ERROR_CODES
    )


def _is_unsupported_metric_error(exc: InstagramAPIError) -> bool:
    if exc.error_code == 100:
        return True
    msg_low = str(exc).lower()
    return any(tok in msg_low for tok in _UNSUPPORTED_METRIC_TOKENS)


def _pick_connected_account(workspace: Workspace) -> InstagramAccount | None:
    return (
        InstagramAccount.objects.filter(
            workspace=workspace,
            status__in=[InstagramAccount.Status.CONNECTED, InstagramAccount.Status.EXPIRING],
        )
        .order_by("-can_publish", "-last_verified_at", "-updated_at")
        .first()
        or InstagramAccount.objects.filter(workspace=workspace).order_by("-updated_at").first()
    )


def _fetch_media_insights_with_fallback(
    client: InstagramGraphClient,
    post: PublishedPost,
) -> tuple[dict[str, int | None], list[str], str]:
    """
    Fetch supported media insights for one PublishedPost without converting missing
    metrics into zeros. Returns (metrics_dict, unsupported_metrics, error_message).
    """
    is_reel = post.post_type == ContentDraft.PostType.REEL
    primary = list(REEL_INSIGHT_METRICS_PRIMARY if is_reel else MEDIA_INSIGHT_METRICS_PRIMARY)
    fallback = list(REEL_INSIGHT_METRICS_FALLBACK if is_reel else MEDIA_INSIGHT_METRICS_FALLBACK)
    unsupported: list[str] = []

    try:
        data = client.get_media_insights(post.ig_media_id, primary)
        for m in primary:
            if m not in data or data[m] is None:
                unsupported.append(m)
        return data, unsupported, ""
    except InstagramAPIError as exc:
        if _is_rate_limit_error(exc) or _is_permission_error(exc):
            raise
        if not _is_unsupported_metric_error(exc):
            return {}, primary, sanitize_meta_error(exc, client.access_token, max_length=240)

    # Retry with fallback subset if Meta rejected an unsupported metric (e.g., views on older media)
    try:
        data = client.get_media_insights(post.ig_media_id, fallback)
        if "views" not in data:
            data["views"] = None
            unsupported.append("views")
        for m in fallback:
            if m not in data or data[m] is None:
                unsupported.append(m)
        return data, list(dict.fromkeys(unsupported)), ""
    except InstagramAPIError as exc:
        if _is_rate_limit_error(exc) or _is_permission_error(exc):
            raise
        if not _is_unsupported_metric_error(exc):
            return {}, primary, sanitize_meta_error(exc, client.access_token, max_length=240)

    # Last-resort per-metric query so one unsupported metric never hides real metrics
    collected: dict[str, int | None] = {}
    for metric in primary:
        try:
            one = client.get_media_insights(post.ig_media_id, [metric])
            val = one.get(metric)
            collected[metric] = val
            if val is None:
                unsupported.append(metric)
        except InstagramAPIError as inner_exc:
            if _is_rate_limit_error(inner_exc) or _is_permission_error(inner_exc):
                raise
            collected[metric] = None
            unsupported.append(metric)
    return collected, list(dict.fromkeys(unsupported)), ""


def _fetch_account_insights_safe(
    client: InstagramGraphClient,
    *,
    now: datetime,
) -> dict[str, Any]:
    """
    Fetch real account-level followers_count (profile edge) and insights (views/reach)
    independently from media insights. Preserves real 0s and leaves unavailable values as None.
    """
    result: dict[str, Any] = {
        "followers_count": None,
        "views": None,
        "reach": None,
        "error": "",
        "permission_error": "",
        "rate_limited": False,
        "has_any_metric": False,
    }

    # 1. Profile edge (followers_count)
    try:
        prof = client.get_account_profile_metrics()
        if prof.get("followers_count") is not None:
            result["followers_count"] = prof["followers_count"]
            result["has_any_metric"] = True
    except InstagramAPIError as exc:
        if _is_rate_limit_error(exc):
            result["rate_limited"] = True
            result["error"] = "Meta API rate limit reached while reading account metrics. Try again shortly."
            return result
        if _is_permission_error(exc):
            result["permission_error"] = sanitize_meta_error(exc, client.access_token, max_length=260)
        else:
            result["error"] = sanitize_meta_error(exc, client.access_token, max_length=240)

    # 2. Account insights edge (24-hour window in UTC)
    until_ts = int(now.timestamp())
    since_ts = int((now - timedelta(days=1)).timestamp())
    try:
        ins = client.get_account_insights(
            ACCOUNT_INSIGHT_METRICS_PRIMARY,
            period="day",
            since=since_ts,
            until=until_ts,
            metric_type="total_value",
        )
        for key in ("views", "reach"):
            if key in ins and ins[key] is not None:
                result[key] = ins[key]
                result["has_any_metric"] = True
    except InstagramAPIError as exc:
        if _is_rate_limit_error(exc):
            result["rate_limited"] = True
            result["error"] = "Meta API rate limit reached while reading account insights. Try again shortly."
            return result
        if _is_permission_error(exc):
            result["permission_error"] = sanitize_meta_error(exc, client.access_token, max_length=260)
            return result
        if _is_unsupported_metric_error(exc):
            try:
                ins_fb = client.get_account_insights(
                    ACCOUNT_INSIGHT_METRICS_FALLBACK,
                    period="day",
                    since=since_ts,
                    until=until_ts,
                )
                if "reach" in ins_fb and ins_fb["reach"] is not None:
                    result["reach"] = ins_fb["reach"]
                    result["has_any_metric"] = True
            except InstagramAPIError as fb_exc:
                if _is_rate_limit_error(fb_exc):
                    result["rate_limited"] = True
                    result["error"] = "Meta API rate limit reached while reading account insights. Try again shortly."
                elif _is_permission_error(fb_exc):
                    result["permission_error"] = sanitize_meta_error(fb_exc, client.access_token, max_length=260)
                else:
                    result["error"] = sanitize_meta_error(fb_exc, client.access_token, max_length=240)
        else:
            result["error"] = sanitize_meta_error(exc, client.access_token, max_length=240)

    return result


def sync_instagram_insights(
    workspace: Workspace,
    *,
    days: int | None = 30,
    limit: int = 50,
    force: bool = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Sync real account & media insights from Meta Graph API into AnalyticsSnapshot rows.
    Respects rate-limit cooldowns and cache windows. Never exposes tokens or fabricates metrics.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    today_ist = _ist_today(check_now)

    account = _pick_connected_account(workspace)
    if account is None:
        return {
            "synced": False,
            "cached": False,
            "status": "no_account",
            "reason": "No Instagram professional account is connected for this workspace.",
            "media_synced": 0,
            "media_failed": 0,
            "account_synced": False,
            "rate_limited": False,
            "reauth_required": False,
            "permissions": diagnose_insights_permissions(None),
            "last_synced_at": None,
        }

    if account.status not in {InstagramAccount.Status.CONNECTED, InstagramAccount.Status.EXPIRING}:
        return {
            "synced": False,
            "cached": False,
            "status": "disconnected",
            "reason": f"Instagram account status is '{account.status}'. Reconnect your account to fetch insights.",
            "media_synced": 0,
            "media_failed": 0,
            "account_synced": False,
            "rate_limited": False,
            "reauth_required": True,
            "permissions": diagnose_insights_permissions(
                account,
                meta_permission_error=f"Instagram account status is '{account.status}'.",
            ),
            "last_synced_at": None,
        }

    if not (account.encrypted_access_token or "").strip():
        return {
            "synced": False,
            "cached": False,
            "status": "missing_token",
            "reason": "Instagram account has no stored server-side access token.",
            "media_synced": 0,
            "media_failed": 0,
            "account_synced": False,
            "rate_limited": False,
            "reauth_required": True,
            "permissions": diagnose_insights_permissions(
                account,
                meta_permission_error="Instagram account has no stored server-side access token.",
            ),
            "last_synced_at": None,
        }

    if account.token_expires_at and account.token_expires_at <= check_now:
        return {
            "synced": False,
            "cached": False,
            "status": "token_expired",
            "reason": "Instagram access token has expired. Refresh or reconnect the account.",
            "media_synced": 0,
            "media_failed": 0,
            "account_synced": False,
            "rate_limited": False,
            "reauth_required": True,
            "permissions": diagnose_insights_permissions(
                account,
                meta_permission_error="Instagram access token has expired.",
            ),
            "last_synced_at": None,
        }

    # Check rate-limit cooldown or non-forced cache window
    meta_cache_key = _sync_meta_key(workspace.id)
    prev_meta = cache.get(meta_cache_key)
    if isinstance(prev_meta, dict):
        cooldown_until = prev_meta.get("rate_limited_until")
        if cooldown_until:
            try:
                cd_dt = datetime.fromisoformat(str(cooldown_until))
                if cd_dt > check_now:
                    return {
                        "synced": False,
                        "cached": True,
                        "status": "rate_limited",
                        "reason": prev_meta.get("reason") or "Meta API rate limit cooldown active. Showing cached snapshots.",
                        "media_synced": 0,
                        "media_failed": 0,
                        "account_synced": False,
                        "rate_limited": True,
                        "reauth_required": False,
                        "permissions": diagnose_insights_permissions(account),
                        "last_synced_at": prev_meta.get("last_synced_at"),
                    }
            except ValueError:
                pass
        if not force and prev_meta.get("last_synced_at"):
            try:
                last_dt = datetime.fromisoformat(str(prev_meta["last_synced_at"]))
                cache_ttl = int(getattr(settings, "ANALYTICS_SYNC_CACHE_SECONDS", _DEFAULT_AUTO_CACHE_SECONDS) or _DEFAULT_AUTO_CACHE_SECONDS)
                if (check_now - last_dt).total_seconds() < cache_ttl:
                    return {
                        "synced": False,
                        "cached": True,
                        "status": "cached",
                        "reason": "Using recently synced Instagram insights cache.",
                        "media_synced": 0,
                        "media_failed": 0,
                        "account_synced": False,
                        "rate_limited": False,
                        "reauth_required": bool(prev_meta.get("reauth_required")),
                        "permissions": diagnose_insights_permissions(account, meta_permission_error=str(prev_meta.get("permission_error") or "")),
                        "last_synced_at": prev_meta.get("last_synced_at"),
                    }
            except ValueError:
                pass

    try:
        client = InstagramGraphClient(account)
    except Exception as exc:
        err = sanitize_meta_error(exc, max_length=240)
        return {
            "synced": False,
            "cached": False,
            "status": "client_error",
            "reason": f"Unable to initialize Instagram client: {err}",
            "media_synced": 0,
            "media_failed": 0,
            "account_synced": False,
            "rate_limited": False,
            "reauth_required": False,
            "permissions": diagnose_insights_permissions(account),
            "last_synced_at": None,
        }

    # 1. Fetch account-level insights separately
    account_res = _fetch_account_insights_safe(client, now=check_now)
    account_synced = False
    rate_limited = bool(account_res.get("rate_limited"))
    permission_error = str(account_res.get("permission_error") or "")
    errors: list[str] = []
    if account_res.get("error"):
        errors.append(str(account_res["error"]))

    if account_res.get("has_any_metric"):
        AnalyticsSnapshot.objects.update_or_create(
            workspace=workspace,
            instagram_account=account,
            published_post=None,
            snapshot_date=today_ist,
            defaults={
                "reach": account_res["reach"],
                "views": account_res["views"],
                "followers_count": account_res["followers_count"],
                "likes": None,
                "comments": None,
                "shares": None,
                "saves": None,
            },
        )
        account_synced = True

    # 2. Fetch media insights for published posts with ig_media_id
    media_synced = 0
    media_failed = 0
    media_errors: dict[str, str] = {}
    if not rate_limited:
        posts_qs = (
            PublishedPost.objects.filter(
                workspace=workspace,
                instagram_account=account,
            )
            .exclude(ig_media_id="")
            .order_by("-published_at")
        )
        if days is not None:
            posts_qs = posts_qs.filter(published_at__gte=check_now - timedelta(days=max(1, min(int(days), 365))))
        posts = list(posts_qs[: max(1, min(int(limit or 50), 100))])

        for post in posts:
            try:
                metrics, unsupported, m_err = _fetch_media_insights_with_fallback(client, post)
            except InstagramAPIError as exc:
                if _is_rate_limit_error(exc):
                    rate_limited = True
                    msg = "Meta API rate limit reached while fetching media insights. Remaining posts will retry after cooldown."
                    errors.append(msg)
                    break
                if _is_permission_error(exc):
                    permission_error = sanitize_meta_error(exc, client.access_token, max_length=260)
                    errors.append(permission_error)
                    break
                media_failed += 1
                media_errors[str(post.id)] = sanitize_meta_error(exc, client.access_token, max_length=200)
                continue

            if m_err:
                media_failed += 1
                media_errors[str(post.id)] = m_err
                continue

            has_real_metric = any(
                metrics.get(k) is not None
                for k in ("views", "reach", "likes", "comments", "saved", "shares")
            )
            if has_real_metric:
                AnalyticsSnapshot.objects.update_or_create(
                    workspace=workspace,
                    instagram_account=account,
                    published_post=post,
                    snapshot_date=today_ist,
                    defaults={
                        "views": metrics.get("views"),
                        "reach": metrics.get("reach"),
                        "likes": metrics.get("likes"),
                        "comments": metrics.get("comments"),
                        "saves": metrics.get("saved"),
                        "shares": metrics.get("shares"),
                        "followers_count": None,
                    },
                )
                media_synced += 1
            elif unsupported:
                media_failed += 1
                media_errors[str(post.id)] = "Meta returned no supported insight metrics for this post."

    last_synced_iso = check_now.isoformat()
    meta_payload: dict[str, Any] = {
        "last_synced_at": last_synced_iso,
        "rate_limited": rate_limited,
        "permission_error": permission_error,
        "reauth_required": bool(permission_error),
        "media_errors": media_errors,
        "reason": errors[0] if errors else "",
    }
    if rate_limited:
        meta_payload["rate_limited_until"] = (check_now + timedelta(seconds=_RATE_LIMIT_COOLDOWN_SECONDS)).isoformat()
    cache.set(meta_cache_key, meta_payload, timeout=_SYNC_META_CACHE_TTL)
    invalidate_analytics_cache(workspace.id)

    permissions_diag = diagnose_insights_permissions(account, meta_permission_error=permission_error)
    if rate_limited:
        sync_status = "rate_limited"
    elif permission_error:
        sync_status = "permission_required"
    elif media_synced > 0 or account_synced:
        sync_status = "ok"
    elif errors:
        sync_status = "error"
    else:
        sync_status = "no_data"

    return {
        "synced": bool(media_synced > 0 or account_synced),
        "cached": False,
        "status": sync_status,
        "reason": (
            errors[0]
            if errors
            else (
                "No published Instagram posts had available insight metrics yet."
                if sync_status == "no_data"
                else ""
            )
        ),
        "media_synced": media_synced,
        "media_failed": media_failed,
        "account_synced": account_synced,
        "rate_limited": rate_limited,
        "reauth_required": bool(permissions_diag["reauth_required"]),
        "permissions": permissions_diag,
        "last_synced_at": last_synced_iso,
    }


def auto_sync_due_instagram_insights(
    workspace: Workspace,
    *,
    interval_seconds: int | None = None,
    days: int = 7,
    limit: int = 25,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Best-effort periodic insights sync throttled by BOTH cache and persisted
    AnalyticsSnapshot.updated_at so process restarts/cold starts never hammer Meta API.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)
    min_interval = max(
        300,
        int(
            interval_seconds
            if interval_seconds is not None
            else (getattr(settings, "ANALYTICS_AUTO_SYNC_INTERVAL_SECONDS", 3600) or 3600)
        ),
    )

    latest_snap_at = (
        AnalyticsSnapshot.objects.filter(workspace=workspace)
        .order_by("-updated_at")
        .values_list("updated_at", flat=True)
        .first()
    )
    if latest_snap_at is not None:
        if not timezone.is_aware(latest_snap_at):
            latest_snap_at = timezone.make_aware(latest_snap_at, dt_timezone.utc)
        age_seconds = (check_now - latest_snap_at).total_seconds()
        if age_seconds < min_interval:
            return {
                "synced": False,
                "cached": True,
                "status": "skipped_fresh",
                "reason": f"Latest analytics snapshot is {int(max(0, age_seconds))}s old (interval {min_interval}s).",
                "last_synced_at": latest_snap_at.isoformat(),
                "media_synced": 0,
                "media_failed": 0,
                "account_synced": False,
            }

    return sync_instagram_insights(
        workspace,
        days=days,
        limit=limit,
        force=False,
        now=check_now,
    )


def _compute_engagement_total(
    likes: int | None,
    comments: int | None,
    saves: int | None,
    shares: int | None,
) -> int | None:
    vals = [v for v in (likes, comments, saves, shares) if v is not None]
    if not vals:
        return None
    return sum(vals)


def _compute_engagement_rate(engagement: int | None, reach: int | None, views: int | None) -> float | None:
    if engagement is None:
        return None
    denom = reach if (reach is not None and reach > 0) else (views if (views is not None and views > 0) else None)
    if denom is None:
        return None
    return round((engagement / denom) * 100.0, 2)


def _sum_optional(values: list[int | None]) -> int | None:
    non_null = [v for v in values if v is not None]
    if not non_null:
        return None
    return sum(non_null)


def _parse_iso_date(raw: str | None) -> date | None:
    cleaned = str(raw or "").strip()
    if not cleaned or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None


def build_analytics_overview(
    workspace: Workspace,
    *,
    days: int | None = 30,
    start_date_str: str | None = None,
    end_date_str: str | None = None,
    post_type: str = "all",
    now: datetime | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """
    Build the full Broadcast Analytics payload strictly from real PostgreSQL/SQLite
    PublishedPost and AnalyticsSnapshot records. Unavailable metrics stay None.
    """
    check_now = now or timezone.now()
    if not timezone.is_aware(check_now):
        check_now = timezone.make_aware(check_now, dt_timezone.utc)

    pt = str(post_type or "all").strip().lower()
    if pt not in {"all", "reel", "image", "carousel"}:
        pt = "all"

    start_d = _parse_iso_date(start_date_str)
    end_d = _parse_iso_date(end_date_str)
    eff_days = None if (start_d or end_d) else (max(1, min(int(days), 365)) if days is not None else 30)
    if start_d and end_d and start_d > end_d:
        start_d, end_d = end_d, start_d

    cache_key = _overview_cache_key(
        workspace.id,
        eff_days,
        start_d.isoformat() if start_d else "",
        end_d.isoformat() if end_d else "",
        pt,
    )
    if use_cache:
        cached = cache.get(cache_key)
        if isinstance(cached, dict):
            return {**cached, "cached": True}

    start_utc_today, end_utc_today = _ist_day_bounds_utc()
    account = _pick_connected_account(workspace)
    sync_meta = cache.get(_sync_meta_key(workspace.id))
    sync_meta_dict = sync_meta if isinstance(sync_meta, dict) else {}
    permission_error = str(sync_meta_dict.get("permission_error") or "")
    media_errors = sync_meta_dict.get("media_errors") if isinstance(sync_meta_dict.get("media_errors"), dict) else {}
    permissions = diagnose_insights_permissions(account, meta_permission_error=permission_error)

    # Global workspace counts (compatible with existing AnalyticsOverviewView)
    all_published_qs = PublishedPost.objects.filter(workspace=workspace)
    published_count = all_published_qs.count()
    published_reels_count = all_published_qs.filter(post_type=ContentDraft.PostType.REEL).count()
    published_images_count = all_published_qs.filter(post_type=ContentDraft.PostType.IMAGE).count()
    published_with_media_id = all_published_qs.exclude(ig_media_id="").count()
    failed_count = ScheduledPost.objects.filter(workspace=workspace, status="failed").count()
    unique_articles = NewsArticle.objects.filter(workspace=workspace, is_duplicate=False).count()
    collected_today_ist = NewsArticle.objects.filter(
        workspace=workspace,
        is_duplicate=False,
        created_at__gte=start_utc_today,
        created_at__lt=end_utc_today,
    ).count()

    # Date filter window for posts & snapshots
    posts_qs = all_published_qs.select_related("draft").order_by("-published_at")
    account_snaps_qs = AnalyticsSnapshot.objects.filter(
        workspace=workspace,
        published_post__isnull=True,
    ).order_by("-snapshot_date", "-updated_at")
    if start_d:
        start_dt = datetime.combine(start_d, dt_time(0, 0, 0), tzinfo=_IST_TZ).astimezone(dt_timezone.utc)
        posts_qs = posts_qs.filter(published_at__gte=start_dt)
        account_snaps_qs = account_snaps_qs.filter(snapshot_date__gte=start_d)
    if end_d:
        end_dt = datetime.combine(end_d + timedelta(days=1), dt_time(0, 0, 0), tzinfo=_IST_TZ).astimezone(dt_timezone.utc)
        posts_qs = posts_qs.filter(published_at__lt=end_dt)
        account_snaps_qs = account_snaps_qs.filter(snapshot_date__lte=end_d)
    if eff_days is not None:
        cutoff_dt = check_now - timedelta(days=eff_days)
        cutoff_date = _ist_today(cutoff_dt)
        posts_qs = posts_qs.filter(published_at__gte=cutoff_dt)
        account_snaps_qs = account_snaps_qs.filter(snapshot_date__gte=cutoff_date)

    if pt != "all":
        posts_qs = posts_qs.filter(post_type=pt)

    filtered_posts = list(posts_qs[:100])
    post_ids = [p.id for p in filtered_posts]

    # Latest AnalyticsSnapshot per published post
    latest_snap_by_post: dict[Any, AnalyticsSnapshot] = {}
    if post_ids:
        for snap in (
            AnalyticsSnapshot.objects.filter(workspace=workspace, published_post_id__in=post_ids)
            .order_by("published_post_id", "-snapshot_date", "-updated_at")
        ):
            if snap.published_post_id not in latest_snap_by_post:
                latest_snap_by_post[snap.published_post_id] = snap

    account_snaps = list(account_snaps_qs[:30])
    latest_account_snap = account_snaps[0] if account_snaps else None

    # Last-synced timestamp from real DB snapshots or sync cache
    latest_db_snap = (
        AnalyticsSnapshot.objects.filter(workspace=workspace)
        .order_by("-updated_at")
        .values_list("updated_at", flat=True)
        .first()
    )
    last_synced_at = sync_meta_dict.get("last_synced_at") or (
        latest_db_snap.isoformat() if latest_db_snap else None
    )

    default_unavail_reason = ""
    if not account:
        default_unavail_reason = "No Instagram account connected."
    elif permissions["reauth_required"]:
        default_unavail_reason = permissions["reason"] or "Missing Instagram insights permission."
    elif sync_meta_dict.get("rate_limited"):
        default_unavail_reason = str(sync_meta_dict.get("reason") or "Meta API rate limit reached.")
    else:
        default_unavail_reason = "Not yet synced from Meta Graph API. Click Refresh Insights."

    media_performance: list[dict[str, Any]] = []
    for post in filtered_posts:
        snap = latest_snap_by_post.get(post.id)
        views = snap.views if snap else None
        reach = snap.reach if snap else None
        likes = snap.likes if snap else None
        comments = snap.comments if snap else None
        saves = snap.saves if snap else None
        shares = snap.shares if snap else None
        eng_total = _compute_engagement_total(likes, comments, saves, shares)
        eng_rate = _compute_engagement_rate(eng_total, reach, views)

        unavailable_metrics = [
            name
            for name, val in (
                ("views", views),
                ("reach", reach),
                ("likes", likes),
                ("comments", comments),
                ("saved", saves),
                ("shares", shares),
            )
            if val is None
        ]
        post_err = str(media_errors.get(str(post.id)) or "")
        if snap:
            item_status = "partial" if unavailable_metrics else "available"
            reason = (
                f"Meta did not return: {', '.join(unavailable_metrics)}."
                if unavailable_metrics
                else ""
            )
        elif not post.ig_media_id:
            item_status = "missing_media_id"
            reason = "Published post has no Instagram media ID."
        else:
            item_status = "unavailable"
            reason = post_err or default_unavail_reason

        title = (
            (post.draft.title if post.draft_id and post.draft else "")
            or (post.draft.caption[:90] if post.draft_id and post.draft and post.draft.caption else "")
            or f"Instagram {post.post_type.title()} ({post.ig_media_id or str(post.id)[:8]})"
        )
        media_performance.append(
            {
                "published_post_id": str(post.id),
                "draft_id": str(post.draft_id) if post.draft_id else None,
                "title": title,
                "post_type": post.post_type,
                "ig_media_id": post.ig_media_id,
                "permalink": post.permalink,
                "published_at": post.published_at.isoformat() if post.published_at else None,
                "snapshot_date": snap.snapshot_date.isoformat() if snap else None,
                "synced_at": snap.updated_at.isoformat() if snap else None,
                "views": views,
                "reach": reach,
                "likes": likes,
                "comments": comments,
                "saves": saves,
                "shares": shares,
                "engagement_total": eng_total,
                "engagement_rate": eng_rate,
                "unavailable_metrics": unavailable_metrics,
                "status": item_status,
                "reason": reason,
            }
        )

    # Top-performing Reels (only those with at least one real synced metric)
    reel_candidates = [
        item
        for item in media_performance
        if item["post_type"] == ContentDraft.PostType.REEL
        and any(
            item[k] is not None
            for k in ("views", "reach", "likes", "comments", "saves", "shares")
        )
    ]
    reel_candidates.sort(
        key=lambda x: (
            x["views"] if x["views"] is not None else -1,
            x["reach"] if x["reach"] is not None else -1,
            x["engagement_total"] if x["engagement_total"] is not None else -1,
        ),
        reverse=True,
    )
    top_reels = reel_candidates[:5]

    total_views = _sum_optional([m["views"] for m in media_performance])
    total_reach = _sum_optional([m["reach"] for m in media_performance])
    total_likes = _sum_optional([m["likes"] for m in media_performance])
    total_comments = _sum_optional([m["comments"] for m in media_performance])
    total_saves = _sum_optional([m["saves"] for m in media_performance])
    total_shares = _sum_optional([m["shares"] for m in media_performance])
    total_engagement = _compute_engagement_total(total_likes, total_comments, total_saves, total_shares)
    avg_engagement_rate = _compute_engagement_rate(total_engagement, total_reach, total_views)

    reels_with_views = [m["views"] for m in media_performance if m["post_type"] == "reel" and m["views"] is not None]
    reel_views_total = sum(reels_with_views) if reels_with_views else None

    account_insights = {
        "snapshot_date": latest_account_snap.snapshot_date.isoformat() if latest_account_snap else None,
        "updated_at": latest_account_snap.updated_at.isoformat() if latest_account_snap else None,
        "reach": latest_account_snap.reach if latest_account_snap else None,
        "views": latest_account_snap.views if latest_account_snap else None,
        "followers_count": latest_account_snap.followers_count if latest_account_snap else None,
        "unavailable_reason": "" if latest_account_snap else default_unavail_reason,
    }

    snapshots_payload = [
        {
            "snapshot_date": s.snapshot_date.isoformat(),
            "reach": s.reach,
            "views": s.views,
            "likes": s.likes,
            "comments": s.comments,
            "shares": s.shares,
            "saves": s.saves,
            "followers_count": s.followers_count,
        }
        for s in account_snaps
    ]
    # Also allow legacy insights_available to reflect real synced media OR account snapshots
    has_any_insights = bool(account_snaps or latest_snap_by_post)

    if sync_meta_dict.get("rate_limited"):
        insights_status = "rate_limited"
    elif permissions["reauth_required"] and not has_any_insights:
        insights_status = "permission_required"
    elif has_any_insights:
        insights_status = "available"
    else:
        insights_status = "not_synced"

    payload = {
        "published_posts": published_count,
        "published_reels_count": published_reels_count,
        "published_images_count": published_images_count,
        "published_with_media_id_count": published_with_media_id,
        "failed_posts": failed_count,
        "collected_articles": unique_articles,
        "collected_today_ist": collected_today_ist,
        "insights_available": has_any_insights,
        "insights_status": insights_status,
        "insights_reason": "" if has_any_insights else default_unavail_reason,
        "rate_limited": bool(sync_meta_dict.get("rate_limited")),
        "last_synced_at": last_synced_at,
        "cached": False,
        "account_connected": bool(account and account.status in {InstagramAccount.Status.CONNECTED, InstagramAccount.Status.EXPIRING}),
        "account_username": account.username if account else "",
        "account_login_mode": account.login_mode if account else "",
        "account_status": account.status if account else "disconnected",
        "permissions": permissions,
        "account_insights": account_insights,
        "summary": {
            "total_views": total_views,
            "reel_views": reel_views_total,
            "total_reach": total_reach,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "total_saves": total_saves,
            "total_shares": total_shares,
            "total_engagement": total_engagement,
            "engagement_rate": avg_engagement_rate,
            "posts_in_range": len(media_performance),
            "posts_with_insights": len(latest_snap_by_post),
        },
        "top_reels": top_reels,
        "media_performance": media_performance,
        "snapshots": snapshots_payload,
        "date_filter": {
            "days": eff_days,
            "start_date": start_d.isoformat() if start_d else None,
            "end_date": end_d.isoformat() if end_d else None,
            "post_type": pt,
        },
    }
    cache.set(cache_key, payload, timeout=60)
    return payload
