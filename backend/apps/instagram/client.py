"""
Official Meta Instagram Graph API Client (Agent 10).
Supports both Facebook Login (graph.facebook.com) and Instagram Login (graph.instagram.com)
modes with Authorization: Bearer headers, token redaction, environment-enforced Dry Run,
explicit live publishing authorization, SSRF-safe Cloudinary media validation,
container readiness polling (FINISHED / IN_PROGRESS / ERROR / EXPIRED / PUBLISHED),
persisted container IDs, atomic locking, and timeout reconciliation.
Never uses unofficial APIs, Selenium, or password scraping.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, time as dt_time, timedelta, timezone as dt_timezone
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.ai_agents.services import classify_image_rights
from apps.core.security import validate_external_url
from apps.instagram.models import InstagramAccount
from apps.news.rights import check_article_rights_for_publishing, get_article_effective_rights_status
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost, PublishingAttempt, ScheduledPost
from apps.videos.models import VideoProject
from apps.workspaces.models import Workspace

_IST_TZ = ZoneInfo("Asia/Kolkata")


def get_max_auto_reels_daily() -> int:
    raw = int(getattr(settings, "MAX_AUTO_REELS_DAILY", 12) or 12)
    return max(1, min(raw, 12))


def get_max_auto_images_daily() -> int:
    raw = int(getattr(settings, "MAX_AUTO_IMAGES_DAILY", 24) or 24)
    return max(1, min(raw, 24))


def get_max_auto_posts_daily() -> int:
    raw = int(getattr(settings, "MAX_AUTO_POSTS_DAILY", 36) or 36)
    return max(1, min(raw, 36))


def _ist_day_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    ref = _to_utc_aware(now or timezone.now())
    ist_date = ref.astimezone(_IST_TZ).date()
    start_ist = datetime.combine(ist_date, dt_time(0, 0, 0), tzinfo=_IST_TZ)
    end_ist = start_ist + timedelta(days=1)
    return start_ist.astimezone(dt_timezone.utc), end_ist.astimezone(dt_timezone.utc)


def count_published_reels_today_ist(workspace: Workspace, *, now: datetime | None = None) -> int:
    start_utc, end_utc = _ist_day_bounds(now)
    return PublishedPost.objects.filter(
        workspace=workspace,
        post_type=ContentDraft.PostType.REEL,
        published_at__gte=start_utc,
        published_at__lt=end_utc,
    ).count()


def count_published_images_today_ist(workspace: Workspace, *, now: datetime | None = None) -> int:
    start_utc, end_utc = _ist_day_bounds(now)
    return PublishedPost.objects.filter(
        workspace=workspace,
        post_type=ContentDraft.PostType.IMAGE,
        published_at__gte=start_utc,
        published_at__lt=end_utc,
    ).count()


def count_published_posts_today_ist(workspace: Workspace, *, now: datetime | None = None) -> int:
    start_utc, end_utc = _ist_day_bounds(now)
    return PublishedPost.objects.filter(
        workspace=workspace,
        published_at__gte=start_utc,
        published_at__lt=end_utc,
    ).count()

logger = logging.getLogger(__name__)

_SECRET_REDACT_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-\._~\+\/]+=*", re.IGNORECASE),
    re.compile(r"(access_token|client_secret|appsecret_proof|authorization)([\"']?\s*[:=]\s*[\"']?)([^\"'\s&,}]+)", re.IGNORECASE),
    re.compile(r"\bEAA[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bIG[A-Za-z0-9_\-\.]{16,}\b"),
)

_LOCK_STALE_MINUTES = 10
_BLOCKED_MEDIA_HOSTS = {"localhost", "metadata.google.internal", "169.254.169.254"}
_REQUIRES_REVIEW_VERIFICATIONS = {"unverified", "conflicting_reports", "needs_human_review"}
_UNRESOLVED_LICENSE_TOKENS = ("pending", "verify editorial rights", "unknown", "unverified")


def _to_utc_aware(dt: datetime) -> datetime:
    return dt.astimezone(dt_timezone.utc) if timezone.is_aware(dt) else timezone.make_aware(dt, dt_timezone.utc)


def _validate_media_and_image_rights(
    scheduled: ScheduledPost,
    draft: ContentDraft,
    assets: list,
    *,
    is_explicitly_approved: bool = False,
) -> tuple[list[str], bool]:
    """
    Validate media asset presence, type compatibility, HTTPS Cloudinary allowlist,
    linked VideoProject photo rendering diagnostics, and image rights status.
    Returns (issues, media_url_valid).
    """
    issues: list[str] = []
    media_ok = False
    if not assets:
        return ["Draft has no attached media assets."], False

    primary = assets[0]
    try:
        validate_public_cloudinary_url(primary.url)
        media_ok = True
    except InstagramAPIError as exc:
        issues.append(str(exc))

    # Ensure MediaAsset type matches Instagram post format
    if draft.post_type == ContentDraft.PostType.REEL and primary.asset_type != "video":
        issues.append(f"Reel publishing requires a 'video' media asset (got '{primary.asset_type}').")
        media_ok = False
    elif draft.post_type == ContentDraft.PostType.IMAGE and primary.asset_type != "image":
        issues.append(f"Image publishing requires an 'image' media asset (got '{primary.asset_type}').")
        media_ok = False
    elif draft.post_type == ContentDraft.PostType.CAROUSEL:
        for item in assets[:10]:
            if item.asset_type not in {"image", "carousel_slide", "video"}:
                issues.append(f"Carousel item '{item.title[:40]}' has unsupported asset_type '{item.asset_type}'.")
                media_ok = False
            try:
                validate_public_cloudinary_url(item.url)
            except InstagramAPIError as exc:
                issues.append(str(exc))
                media_ok = False

    # Flag MediaAssets explicitly marked with unresolved/pending licensing
    for item in assets:
        lic_low = str(getattr(item, "license_name", "") or "").strip().lower()
        if lic_low and any(tok in lic_low for tok in _UNRESOLVED_LICENSE_TOKENS):
            issues.append(f"Media asset '{item.title[:50]}' has unresolved licensing rights ('{item.license_name[:60]}').")

    # Inspect linked VideoProject image diagnostics, invalidated MP4s, and explicit text_only_approved state
    asset_ids = [a.id for a in assets]
    asset_id_strs = {str(aid) for aid in asset_ids}
    linked_vp = (
        VideoProject.objects.filter(workspace_id=scheduled.workspace_id, output_media_id__in=asset_ids)
        .order_by("-updated_at")
        .first()
    )
    articles = list(draft.articles.all())
    article_map = {str(a.id): a for a in articles}
    all_articles_text_only = bool(articles) and all(bool(getattr(a, "text_only_approved", False)) for a in articles)

    # Block outdated MP4s that were invalidated after an image change or text-only approval toggle
    candidate_vps = VideoProject.objects.filter(workspace_id=scheduled.workspace_id)
    if articles:
        candidate_vps = candidate_vps.filter(source_articles__in=articles).distinct()
    invalidated_hit = False
    for cvp in candidate_vps:
        cds = cvp.design_settings if isinstance(cvp.design_settings, dict) else {}
        inv_list = cds.get("invalidated_media_asset_ids") if isinstance(cds.get("invalidated_media_asset_ids"), list) else []
        if asset_id_strs.intersection(str(x).strip() for x in inv_list if x):
            invalidated_hit = True
            break
    if invalidated_hit:
        issues.append(
            "Outdated video blocked: this MP4 was invalidated after an image-rights change and may still contain "
            "an unauthorized photograph. Re-render and attach the fresh MP4 before publishing."
        )

    vp_ds = linked_vp.design_settings if (linked_vp and isinstance(linked_vp.design_settings, dict)) else {}
    text_only_approved = bool(vp_ds.get("text_only_approved", False)) or all_articles_text_only
    if linked_vp and bool(vp_ds.get("requires_rerender", False)):
        rerender_msg = str(vp_ds.get("rerender_reason") or "").strip()
        issues.append(
            rerender_msg
            or "Video source image changed since the last render. Re-render this video in Video Studio before publishing."
        )
    vp_rendered_photo = False
    if linked_vp:
        report = linked_vp.ffprobe_report if isinstance(linked_vp.ffprobe_report, dict) else {}
        diags = report.get("image_diagnostics") if isinstance(report.get("image_diagnostics"), list) else []
        if diags:
            # Always reject rendered MP4s that actually contain unauthorized/pending/rejected photos —
            # even if text_only_approved is now enabled on the article or project!
            rendered_unauthorized = [
                d
                for d in diags
                if isinstance(d, dict)
                and bool(d.get("rendered"))
                and str(d.get("rights_status") or "").strip().lower() in {"rights_pending", "rejected"}
            ]
            if rendered_unauthorized:
                issues.append(
                    "Unresolved image rights detected on rendered video scene(s); this MP4 still contains "
                    "an unauthorized photograph. Re-render in text-only mode or approve image rights before publishing."
                )

            # Reject MP4s that still contain a rendered article photo from before text-only approval
            stale_photo_for_text_only = [
                d
                for d in diags
                if isinstance(d, dict)
                and bool(d.get("rendered"))
                and (
                    (bool(vp_ds.get("text_only_approved", False)) and all_articles_text_only)
                    or (
                        str(d.get("source_article_id") or "").strip() in article_map
                        and bool(getattr(article_map[str(d.get("source_article_id") or "").strip()], "text_only_approved", False))
                    )
                )
            ]
            if stale_photo_for_text_only:
                issues.append(
                    "This rendered MP4 still contains an article photograph from before text-only approval. "
                    "Re-render the video in text-only mode before publishing."
                )

            authorized_rendered_article_ids = {
                str(d.get("source_article_id") or "").strip()
                for d in diags
                if isinstance(d, dict)
                and bool(d.get("rendered"))
                and str(d.get("rights_status") or "").strip().lower() == "authorized"
                and str(d.get("source_article_id") or "").strip()
            }

            def _diag_is_same_article_duplicate_skip(d: dict) -> bool:
                if d.get("rendered"):
                    return False
                if str(d.get("rights_status") or "").strip().lower() in {"rights_pending", "rejected"}:
                    return False
                d_status = str(d.get("status") or "").strip().lower()
                d_reason = str(d.get("reason") or "").strip().lower()
                is_dup_skip = (
                    d_status == "duplicate_photo_skipped"
                    or "duplicate photo url skipped" in d_reason
                )
                if not is_dup_skip:
                    return False
                d_aid = str(d.get("source_article_id") or "").strip()
                return bool(d_aid and d_aid in authorized_rendered_article_ids)

            def _diag_is_text_only_ok(d: dict) -> bool:
                if d.get("rendered"):
                    return False
                is_to = bool(
                    d.get("text_only_approved")
                    or d.get("status") == "text_only_approved"
                    or d.get("origin") == "text_only_graphic"
                )
                if not is_to:
                    return False
                d_aid = str(d.get("source_article_id") or "").strip()
                if d_aid and d_aid in article_map:
                    return bool(getattr(article_map[d_aid], "text_only_approved", False)) or text_only_approved
                return text_only_approved

            rendered_count = sum(
                1 for d in diags if isinstance(d, dict) and (d.get("rendered") or d.get("status") in {"rendered", "downloaded"})
            )
            satisfied_count = sum(
                1
                for d in diags
                if isinstance(d, dict)
                and (
                    d.get("rendered")
                    or d.get("status") in {"rendered", "downloaded"}
                    or _diag_is_text_only_ok(d)
                    or _diag_is_same_article_duplicate_skip(d)
                )
            )
            missing_scene_count = sum(
                1
                for d in diags
                if isinstance(d, dict)
                and not (
                    d.get("rendered")
                    or d.get("status") in {"rendered", "downloaded"}
                    or _diag_is_text_only_ok(d)
                    or _diag_is_same_article_duplicate_skip(d)
                )
            )
            vp_rendered_photo = rendered_count > 0
            if not text_only_approved:
                if satisfied_count == 0:
                    issues.append(
                        "Required news image is missing: rendered video contains no verified news photograph "
                        "(upload a licensed photo or enable text-only approval in Video Studio)."
                    )
                elif missing_scene_count > 0:
                    issues.append(
                        f"Required news image is missing on {missing_scene_count} rendered scene(s) "
                        "(upload exact article photo or enable text-only approval in Video Studio)."
                    )
            if any(
                isinstance(d, dict)
                and d.get("rights_status") == "rights_pending"
                and not _diag_is_text_only_ok(d)
                for d in diags
            ) and not rendered_unauthorized:
                issues.append("Unresolved image rights detected on rendered video scene(s); verify licensing before publishing.")

    if articles and not text_only_approved:
        for art in articles:
            rights_ok, rights_err = check_article_rights_for_publishing(art)
            if not rights_ok:
                art_eff = get_article_effective_rights_status(art)
                # Legacy fallback only for missing URL when the rendered video contains verified photo frames
                if art_eff != "missing" or not vp_rendered_photo:
                    issues.append(rights_err)
            elif not str(art.image_url or "").strip() and not bool(getattr(art, "text_only_approved", False)) and not vp_rendered_photo:
                issues.append(
                    f"Required news image is missing for article '{art.title[:60]}'; upload a licensed photo or enable text-only approval."
                )

    # Sensitive/unverified articles remain blocked unless explicitly approved by an editor
    for article in articles:
        if article.is_sensitive or article.verification_status in _REQUIRES_REVIEW_VERIFICATIONS:
            if not is_explicitly_approved:
                issues.append(f"Article '{article.title[:60]}' requires human review approval.")

    return issues, media_ok


def sanitize_meta_error(message: Any, token: str = "", max_length: int = 900) -> str:
    """Redact Meta access tokens, Bearer headers, and secret query values from errors/logs."""
    text = str(message or "")
    if token and len(token) >= 6:
        text = text.replace(token, "[REDACTED]")
    for pattern in _SECRET_REDACT_PATTERNS:
        if pattern.groups >= 3:
            text = pattern.sub(r"\1\2[REDACTED]", text)
        elif pattern.groups == 1:
            text = pattern.sub(r"\1[REDACTED]", text)
        else:
            text = pattern.sub("[REDACTED]", text)
    return text.strip()[:max_length]


def is_dry_run_enforced(payload_dry_run: bool | None = None) -> bool:
    """
    Environment-level settings.DRY_RUN defaults to True and can NEVER be overridden
    by a job payload or API request body.
    """
    if bool(getattr(settings, "DRY_RUN", True)):
        return True
    if payload_dry_run is False:
        return False
    return True


def is_live_publish_env_allowed() -> bool:
    """Live Meta publishing requires BOTH DRY_RUN=False AND ALLOW_LIVE_PUBLISHING=True."""
    return (not bool(getattr(settings, "DRY_RUN", True))) and bool(getattr(settings, "ALLOW_LIVE_PUBLISHING", False))


class InstagramAPIError(Exception):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        recoverable: bool = False,
        error_code: int | None = None,
        error_subcode: int | None = None,
        error_class: str = "",
    ):
        super().__init__(sanitize_meta_error(message))
        self.status_code = status_code
        self.recoverable = recoverable
        self.error_code = error_code
        self.error_subcode = error_subcode
        self.error_class = error_class


def _get_allowed_media_hosts() -> list[str]:
    hosts = getattr(settings, "ALLOWED_PUBLISH_MEDIA_HOSTS", None) or ["res.cloudinary.com"]
    return [str(h).strip().lower() for h in hosts if str(h).strip()]


def _is_host_allowlisted(hostname: str, allowed_hosts: list[str]) -> bool:
    host = (hostname or "").lower().rstrip(".")
    if not host or host in _BLOCKED_MEDIA_HOSTS:
        return False
    for allowed in allowed_hosts:
        if allowed.startswith("*."):
            suffix = allowed[1:]
            if host.endswith(suffix) and len(host) > len(suffix):
                return True
        elif host == allowed:
            return True
    return False


def validate_public_cloudinary_url(url: str) -> str:
    """
    Validate that a publishing media URL uses HTTPS, has no embedded credentials,
    points to an allowlisted Cloudinary host, and resolves only to public IP addresses.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise InstagramAPIError("Media URL is empty.", recoverable=False, error_class="media_validation")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise InstagramAPIError(
            "Media URL must use HTTPS for Instagram Graph API ingestion.",
            recoverable=False,
            error_class="media_validation",
        )
    if parsed.username or parsed.password:
        raise InstagramAPIError(
            "Media URL must not contain embedded credentials.",
            recoverable=False,
            error_class="media_validation",
        )
    hostname = (parsed.hostname or "").lower()
    allowed_hosts = _get_allowed_media_hosts()
    if not _is_host_allowlisted(hostname, allowed_hosts):
        raise InstagramAPIError(
            f"Media host '{hostname}' is not in the allowed Cloudinary media hosts ({', '.join(allowed_hosts)}).",
            recoverable=False,
            error_class="media_validation",
        )
    try:
        return validate_external_url(cleaned, allow_http=False)
    except ValidationError as exc:
        raise InstagramAPIError(
            f"Media URL failed safety validation: {'; '.join(exc.messages)}",
            recoverable=False,
            error_class="media_validation",
        ) from exc


def validate_publish_account(
    account: InstagramAccount,
    workspace: Workspace,
    *,
    now: datetime | None = None,
) -> list[str]:
    """
    Verify workspace ownership, account status, can_publish, publish permission scope,
    encrypted token presence, and token expiration without exposing the token value.
    """
    check_time = now or timezone.now()
    issues: list[str] = []

    if account.workspace_id != workspace.id:
        issues.append("Instagram account does not belong to the active workspace.")
    if not (account.ig_user_id or "").strip():
        issues.append("Instagram account is missing ig_user_id.")
    if account.status not in {InstagramAccount.Status.CONNECTED, InstagramAccount.Status.EXPIRING}:
        issues.append(f"Instagram account status is '{account.status}' (must be 'connected').")
    if not account.can_publish:
        issues.append("Instagram account publishing capability (can_publish) is disabled.")
    if not (account.encrypted_access_token or "").strip():
        issues.append("Instagram account has no stored encrypted access token.")
    else:
        try:
            decrypted = account.get_access_token()
            if not (decrypted or "").strip():
                issues.append("Decrypted Instagram access token is empty.")
        except Exception:
            issues.append("Unable to decrypt stored Instagram access token. Verify FIELD_ENCRYPTION_KEY.")

    if account.token_expires_at and account.token_expires_at <= check_time:
        issues.append("Instagram access token has expired. Reconnect or refresh token.")

    scopes = {str(s).strip().lower() for s in (account.granted_scopes or []) if str(s).strip()}
    required_by_mode = (
        {"instagram_business_content_publish", "instagram_content_publish"}
        if account.login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
        else {"instagram_content_publish", "instagram_business_content_publish"}
    )
    if not (scopes & required_by_mode):
        expected = (
            "instagram_business_content_publish"
            if account.login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
            else "instagram_content_publish"
        )
        issues.append(f"Instagram account is missing required publish permission '{expected}'.")

    return issues


def _normalize_caption_snippet(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())[:60]


def _parse_meta_timestamp(raw_ts: Any) -> datetime | None:
    if not raw_ts:
        return None
    val = str(raw_ts).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(val, fmt)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=dt_timezone.utc)
    except ValueError:
        return None


class InstagramGraphClient:
    def __init__(self, account: InstagramAccount):
        self.account = account
        import re
        self.api_version = str(settings.INSTAGRAM_GRAPH_API_VERSION or "").strip().strip("/")
        if not re.fullmatch(r"v[0-9]+\.[0-9]+", self.api_version):
            raise InstagramAPIError(
                "Invalid Graph API version. Expected v22.0",
                recoverable=False,
                error_class="auth_gate",
            )
        host = (
            "https://graph.instagram.com"
            if account.login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
            else "https://graph.facebook.com"
        )
        self.base_url = f"{host}/{self.api_version}"
        self.access_token = account.get_access_token()

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}

    def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        *,
        is_publish_call: bool = False,
        timeout: int = 30,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        try:
            resp = requests.request(
                method,
                url,
                params=params,
                data=data,
                headers=self._auth_headers(),
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise InstagramAPIError(
                "Meta API request timed out — reconcile status before retry.",
                recoverable=True,
                error_class="uncertain_timeout" if is_publish_call else "timeout",
            ) from exc
        except requests.RequestException as exc:
            raise InstagramAPIError(
                sanitize_meta_error(f"Network error contacting Meta Graph API: {exc}", self.access_token),
                recoverable=True,
                error_class="uncertain_timeout" if is_publish_call else "network",
            ) from exc

        try:
            payload = resp.json() if resp.content else {}
        except ValueError:
            payload = {}

        if resp.status_code >= 400 or "error" in payload:
            err = payload.get("error", {}) if isinstance(payload.get("error"), dict) else {}
            raw_msg = err.get("error_user_msg") or err.get("message") or (resp.text[:300] if resp.text else f"HTTP {resp.status_code}")
            code = err.get("code")
            subcode = err.get("error_subcode")
            from urllib.parse import urlsplit
            parsed = urlsplit(url)
            diagnostic = f"{method} {parsed.hostname}{parsed.path} HTTP={resp.status_code} code={code} subcode={subcode}"
            diagnostic = sanitize_meta_error(diagnostic, self.access_token)
            print(f"Meta Graph failure: {diagnostic}", flush=True)
            msg = sanitize_meta_error(raw_msg, self.access_token) + f" [{diagnostic}]"
            is_server_or_rate = resp.status_code in {429, 500, 502, 503, 504} or code in {1, 2, 4, 17, 32, 613}
            err_cls = "rate_limit" if resp.status_code == 429 or code in {4, 17, 32, 613} else ""
            if is_publish_call and resp.status_code in {500, 502, 503, 504}:
                err_cls = "uncertain_timeout"
            raise InstagramAPIError(
                msg,
                status_code=resp.status_code,
                recoverable=is_server_or_rate,
                error_code=code,
                error_subcode=subcode,
                error_class=err_cls,
            )
        return payload

    def get_content_publishing_limit(self) -> dict[str, Any]:
        """
        Query the official Instagram Graph API `content_publishing_limit` edge
        (read-only) to inspect the account's actual rolling 24-hour publishing quota.
        """
        payload = self._request(
            "GET",
            f"{self.account.ig_user_id}/content_publishing_limit",
            params={"fields": "quota_usage,config"},
            timeout=15,
        )
        rows = payload.get("data") if isinstance(payload, dict) else None
        first = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else (payload if isinstance(payload, dict) else {})
        usage = int(first.get("quota_usage") or 0)
        cfg = first.get("config") if isinstance(first.get("config"), dict) else {}
        quota_total = int(cfg.get("quota_total") or 50)
        quota_duration = int(cfg.get("quota_duration") or 86400)
        return {
            "quota_usage": max(0, usage),
            "quota_total": max(1, quota_total),
            "quota_remaining": max(0, quota_total - usage),
            "quota_duration_seconds": quota_duration,
            "source": "instagram_graph_api",
        }

    def refresh_long_lived_token(self) -> str:
        """Refresh Instagram Login long-lived token (60 days validity)."""
        if self.account.login_mode != InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
            raise InstagramAPIError(
                "Token refresh endpoint applies only to Instagram Login tokens. "
                "Facebook Login and Unified Login System User tokens do not use legacy "
                "ig_refresh_token or fb_exchange_token refresh endpoints.",
                recoverable=False,
            )
        try:
            res = requests.get(
                "https://graph.instagram.com/refresh_access_token",
                params={"grant_type": "ig_refresh_token"},
                headers=self._auth_headers(),
                timeout=20,
            )
        except requests.RequestException as exc:
            raise InstagramAPIError(
                sanitize_meta_error(f"Token refresh network error: {exc}", self.access_token),
                recoverable=True,
            ) from exc
        data = res.json() if res.content else {}
        if res.status_code >= 400 or "access_token" not in data:
            raw_err = data.get("error", {}).get("message", "Token refresh failed.") if isinstance(data.get("error"), dict) else "Token refresh failed."
            raise InstagramAPIError(sanitize_meta_error(raw_err, self.access_token), status_code=res.status_code)
        new_token = data["access_token"]
        expires_in = int(data.get("expires_in", 60 * 86400))
        self.account.set_access_token(new_token)
        self.account.token_expires_at = timezone.now() + timedelta(seconds=expires_in)
        self.account.status = InstagramAccount.Status.CONNECTED
        self.account.last_verified_at = timezone.now()
        self.account.save(update_fields=["encrypted_access_token", "token_expires_at", "status", "last_verified_at", "updated_at"])
        self.access_token = new_token
        return new_token

    def verify_media_url_accessible(self, url: str, expected_prefix: str, max_redirects: int = 3) -> None:
        """
        Confirm public Cloudinary HTTPS media URL is reachable with SSRF validation on every hop
        and matches expected Content-Type before submitting it to Meta Graph API.
        """
        import ipaddress

        current_url = validate_public_cloudinary_url(url)
        for _ in range(max_redirects + 1):
            try:
                resp = requests.head(current_url, timeout=15, allow_redirects=False)
                if resp.status_code == 405:
                    resp.close()
                    resp = requests.get(
                        current_url,
                        stream=True,
                        timeout=15,
                        allow_redirects=False,
                        headers={"Range": "bytes=0-15"},
                    )
            except requests.RequestException as exc:
                raise InstagramAPIError(
                    sanitize_meta_error(f"Unable to verify media URL reachability: {exc}", self.access_token),
                    recoverable=True,
                    error_class="media_validation",
                ) from exc

            try:
                if resp.is_redirect or resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("Location")
                    if not location:
                        raise InstagramAPIError("Media URL redirect missing Location header.", recoverable=False, error_class="media_validation")
                    current_url = validate_public_cloudinary_url(urljoin(current_url, location))
                    continue

                # Secondary anti-DNS-rebinding check on actual connected peer socket IP if exposed
                raw_sock = getattr(getattr(getattr(resp, "raw", None), "_connection", None), "sock", None)
                if raw_sock is not None:
                    try:
                        peer_ip = ipaddress.ip_address(raw_sock.getpeername()[0])
                        if peer_ip.is_private or peer_ip.is_loopback or peer_ip.is_link_local or peer_ip.is_reserved or peer_ip.is_multicast:
                            raise InstagramAPIError("Media URL connected to a restricted IP address.", recoverable=False, error_class="media_validation")
                    except InstagramAPIError:
                        raise
                    except Exception:
                        pass

                if resp.status_code >= 400:
                    raise InstagramAPIError(
                        f"Media URL returned HTTP {resp.status_code} prior to Meta ingestion.",
                        recoverable=resp.status_code in {429, 500, 502, 503, 504},
                        error_class="media_validation",
                    )
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype and not ctype.startswith(expected_prefix):
                    raise InstagramAPIError(
                        f"Media URL Content-Type '{ctype}' does not match '{expected_prefix}*'.",
                        recoverable=False,
                        error_class="media_validation",
                    )
                content_len = resp.headers.get("Content-Length")
                if content_len is not None:
                    try:
                        if int(content_len) <= 0:
                            raise InstagramAPIError("Media URL returned empty Content-Length (0 bytes).", recoverable=False, error_class="media_validation")
                    except ValueError:
                        pass
                return
            finally:
                resp.close()

        raise InstagramAPIError("Media URL exceeded maximum allowed redirects.", recoverable=False, error_class="media_validation")

    def create_image_container(self, image_url: str, caption: str, is_carousel_item: bool = False) -> str:
        self.verify_media_url_accessible(image_url, "image/")
        data: dict[str, Any] = {"image_url": image_url}
        if is_carousel_item:
            data["is_carousel_item"] = "true"
        else:
            data["caption"] = caption
        res = self._request("POST", f"{self.account.ig_user_id}/media", data=data)
        cid = str(res.get("id") or "").strip()
        if not cid:
            raise InstagramAPIError("Meta API did not return a container ID for image media.", recoverable=True, error_class="container_error")
        return cid

    def create_reel_container(self, video_url: str, caption: str, share_to_feed: bool = True) -> str:
        self.verify_media_url_accessible(video_url, "video/")
        payload: dict[str, Any] = {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
        }
        res = self._request("POST", f"{self.account.ig_user_id}/media", data=payload)
        cid = str(res.get("id") or "").strip()
        if not cid:
            raise InstagramAPIError("Meta API did not return a container ID for Reel media.", recoverable=True, error_class="container_error")
        return cid

    def create_carousel_container(self, child_ids: list[str], caption: str) -> str:
        res = self._request(
            "POST",
            f"{self.account.ig_user_id}/media",
            data={"media_type": "CAROUSEL", "children": ",".join(child_ids), "caption": caption},
        )
        cid = str(res.get("id") or "").strip()
        if not cid:
            raise InstagramAPIError("Meta API did not return a container ID for carousel.", recoverable=True, error_class="container_error")
        return cid

    def get_container_status(self, container_id: str) -> tuple[str, str]:
        res = self._request("GET", container_id, params={"fields": "status_code,status"})
        code = str(res.get("status_code") or "").strip().upper()
        detail = sanitize_meta_error(res.get("status") or "", self.access_token, max_length=300)
        return code, detail

    def wait_for_container_ready(
        self,
        container_id: str,
        max_polls: int | None = None,
        delay_seconds: float | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> str:
        """
        Poll Meta container status until ready.
        Explicitly handles FINISHED, PUBLISHED, IN_PROGRESS, ERROR, and EXPIRED.
        Returns the terminal ready status ('FINISHED' or 'PUBLISHED').
        """
        polls = max(1, int(max_polls if max_polls is not None else getattr(settings, "INSTAGRAM_CONTAINER_MAX_POLLS", 18)))
        base_delay = max(0.0, float(delay_seconds if delay_seconds is not None else getattr(settings, "INSTAGRAM_CONTAINER_POLL_SECONDS", 5)))
        last_status = ""

        for attempt in range(polls):
            status_code, detail = self.get_container_status(container_id)
            last_status = status_code or "UNKNOWN"
            if on_status:
                on_status(last_status)

            if status_code == "FINISHED":
                return "FINISHED"
            if status_code == "PUBLISHED":
                return "PUBLISHED"
            if status_code == "ERROR":
                raise InstagramAPIError(
                    f"Container processing failed: {detail or 'Meta returned ERROR status.'}",
                    recoverable=False,
                    error_class="container_error",
                )
            if status_code == "EXPIRED":
                raise InstagramAPIError(
                    "Container expired on Meta before publishing.",
                    recoverable=False,
                    error_class="container_expired",
                )
            if attempt < polls - 1 and base_delay > 0:
                sleep_for = min(base_delay * (1 + (attempt // 4) * 0.5), 15.0)
                time.sleep(sleep_for)

        raise InstagramAPIError(
            f"Container did not finish processing in time (last status: {last_status}).",
            recoverable=True,
            error_class="container_timeout",
        )

    def publish_container(self, container_id: str) -> str:
        res = self._request(
            "POST",
            f"{self.account.ig_user_id}/media_publish",
            data={"creation_id": container_id},
            is_publish_call=True,
            timeout=45,
        )
        mid = str(res.get("id") or "").strip()
        if not mid:
            raise InstagramAPIError(
                "Meta media_publish returned no media ID — reconcile status before retry.",
                recoverable=True,
                error_class="uncertain_timeout",
            )
        return mid

    def get_permalink(self, media_id: str) -> str:
        res = self._request("GET", media_id, params={"fields": "permalink"})
        return str(res.get("permalink") or "")

    def reconcile_recent_media(self, caption_prefix: str, since_dt: datetime | None = None) -> dict[str, Any] | None:
        """Check recent media items to avoid duplicate submission after a publish timeout."""
        res = self._request(
            "GET",
            f"{self.account.ig_user_id}/media",
            params={"fields": "id,caption,permalink,timestamp,media_type", "limit": 15},
        )
        snippet = _normalize_caption_snippet(caption_prefix)
        if not snippet:
            return None
        floor_dt = (since_dt - timedelta(minutes=5)) if since_dt else None
        for item in res.get("data", []) or []:
            item_caption = _normalize_caption_snippet(item.get("caption") or "")
            if not item_caption or not item_caption.startswith(snippet):
                continue
            if floor_dt is not None:
                item_ts = _parse_meta_timestamp(item.get("timestamp"))
                if item_ts is not None and item_ts < floor_dt:
                    continue
            return item
        return None

    @staticmethod
    def _parse_insights_payload(payload: dict[str, Any]) -> dict[str, int | None]:
        """
        Parse Meta Graph API insights response preserving real 0 values while
        leaving absent or non-numeric metrics as None (never fabricating 0).
        Supports both legacy `values[0].value` and v22.0 `total_value.value`.
        """
        out: dict[str, int | None] = {}
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return out
        for item in rows:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            raw_val: Any = None
            has_val = False
            values = item.get("values")
            if isinstance(values, list) and values and isinstance(values[0], dict) and "value" in values[0]:
                raw_val = values[0].get("value")
                has_val = True
            elif isinstance(item.get("total_value"), dict) and "value" in item["total_value"]:
                raw_val = item["total_value"].get("value")
                has_val = True
            if not has_val or raw_val is None or isinstance(raw_val, bool):
                out[name] = None
                continue
            try:
                out[name] = max(0, int(round(float(raw_val))))
            except (TypeError, ValueError):
                out[name] = None
        return out

    def get_media_insights(self, media_id: str, metrics: list[str]) -> dict[str, int | None]:
        res = self._request("GET", f"{media_id}/insights", params={"metric": ",".join(metrics)}, timeout=20)
        return self._parse_insights_payload(res)

    def get_account_insights(
        self,
        metrics: list[str],
        *,
        period: str = "day",
        since: int | None = None,
        until: int | None = None,
        metric_type: str | None = None,
    ) -> dict[str, int | None]:
        params: dict[str, Any] = {
            "metric": ",".join(metrics),
            "period": period,
        }
        if metric_type:
            params["metric_type"] = metric_type
        if since is not None:
            params["since"] = int(since)
        if until is not None:
            params["until"] = int(until)
        res = self._request("GET", f"{self.account.ig_user_id}/insights", params=params, timeout=20)
        return self._parse_insights_payload(res)

    def get_account_profile_metrics(self) -> dict[str, Any]:
        res = self._request(
            "GET",
            f"{self.account.ig_user_id}",
            params={"fields": "id,username,followers_count,media_count"},
            timeout=15,
        )
        raw_followers = res.get("followers_count")
        followers_count: int | None = None
        if raw_followers is not None and not isinstance(raw_followers, bool):
            try:
                followers_count = max(0, int(raw_followers))
            except (TypeError, ValueError):
                followers_count = None
        raw_media = res.get("media_count")
        media_count: int | None = None
        if raw_media is not None and not isinstance(raw_media, bool):
            try:
                media_count = max(0, int(raw_media))
            except (TypeError, ValueError):
                media_count = None
        return {
            "id": str(res.get("id") or self.account.ig_user_id),
            "username": str(res.get("username") or self.account.username),
            "followers_count": followers_count,
            "media_count": media_count,
        }


def _build_draft_caption(draft: ContentDraft) -> str:
    return f"{draft.caption}\n\n{' '.join(draft.hashtags[:15])}".strip()


def _record_published_post(
    *,
    scheduled: ScheduledPost,
    draft: ContentDraft,
    account: InstagramAccount,
    ig_media_id: str,
    container_id: str,
    permalink: str,
    attempt_num: int,
    reconciled: bool = False,
) -> PublishedPost:
    """Persist PublishedPost idempotently and mark scheduled post + draft published."""
    now = timezone.now()
    with transaction.atomic():
        existing = (
            PublishedPost.objects.filter(draft=draft).first()
            or PublishedPost.objects.filter(ig_media_id=ig_media_id).first()
            or (
                PublishedPost.objects.filter(instagram_account=account, ig_container_id=container_id).first()
                if container_id
                else None
            )
        )
        if not existing:
            try:
                existing = PublishedPost.objects.create(
                    workspace=scheduled.workspace,
                    draft=draft,
                    instagram_account=account,
                    post_type=draft.post_type,
                    ig_media_id=ig_media_id,
                    ig_container_id=container_id,
                    permalink=permalink,
                    published_at=now,
                    reconciled_at=now if reconciled else None,
                )
            except IntegrityError:
                existing = (
                    PublishedPost.objects.filter(draft=draft).first()
                    or PublishedPost.objects.filter(ig_media_id=ig_media_id).first()
                    or PublishedPost.objects.filter(instagram_account=account, ig_container_id=container_id).first()
                )
                if not existing:
                    raise
        elif reconciled and not existing.reconciled_at:
            existing.reconciled_at = now
            existing.save(update_fields=["reconciled_at", "updated_at"])

        PublishingAttempt.objects.create(
            scheduled_post=scheduled,
            attempt_number=attempt_num,
            container_id=container_id,
            error_class="reconciled" if reconciled else "",
            succeeded=True,
        )
        scheduled.status = ContentDraft.Status.PUBLISHED
        scheduled.container_status = "PUBLISHED"
        scheduled.ig_container_id = container_id or scheduled.ig_container_id
        scheduled.reconciliation_required = False
        scheduled.locked_at = None
        scheduled.locked_by = ""
        scheduled.last_error = ""
        actual_pub_dt = existing.published_at or now
        delay_seconds: int | None = None
        if scheduled.scheduled_for:
            delay_seconds = int(
                round((_to_utc_aware(actual_pub_dt) - _to_utc_aware(scheduled.scheduled_for)).total_seconds())
            )
        scheduled.actual_published_at = actual_pub_dt
        scheduled.publish_delay_seconds = delay_seconds
        scheduled.save(
            update_fields=[
                "status",
                "container_status",
                "ig_container_id",
                "reconciliation_required",
                "locked_at",
                "locked_by",
                "last_error",
                "actual_published_at",
                "publish_delay_seconds",
                "updated_at",
            ]
        )
        draft.status = ContentDraft.Status.PUBLISHED
        draft.save(update_fields=["status", "updated_at"])
        DailyReelSlot.objects.filter(scheduled_post=scheduled).update(
            status=DailyReelSlot.Status.PUBLISHED,
            actual_published_at=actual_pub_dt,
            publish_delay_seconds=delay_seconds,
            skip_or_error_reason="",
            updated_at=now,
        )
        return existing


def _try_reconcile_post(
    *,
    client: InstagramGraphClient,
    scheduled: ScheduledPost,
    draft: ContentDraft,
    account: InstagramAccount,
    caption: str,
    attempt_num: int,
    container_id: str,
) -> PublishedPost | None:
    """Attempt to locate a recently published post on Meta matching caption + publish timestamp."""
    try:
        matched = client.reconcile_recent_media(caption, since_dt=scheduled.publish_started_at or scheduled.created_at)
    except InstagramAPIError as exc:
        logger.warning("Reconciliation lookup failed for scheduled post %s: %s", scheduled.id, sanitize_meta_error(exc))
        return None
    if not matched or not matched.get("id"):
        return None
    ig_media_id = str(matched["id"])
    permalink = str(matched.get("permalink") or "")
    if not permalink:
        try:
            permalink = client.get_permalink(ig_media_id)
        except InstagramAPIError:
            pass
    return _record_published_post(
        scheduled=scheduled,
        draft=draft,
        account=account,
        ig_media_id=ig_media_id,
        container_id=container_id,
        permalink=permalink,
        attempt_num=attempt_num,
        reconciled=True,
    )


def _has_duplicate_story_in_other_post(scheduled: ScheduledPost) -> tuple[bool, str]:
    """Check whether any article linked to scheduled.draft is already published or scheduled under another draft."""
    draft = scheduled.draft
    articles = list(draft.articles.all())
    if not articles:
        return False, ""
    article_ids = [a.id for a in articles]
    hashes = [a.content_hash for a in articles if a.content_hash]

    dup_filter = Q(draft__articles__id__in=article_ids)
    if hashes:
        dup_filter |= Q(draft__articles__content_hash__in=hashes)

    pub_dup = (
        PublishedPost.objects.filter(workspace_id=scheduled.workspace_id, draft__isnull=False)
        .exclude(draft_id=draft.id)
        .filter(dup_filter)
        .exists()
    )
    if pub_dup:
        return True, "Duplicate story blocked: this article has already been published in another post."

    sched_dup = (
        ScheduledPost.objects.filter(
            workspace_id=scheduled.workspace_id,
            status__in=[ContentDraft.Status.SCHEDULED, ContentDraft.Status.PROCESSING],
        )
        .exclude(id=scheduled.id)
        .exclude(draft_id=draft.id)
        .filter(dup_filter)
        .exists()
    )
    if sched_dup:
        return True, "Duplicate story blocked: this article is already scheduled in another post."
    return False, ""


def check_rolling_24_7_publish_safeguard(scheduled: ScheduledPost) -> tuple[bool, str]:
    """
    Preflight safeguard for rolling 24/7 workspaces (auto_24_7_enabled=True and schedule_mode != fixed_batches):
    - Designated DailyReelSlot posts: must be Tamil ('ta'), REEL or IMAGE matching slot.post_type,
      and must not duplicate a story already scheduled/published in another draft.
    - Non-slot posts: preserved when explicitly created/approved by a human editor; blocked when
      originating automatically from the legacy pipeline (no slot link and no human approval).
    """
    workspace = scheduled.workspace
    if not bool(getattr(workspace, "auto_24_7_enabled", False)):
        return True, ""
    if getattr(workspace, "schedule_mode", Workspace.ScheduleMode.ROLLING_24_7) == Workspace.ScheduleMode.FIXED_BATCHES:
        return True, ""

    draft = scheduled.draft
    slot = DailyReelSlot.objects.filter(scheduled_post=scheduled).first()
    if slot is not None:
        if draft.post_type not in {ContentDraft.PostType.REEL, ContentDraft.PostType.IMAGE}:
            return False, (
                f"Rolling 24/7 slot publishing only permits REEL or IMAGE posts (got '{draft.post_type}')."
            )
        if draft.post_type != slot.post_type:
            return False, (
                f"Draft post_type '{draft.post_type}' does not match cycle slot post_type '{slot.post_type}'."
            )
        draft_lang = str(getattr(draft, "language", "") or "").strip().lower()
        if draft_lang != "ta":
            return False, (
                f"Rolling 24/7 automatic cycle publishing is Tamil-only (got language='{draft_lang or 'unknown'}')."
            )
        has_dup, dup_reason = _has_duplicate_story_in_other_post(scheduled)
        if has_dup:
            return False, dup_reason
        return True, ""

    # Non-slot post: preserve manually created and intentionally approved/scheduled posts.
    is_human_approved = draft.approved_by_id is not None and draft.approved_at is not None
    if is_human_approved:
        return True, ""

    return False, (
        "Automatic non-slot publishing from the legacy pipeline is blocked while rolling 24/7 mode "
        "(auto_24_7_enabled=True) is active. Only the 3 designated Tamil cycle slots (1 Reel + 2 Images) "
        "or explicitly approved manual posts may be published."
    )


def preflight_scheduled_publish(
    scheduled: ScheduledPost,
    *,
    payload_dry_run: bool | None = None,
    live_publish_authorized: bool = False,
    require_explicit_approval: bool = False,
    check_schedule_time: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Read-only safety & readiness check for one ScheduledPost before publishing.
    Never calls Meta API mutations, never writes DB state, never returns access tokens.
    """
    check_now = _to_utc_aware(now or timezone.now())
    workspace = scheduled.workspace
    draft = scheduled.draft
    account = scheduled.instagram_account
    env_dry_run = bool(getattr(settings, "DRY_RUN", True))
    allow_live_env = bool(getattr(settings, "ALLOW_LIVE_PUBLISHING", False))
    blockers: list[str] = []

    if env_dry_run:
        blockers.append("Environment DRY_RUN is enabled (cannot be overridden by payloads).")
    elif payload_dry_run is not False:
        blockers.append("Request/job dry_run is not explicitly set to false.")
    if not allow_live_env:
        blockers.append("Environment ALLOW_LIVE_PUBLISHING is not enabled.")
    if not live_publish_authorized:
        blockers.append("Explicit live_publish_authorized=true authorization is missing.")
    if check_schedule_time and scheduled.scheduled_for and _to_utc_aware(scheduled.scheduled_for) > check_now:
        blockers.append(
            f"Scheduled publish time ({_to_utc_aware(scheduled.scheduled_for).isoformat()}) has not arrived yet."
        )
    if workspace.automation_paused:
        blockers.append("Workspace automation is paused.")
    if draft.workspace_id != workspace.id:
        blockers.append("Draft does not belong to the scheduled workspace.")
    if scheduled.reconciliation_required:
        blockers.append("Previous publish attempt has uncertain status; reconciliation is required before retrying.")
    if draft.status in {ContentDraft.Status.CANCELLED, ContentDraft.Status.DRAFT}:
        blockers.append(f"Draft status is '{draft.status}' (must be approved or scheduled).")
    if PublishedPost.objects.filter(draft=draft).exists():
        blockers.append("Draft has already been published.")

    is_explicitly_approved = draft.approved_by_id is not None and draft.approved_at is not None
    is_auto_allowed = workspace.automation_mode == Workspace.AutomationMode.AUTOMATIC
    if require_explicit_approval and not is_explicitly_approved:
        blockers.append("Manual live publish requires explicit editorial approval.")
    elif not is_explicitly_approved and not is_auto_allowed:
        blockers.append("Draft requires explicit editorial approval or confirmed Automatic mode.")

    account_issues = validate_publish_account(account, workspace, now=check_now)
    blockers.extend(account_issues)

    assets = list(draft.media_assets.all())
    media_issues, media_ok = _validate_media_and_image_rights(
        scheduled,
        draft,
        assets,
        is_explicitly_approved=is_explicitly_approved,
    )
    blockers.extend(media_issues)

    rolling_ok, rolling_reason = check_rolling_24_7_publish_safeguard(scheduled)
    if not rolling_ok:
        blockers.append(rolling_reason)

    return {
        "scheduled_post_id": str(scheduled.id),
        "ready_for_live_publish": len(blockers) == 0,
        "env_dry_run": env_dry_run,
        "allow_live_publishing_env": allow_live_env,
        "live_publish_authorized": bool(live_publish_authorized),
        "workspace_paused": bool(workspace.automation_paused),
        "automation_mode": workspace.automation_mode,
        "explicitly_approved": is_explicitly_approved,
        "account_username": account.username,
        "account_login_mode": account.login_mode,
        "account_status": account.status,
        "can_publish": bool(account.can_publish),
        "granted_scopes": list(account.granted_scopes or []),
        "token_expires_at": account.token_expires_at.isoformat() if account.token_expires_at else None,
        "post_type": draft.post_type,
        "media_url_valid": media_ok,
        "ig_container_id": scheduled.ig_container_id,
        "container_status": scheduled.container_status,
        "reconciliation_required": bool(scheduled.reconciliation_required),
        "scheduled_for": _to_utc_aware(scheduled.scheduled_for).isoformat() if scheduled.scheduled_for else None,
        "blockers": blockers,
    }


def reconcile_scheduled_post(scheduled: ScheduledPost) -> dict[str, Any]:
    """
    Safely reconcile an uncertain or in-flight ScheduledPost against Meta Graph API
    without ever calling media_publish.
    """
    workspace = scheduled.workspace
    draft = scheduled.draft
    account = scheduled.instagram_account
    existing = PublishedPost.objects.filter(draft=draft).first()
    if existing:
        return {"reconciled": True, "published": True, "ig_media_id": existing.ig_media_id, "permalink": existing.permalink}

    account_issues = validate_publish_account(account, workspace)
    if account_issues:
        raise InstagramAPIError("; ".join(account_issues), recoverable=False, error_class="auth_gate")

    client = InstagramGraphClient(account)
    caption = _build_draft_caption(draft)
    attempt_num = scheduled.retry_count + 1
    container_id = scheduled.ig_container_id

    if container_id:
        c_status, detail = client.get_container_status(container_id)
        scheduled.container_status = c_status
        scheduled.save(update_fields=["container_status", "updated_at"])
        if c_status == "PUBLISHED":
            matched = _try_reconcile_post(
                client=client,
                scheduled=scheduled,
                draft=draft,
                account=account,
                caption=caption,
                attempt_num=attempt_num,
                container_id=container_id,
            )
            if matched:
                return {"reconciled": True, "published": True, "ig_media_id": matched.ig_media_id, "permalink": matched.permalink}
            return {"reconciled": False, "published": True, "container_status": c_status, "detail": "Meta reports container PUBLISHED; media item not yet listed."}
        if c_status == "EXPIRED":
            matched = _try_reconcile_post(
                client=client,
                scheduled=scheduled,
                draft=draft,
                account=account,
                caption=caption,
                attempt_num=attempt_num,
                container_id=container_id,
            )
            if matched:
                return {"reconciled": True, "published": True, "ig_media_id": matched.ig_media_id, "permalink": matched.permalink}
            scheduled.reconciliation_required = False
            scheduled.status = ContentDraft.Status.FAILED
            scheduled.last_error = f"Container expired without matching published media. {detail}".strip()[:900]
            scheduled.save(update_fields=["reconciliation_required", "status", "last_error", "updated_at"])
            return {"reconciled": True, "published": False, "container_status": c_status}

    matched = _try_reconcile_post(
        client=client,
        scheduled=scheduled,
        draft=draft,
        account=account,
        caption=caption,
        attempt_num=attempt_num,
        container_id=container_id,
    )
    if matched:
        return {"reconciled": True, "published": True, "ig_media_id": matched.ig_media_id, "permalink": matched.permalink}
    return {
        "reconciled": False,
        "published": False,
        "container_status": scheduled.container_status,
        "reconciliation_required": scheduled.reconciliation_required,
        "detail": "No matching published post found on Meta yet.",
    }


def _claim_scheduled_post(scheduled_id, worker_id: str) -> tuple[ScheduledPost, PublishedPost | None]:
    """Atomically lock and claim a ScheduledPost row, preventing concurrent duplicate publishes."""
    now = timezone.now()
    stale_cutoff = now - timedelta(minutes=_LOCK_STALE_MINUTES)
    with transaction.atomic():
        locked = (
            ScheduledPost.objects.select_for_update()
            .select_related("workspace", "draft", "instagram_account")
            .get(id=scheduled_id)
        )
        existing = PublishedPost.objects.filter(draft=locked.draft).first()
        if existing:
            return locked, existing
        if locked.status == ContentDraft.Status.PUBLISHED:
            raise InstagramAPIError(
                "Scheduled post is already marked published.",
                recoverable=False,
                error_class="already_published",
            )
        if locked.status == ContentDraft.Status.PROCESSING and locked.locked_at and locked.locked_at > stale_cutoff:
            raise InstagramAPIError(
                "Scheduled post is already being processed by another worker.",
                recoverable=True,
                error_class="locked",
            )
        locked.status = ContentDraft.Status.PROCESSING
        locked.locked_at = now
        locked.locked_by = str(worker_id or "backend")[:120]
        locked.save(update_fields=["status", "locked_at", "locked_by", "updated_at"])
        return locked, None


def prepare_ig_container_for_scheduled_post(
    scheduled: ScheduledPost,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Pre-create (and persist) an Instagram media container shortly before scheduled_for
    so the final publish call at slot time executes immediately.
    NEVER calls media_publish.
    """
    check_now = _to_utc_aware(now or timezone.now())
    workspace = scheduled.workspace
    draft = scheduled.draft
    account = scheduled.instagram_account

    if bool(getattr(settings, "DRY_RUN", True)) or not is_live_publish_env_allowed():
        return {"prepared": False, "reason": "Live publishing env gates are disabled."}
    if not bool(getattr(settings, "ENABLE_SCHEDULED_LIVE_PUBLISHING", False)):
        return {"prepared": False, "reason": "ENABLE_SCHEDULED_LIVE_PUBLISHING is disabled."}
    if workspace.automation_paused:
        return {"prepared": False, "reason": "Workspace automation is paused."}
    if not getattr(workspace, "auto_prepare_ig_containers", True):
        return {"prepared": False, "reason": "Container pre-creation is disabled for this workspace."}
    if scheduled.reconciliation_required:
        return {"prepared": False, "reason": "Post requires reconciliation."}
    if scheduled.ig_container_id:
        return {
            "prepared": False,
            "reason": "Container already exists.",
            "ig_container_id": scheduled.ig_container_id,
            "container_status": scheduled.container_status,
        }
    if draft.post_type != ContentDraft.PostType.REEL:
        return {"prepared": False, "reason": "Container pre-creation is enabled for Reels only."}
    if PublishedPost.objects.filter(draft=draft).exists():
        return {"prepared": False, "reason": "Draft already published."}
    rolling_ok, rolling_reason = check_rolling_24_7_publish_safeguard(scheduled)
    if not rolling_ok:
        return {"prepared": False, "reason": rolling_reason}

    account_issues = validate_publish_account(account, workspace, now=check_now)
    if account_issues:
        return {"prepared": False, "reason": "; ".join(account_issues)}
    assets = list(draft.media_assets.all())
    is_explicitly_approved = draft.approved_by_id is not None and draft.approved_at is not None
    media_issues, _ = _validate_media_and_image_rights(
        scheduled,
        draft,
        assets,
        is_explicitly_approved=is_explicitly_approved,
    )
    if media_issues:
        return {"prepared": False, "reason": "; ".join(media_issues)}

    client = InstagramGraphClient(account)
    caption = _build_draft_caption(draft)
    container_id = client.create_reel_container(assets[0].url, caption, share_to_feed=True)
    with transaction.atomic():
        locked = ScheduledPost.objects.select_for_update().get(id=scheduled.id)
        if locked.ig_container_id:
            return {
                "prepared": False,
                "ig_container_id": locked.ig_container_id,
                "container_status": locked.container_status,
            }
        locked.ig_container_id = container_id
        locked.container_status = "IN_PROGRESS"
        locked.save(update_fields=["ig_container_id", "container_status", "updated_at"])
        DailyReelSlot.objects.filter(scheduled_post=locked).exclude(
            status=DailyReelSlot.Status.PUBLISHED
        ).update(status=DailyReelSlot.Status.CONTAINER_READY, updated_at=check_now)

    return {
        "prepared": True,
        "scheduled_post_id": str(scheduled.id),
        "ig_container_id": container_id,
        "container_status": "IN_PROGRESS",
    }


def execute_scheduled_publish(
    scheduled: ScheduledPost,
    *,
    worker_id: str = "backend",
    dry_run: bool | None = None,
    live_publish_authorized: bool = False,
    require_explicit_approval: bool = False,
    check_schedule_time: bool = True,
    enforce_daily_reel_cap: bool = True,
    now: datetime | None = None,
) -> PublishedPost:
    """
    Execute idempotent, guarded Instagram publishing with:
      - Un-overridable environment DRY_RUN & ALLOW_LIVE_PUBLISHING enforcement
      - Explicit live publishing authorization check
      - UTC scheduled_for due-time enforcement (never publishes early when check_schedule_time=True)
      - Workspace ownership, pause control, editorial approval & account health checks
      - Media type, news image presence, and unresolved image-rights checks
      - Atomic ScheduledPost claim + container ID persistence before publish
      - Full FINISHED / IN_PROGRESS / ERROR / EXPIRED / PUBLISHED handling
      - Timeout reconciliation before ever retrying an uncertain publish request
    """
    check_now = _to_utc_aware(now or timezone.now())
    if is_dry_run_enforced(dry_run):
        raise InstagramAPIError(
            "DRY_RUN is enabled; live Instagram publishing is blocked.",
            recoverable=False,
            error_class="dry_run",
        )
    if not is_live_publish_env_allowed():
        raise InstagramAPIError(
            "Live publishing requires ALLOW_LIVE_PUBLISHING=true and DRY_RUN=false in backend environment.",
            recoverable=False,
            error_class="auth_gate",
        )
    if not live_publish_authorized:
        raise InstagramAPIError(
            "Explicit live_publish_authorized=true authorization is required before publishing to Instagram.",
            recoverable=False,
            error_class="auth_gate",
        )
    if check_schedule_time and scheduled.scheduled_for and _to_utc_aware(scheduled.scheduled_for) > check_now:
        raise InstagramAPIError(
            f"Publishing blocked: scheduled time ({_to_utc_aware(scheduled.scheduled_for).isoformat()}) has not arrived yet.",
            recoverable=True,
            error_class="not_due",
        )

    workspace = scheduled.workspace
    if workspace.automation_paused:
        raise InstagramAPIError("Workspace automation is paused. Publishing blocked.", recoverable=True, error_class="paused")

    draft = scheduled.draft
    if draft.workspace_id != workspace.id:
        raise InstagramAPIError("Draft does not belong to the scheduled workspace.", recoverable=False, error_class="auth_gate")
    if draft.status in {ContentDraft.Status.CANCELLED, ContentDraft.Status.DRAFT}:
        raise InstagramAPIError(
            f"Publishing blocked: draft status is '{draft.status}' (must be approved or scheduled).",
            recoverable=False,
            error_class="auth_gate",
        )

    # Explicit authorization guard: never publish without human approval OR confirmed automatic mode
    is_explicitly_approved = draft.approved_by_id is not None and draft.approved_at is not None
    is_auto_allowed = workspace.automation_mode == Workspace.AutomationMode.AUTOMATIC
    if require_explicit_approval and not is_explicitly_approved:
        raise InstagramAPIError(
            "Publishing blocked: manual live publish requires explicit editorial approval.",
            recoverable=False,
            error_class="auth_gate",
        )
    if not is_explicitly_approved and not is_auto_allowed:
        raise InstagramAPIError(
            "Publishing blocked: draft requires explicit editorial approval or confirmed Automatic mode.",
            recoverable=False,
            error_class="auth_gate",
        )

    account = scheduled.instagram_account
    if account.token_expires_at and account.token_expires_at <= check_now:
        account.status = InstagramAccount.Status.EXPIRED
        account.last_error = "Instagram access token expired."
        account.save(update_fields=["status", "last_error", "updated_at"])
        raise InstagramAPIError("Instagram access token has expired. Reconnect or refresh token.", recoverable=False, error_class="expired_token")

    account_issues = validate_publish_account(account, workspace, now=check_now)
    if account_issues:
        raise InstagramAPIError("; ".join(account_issues), recoverable=False, error_class="auth_gate")

    existing = PublishedPost.objects.filter(draft=draft).first()
    if existing:
        return existing

    # Block automatic non-slot / legacy / non-Tamil / duplicate-story publishing in rolling 24/7 mode.
    rolling_ok, rolling_reason = check_rolling_24_7_publish_safeguard(scheduled)
    if not rolling_ok:
        raise InstagramAPIError(
            rolling_reason,
            recoverable=False,
            error_class="rolling_legacy_blocked",
        )

    # Enforce hard daily IST caps: 12 Reels, 24 Images, 36 total automated posts.
    if enforce_daily_reel_cap:
        max_total = get_max_auto_posts_daily()
        total_today = count_published_posts_today_ist(workspace, now=check_now)
        if total_today >= max_total:
            raise InstagramAPIError(
                f"Daily publishing cap reached ({total_today}/{max_total} posts published today IST).",
                recoverable=False,
                error_class="daily_cap_reached",
            )
        if draft.post_type == ContentDraft.PostType.REEL:
            max_reels = get_max_auto_reels_daily()
            published_today = count_published_reels_today_ist(workspace, now=check_now)
            if published_today >= max_reels:
                raise InstagramAPIError(
                    f"Daily Reel publishing cap reached ({published_today}/{max_reels} Reels published today IST).",
                    recoverable=False,
                    error_class="daily_cap_reached",
                )
        elif draft.post_type == ContentDraft.PostType.IMAGE:
            max_images = get_max_auto_images_daily()
            published_imgs = count_published_images_today_ist(workspace, now=check_now)
            if published_imgs >= max_images:
                raise InstagramAPIError(
                    f"Daily image publishing cap reached ({published_imgs}/{max_images} images published today IST).",
                    recoverable=False,
                    error_class="daily_cap_reached",
                )

    # Check actual Instagram account 24h publishing quota via official Graph API.
    if enforce_daily_reel_cap:
        try:
            quota_info = InstagramGraphClient(account).get_content_publishing_limit()
            if quota_info["quota_remaining"] <= 0:
                raise InstagramAPIError(
                    f"Instagram account 24h publishing quota exhausted ({quota_info['quota_usage']}/{quota_info['quota_total']}).",
                    recoverable=True,
                    error_class="ig_quota_exhausted",
                )
        except InstagramAPIError as quota_exc:
            if quota_exc.error_class == "ig_quota_exhausted":
                raise
            logger.warning("Instagram quota check unavailable (continuing with local IST caps): %s", sanitize_meta_error(quota_exc))
        except Exception as quota_exc:
            logger.warning("Instagram quota check skipped: %s", sanitize_meta_error(quota_exc))

    # Pre-claim validation for media integrity, required news photos, unresolved rights, and sensitive articles
    pre_assets = list(draft.media_assets.all())
    pre_media_issues, _ = _validate_media_and_image_rights(
        scheduled,
        draft,
        pre_assets,
        is_explicitly_approved=is_explicitly_approved,
    )
    if pre_media_issues:
        # Preserve auth_gate error_class when sensitive/unverified article approval blocks publishing
        is_approval_block = any("requires human review" in msg for msg in pre_media_issues)
        raise InstagramAPIError(
            "; ".join(pre_media_issues),
            recoverable=False,
            error_class="auth_gate" if is_approval_block else "media_validation",
        )

    # Atomically lock & transition to processing
    scheduled, already_published = _claim_scheduled_post(scheduled.id, worker_id=worker_id)
    if already_published:
        return already_published

    draft = scheduled.draft
    account = scheduled.instagram_account
    workspace = scheduled.workspace
    assets = list(draft.media_assets.all())
    if not assets:
        scheduled.status = ContentDraft.Status.FAILED
        scheduled.locked_at = None
        scheduled.locked_by = ""
        scheduled.last_error = "Draft has no attached media assets."
        scheduled.save(update_fields=["status", "locked_at", "locked_by", "last_error", "updated_at"])
        raise InstagramAPIError("Draft has no attached media assets.", recoverable=False, error_class="media_validation")

    client = InstagramGraphClient(account)
    caption = _build_draft_caption(draft)
    attempt_num = scheduled.retry_count + 1
    container_id = scheduled.ig_container_id or ""

    def _persist_container_status(c_status: str) -> None:
        scheduled.container_status = c_status[:32]
        scheduled.save(update_fields=["container_status", "updated_at"])

    try:
        # 1. Reconcile FIRST when prior attempt ended uncertainly — never blindly republish!
        if scheduled.reconciliation_required:
            if container_id:
                c_status, detail = client.get_container_status(container_id)
                _persist_container_status(c_status)
                if c_status == "PUBLISHED":
                    matched = _try_reconcile_post(
                        client=client,
                        scheduled=scheduled,
                        draft=draft,
                        account=account,
                        caption=caption,
                        attempt_num=attempt_num,
                        container_id=container_id,
                    )
                    if matched:
                        return matched
                    raise InstagramAPIError(
                        "Meta reports container PUBLISHED; refusing duplicate publish until media listing syncs.",
                        recoverable=True,
                        error_class="reconciliation_required",
                    )
                if c_status == "ERROR":
                    scheduled.reconciliation_required = False
                    scheduled.save(update_fields=["reconciliation_required", "updated_at"])
                    raise InstagramAPIError(
                        f"Previous container failed on Meta: {detail or 'ERROR'}",
                        recoverable=False,
                        error_class="container_error",
                    )
                if c_status == "EXPIRED":
                    matched = _try_reconcile_post(
                        client=client,
                        scheduled=scheduled,
                        draft=draft,
                        account=account,
                        caption=caption,
                        attempt_num=attempt_num,
                        container_id=container_id,
                    )
                    if matched:
                        return matched
                    raise InstagramAPIError(
                        "Previous container expired after an uncertain publish; manual reconciliation required before republishing.",
                        recoverable=False,
                        error_class="reconciliation_required",
                    )
            matched = _try_reconcile_post(
                client=client,
                scheduled=scheduled,
                draft=draft,
                account=account,
                caption=caption,
                attempt_num=attempt_num,
                container_id=container_id,
            )
            if matched:
                return matched
            raise InstagramAPIError(
                "Previous publish attempt timed out or had uncertain status. Refusing blind republish until reconciled.",
                recoverable=True,
                error_class="reconciliation_required",
            )

        # 2. Reuse persisted container if present, otherwise create and persist container ID BEFORE polling/publishing
        if container_id:
            existing_status, detail = client.get_container_status(container_id)
            _persist_container_status(existing_status)
            if existing_status == "PUBLISHED":
                matched = _try_reconcile_post(
                    client=client,
                    scheduled=scheduled,
                    draft=draft,
                    account=account,
                    caption=caption,
                    attempt_num=attempt_num,
                    container_id=container_id,
                )
                if matched:
                    return matched
                scheduled.reconciliation_required = True
                scheduled.save(update_fields=["reconciliation_required", "updated_at"])
                raise InstagramAPIError(
                    "Container is already PUBLISHED on Meta; awaiting reconciliation.",
                    recoverable=True,
                    error_class="reconciliation_required",
                )
            if existing_status == "ERROR":
                raise InstagramAPIError(
                    f"Existing container processing failed: {detail or 'ERROR'}",
                    recoverable=False,
                    error_class="container_error",
                )
            if existing_status == "EXPIRED":
                # Safe to create a brand-new container because reconciliation_required is False
                scheduled.ig_container_id = ""
                scheduled.container_status = "EXPIRED"
                scheduled.save(update_fields=["ig_container_id", "container_status", "updated_at"])
                container_id = ""

        if not container_id:
            if draft.post_type == ContentDraft.PostType.IMAGE:
                container_id = client.create_image_container(assets[0].url, caption)
            elif draft.post_type == ContentDraft.PostType.REEL:
                container_id = client.create_reel_container(assets[0].url, caption, share_to_feed=True)
            elif draft.post_type == ContentDraft.PostType.CAROUSEL:
                child_ids: list[str] = []
                for asset in assets[:10]:
                    child_id = client.create_image_container(asset.url, "", is_carousel_item=True)
                    child_ids.append(child_id)
                for cid in child_ids:
                    child_status = client.wait_for_container_ready(cid, max_polls=6, delay_seconds=2)
                    if child_status not in {"FINISHED", "PUBLISHED"}:
                        raise InstagramAPIError(f"Carousel child container not ready: {child_status}", recoverable=True)
                container_id = client.create_carousel_container(child_ids, caption)
            else:
                raise InstagramAPIError(f"Unsupported post type: {draft.post_type}", recoverable=False, error_class="media_validation")

            # Persist container ID BEFORE waiting/publishing so crashes/timeouts can reconcile!
            scheduled.ig_container_id = container_id
            scheduled.container_status = "IN_PROGRESS"
            scheduled.save(update_fields=["ig_container_id", "container_status", "updated_at"])

        # 3. Poll container readiness (Reels, reused containers, and carousels)
        if draft.post_type in {ContentDraft.PostType.REEL, ContentDraft.PostType.CAROUSEL} or scheduled.container_status != "FINISHED":
            terminal_status = client.wait_for_container_ready(
                container_id,
                on_status=_persist_container_status,
            )
            if terminal_status == "PUBLISHED":
                matched = _try_reconcile_post(
                    client=client,
                    scheduled=scheduled,
                    draft=draft,
                    account=account,
                    caption=caption,
                    attempt_num=attempt_num,
                    container_id=container_id,
                )
                if matched:
                    return matched
                scheduled.reconciliation_required = True
                scheduled.save(update_fields=["reconciliation_required", "updated_at"])
                raise InstagramAPIError(
                    "Container reported PUBLISHED during readiness check; awaiting reconciliation.",
                    recoverable=True,
                    error_class="reconciliation_required",
                )

        # 4. Mark publish_started_at & reconciliation_required BEFORE calling media_publish
        scheduled.publish_started_at = timezone.now()
        scheduled.reconciliation_required = True
        scheduled.save(update_fields=["publish_started_at", "reconciliation_required", "updated_at"])

        try:
            ig_media_id = client.publish_container(container_id)
        except InstagramAPIError as pub_exc:
            if pub_exc.error_class == "uncertain_timeout":
                matched = _try_reconcile_post(
                    client=client,
                    scheduled=scheduled,
                    draft=draft,
                    account=account,
                    caption=caption,
                    attempt_num=attempt_num,
                    container_id=container_id,
                )
                if matched:
                    return matched
                # Keep reconciliation_required=True so retries never blindly republish!
                raise
            # Definitive Meta 4xx rejection means the publish did NOT go through
            if pub_exc.status_code is not None and 400 <= pub_exc.status_code < 500 and pub_exc.status_code != 429:
                scheduled.reconciliation_required = False
                scheduled.save(update_fields=["reconciliation_required", "updated_at"])
            raise

        permalink = ""
        try:
            permalink = client.get_permalink(ig_media_id)
        except InstagramAPIError:
            pass

        return _record_published_post(
            scheduled=scheduled,
            draft=draft,
            account=account,
            ig_media_id=ig_media_id,
            container_id=container_id,
            permalink=permalink,
            attempt_num=attempt_num,
            reconciled=False,
        )
    except InstagramAPIError as exc:
        clean_err = sanitize_meta_error(exc, client.access_token)
        PublishingAttempt.objects.create(
            scheduled_post=scheduled,
            attempt_number=attempt_num,
            container_id=container_id,
            http_status=exc.status_code,
            error_class=exc.error_class or ("recoverable" if exc.recoverable else "permanent"),
            error_message=clean_err[:1000],
            succeeded=False,
        )
        scheduled.retry_count = attempt_num
        scheduled.last_error = clean_err[:1000]
        scheduled.locked_at = None
        scheduled.locked_by = ""
        if exc.error_class in {"uncertain_timeout", "reconciliation_required"}:
            scheduled.reconciliation_required = True
            scheduled.status = ContentDraft.Status.FAILED
        elif not exc.recoverable or attempt_num >= scheduled.max_retries:
            scheduled.status = ContentDraft.Status.FAILED
        else:
            scheduled.status = ContentDraft.Status.SCHEDULED
        scheduled.save(
            update_fields=[
                "retry_count",
                "last_error",
                "status",
                "reconciliation_required",
                "locked_at",
                "locked_by",
                "updated_at",
            ]
        )
        raise
