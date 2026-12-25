"""
Official Meta Instagram Graph API Client (Agent 10).
Supports Instagram Login and Facebook Login modes with idempotency,
container readiness polling, long-lived token refresh, timeout reconciliation,
exponential backoff, and explicit publishing authorization enforcement.
Never uses unofficial APIs, Selenium, or password scraping.
"""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

import requests
from django.conf import settings
from django.utils import timezone

from apps.instagram.models import InstagramAccount
from apps.publishing.models import PublishedPost, PublishingAttempt, ScheduledPost
from apps.workspaces.models import Workspace

logger = logging.getLogger(__name__)


class InstagramAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None, recoverable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.recoverable = recoverable


class InstagramGraphClient:
    def __init__(self, account: InstagramAccount):
        self.account = account
        self.api_version = settings.INSTAGRAM_GRAPH_API_VERSION
        host = (
            "https://graph.instagram.com"
            if account.login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN
            else "https://graph.facebook.com"
        )
        self.base_url = f"{host}/{self.api_version}"
        self.access_token = account.get_access_token()

    def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        req_params = {**(params or {}), "access_token": self.access_token}
        try:
            resp = requests.request(method, url, params=req_params, data=data, timeout=25)
        except requests.Timeout as exc:
            raise InstagramAPIError("Meta API request timed out — reconcile status before retry.", recoverable=True) from exc
        except requests.RequestException as exc:
            raise InstagramAPIError(f"Network error contacting Meta Graph API: {exc}", recoverable=True) from exc

        payload = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in payload:
            err = payload.get("error", {})
            msg = err.get("message", resp.text[:300])
            code = err.get("code")
            recoverable = resp.status_code in {429, 500, 502, 503, 504} or code in {4, 17, 32, 613}
            raise InstagramAPIError(msg, status_code=resp.status_code, recoverable=recoverable)
        return payload

    def refresh_long_lived_token(self) -> str:
        """Refresh Instagram Login long-lived token (60 days validity)."""
        if self.account.login_mode != InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
            raise InstagramAPIError("Token refresh endpoint applies to Instagram Login tokens.", recoverable=False)
        res = requests.get(
            "https://graph.instagram.com/refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": self.access_token},
            timeout=20,
        )
        data = res.json() if res.content else {}
        if res.status_code >= 400 or "access_token" not in data:
            raise InstagramAPIError(data.get("error", {}).get("message", "Token refresh failed."), status_code=res.status_code)
        new_token = data["access_token"]
        expires_in = int(data.get("expires_in", 60 * 86400))
        self.account.set_access_token(new_token)
        self.account.token_expires_at = timezone.now() + timedelta(seconds=expires_in)
        self.account.status = InstagramAccount.Status.CONNECTED
        self.account.last_verified_at = timezone.now()
        self.account.save(update_fields=["encrypted_access_token", "token_expires_at", "status", "last_verified_at", "updated_at"])
        self.access_token = new_token
        return new_token

    def verify_media_url_accessible(self, url: str, expected_prefix: str) -> None:
        """Confirm generated Cloudinary media URL is publicly reachable via HTTPS before Meta ingestion."""
        cleaned = (url or "").strip()
        if not cleaned.startswith("https://"):
            raise InstagramAPIError("Media URL must use HTTPS for Instagram Graph API ingestion.", recoverable=False)
        try:
            resp = requests.head(cleaned, timeout=15, allow_redirects=True)
            if resp.status_code == 405:
                resp = requests.get(cleaned, stream=True, timeout=15, allow_redirects=True, headers={"Range": "bytes=0-15"})
        except requests.RequestException as exc:
            raise InstagramAPIError(f"Unable to verify media URL reachability: {exc}", recoverable=True) from exc
        if resp.status_code >= 400:
            raise InstagramAPIError(f"Media URL returned HTTP {resp.status_code} prior to Meta ingestion.", recoverable=False)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype and not ctype.startswith(expected_prefix):
            raise InstagramAPIError(f"Media URL Content-Type '{ctype}' does not match '{expected_prefix}*'.", recoverable=False)

    def create_image_container(self, image_url: str, caption: str, is_carousel_item: bool = False) -> str:
        self.verify_media_url_accessible(image_url, "image/")
        data: dict[str, Any] = {"image_url": image_url}
        if is_carousel_item:
            data["is_carousel_item"] = "true"
        else:
            data["caption"] = caption
        res = self._request("POST", f"{self.account.ig_user_id}/media", data=data)
        return res["id"]

    def create_reel_container(self, video_url: str, caption: str) -> str:
        self.verify_media_url_accessible(video_url, "video/")
        res = self._request(
            "POST",
            f"{self.account.ig_user_id}/media",
            data={"media_type": "REELS", "video_url": video_url, "caption": caption},
        )
        return res["id"]

    def create_carousel_container(self, child_ids: list[str], caption: str) -> str:
        res = self._request(
            "POST",
            f"{self.account.ig_user_id}/media",
            data={"media_type": "CAROUSEL", "children": ",".join(child_ids), "caption": caption},
        )
        return res["id"]

    def wait_for_container_ready(self, container_id: str, max_polls: int = 12, delay_seconds: int = 5) -> None:
        for _ in range(max_polls):
            res = self._request("GET", container_id, params={"fields": "status_code,status"})
            status_code = res.get("status_code")
            if status_code in {"FINISHED", "PUBLISHED"}:
                return
            if status_code == "ERROR":
                raise InstagramAPIError(f"Container processing failed: {res.get('status')}", recoverable=False)
            time.sleep(delay_seconds)
        raise InstagramAPIError("Container did not finish processing in time.", recoverable=True)

    def publish_container(self, container_id: str) -> str:
        res = self._request("POST", f"{self.account.ig_user_id}/media_publish", data={"creation_id": container_id})
        return res["id"]

    def get_permalink(self, media_id: str) -> str:
        res = self._request("GET", media_id, params={"fields": "permalink"})
        return res.get("permalink", "")

    def reconcile_recent_media(self, caption_prefix: str) -> dict[str, Any] | None:
        """Check recent media items to avoid duplicate submission after a publish timeout."""
        res = self._request("GET", f"{self.account.ig_user_id}/media", params={"fields": "id,caption,permalink,timestamp", "limit": 10})
        snippet = caption_prefix.strip()[:60]
        if not snippet:
            return None
        for item in res.get("data", []):
            if (item.get("caption") or "").startswith(snippet):
                return item
        return None

    def get_media_insights(self, media_id: str, metrics: list[str]) -> dict[str, Any]:
        res = self._request("GET", f"{media_id}/insights", params={"metric": ",".join(metrics)})
        return {item["name"]: item["values"][0]["value"] for item in res.get("data", []) if item.get("values")}


def execute_scheduled_publish(scheduled: ScheduledPost) -> PublishedPost:
    """Execute idempotent publish with explicit approval/mode guard, backoff, and audit logging."""
    workspace = scheduled.workspace
    if workspace.automation_paused:
        raise InstagramAPIError("Workspace automation is paused. Publishing blocked.", recoverable=True)

    draft = scheduled.draft
    # Explicit authorization guard: never auto-publish without human approval OR confirmed automatic mode
    is_explicitly_approved = draft.approved_by_id is not None and draft.approved_at is not None
    is_auto_allowed = workspace.automation_mode == Workspace.AutomationMode.AUTOMATIC
    if not is_explicitly_approved and not is_auto_allowed:
        raise InstagramAPIError(
            "Publishing blocked: draft requires explicit editorial approval or confirmed Automatic mode.",
            recoverable=False,
        )

    # Block sensitive or unverified attached articles even in automatic mode
    for article in draft.articles.all():
        if article.is_sensitive or article.verification_status in {"unverified", "conflicting_reports", "needs_human_review"}:
            if not is_explicitly_approved:
                raise InstagramAPIError(
                    f"Publishing blocked: article '{article.title[:60]}' requires human review.",
                    recoverable=False,
                )

    account = scheduled.instagram_account
    if account.token_expires_at and account.token_expires_at <= timezone.now():
        account.status = InstagramAccount.Status.EXPIRED
        account.save(update_fields=["status", "updated_at"])
        raise InstagramAPIError("Instagram access token has expired. Reconnect or refresh token.", recoverable=False)

    existing = PublishedPost.objects.filter(draft=draft).first()
    if existing:
        return existing

    client = InstagramGraphClient(account)
    assets = list(draft.media_assets.all())
    if not assets:
        raise InstagramAPIError("Draft has no attached media assets.", recoverable=False)

    caption = f"{draft.caption}\n\n{' '.join(draft.hashtags[:15])}".strip()
    attempt_num = scheduled.retry_count + 1
    container_id = ""
    try:
        if draft.post_type == "image":
            container_id = client.create_image_container(assets[0].url, caption)
        elif draft.post_type == "reel":
            container_id = client.create_reel_container(assets[0].url, caption)
            client.wait_for_container_ready(container_id)
        elif draft.post_type == "carousel":
            child_ids = [client.create_image_container(a.url, "", is_carousel_item=True) for a in assets[:10]]
            for cid in child_ids:
                client.wait_for_container_ready(cid, max_polls=6, delay_seconds=2)
            container_id = client.create_carousel_container(child_ids, caption)
        else:
            raise InstagramAPIError(f"Unsupported post type: {draft.post_type}", recoverable=False)

        ig_media_id = client.publish_container(container_id)
        permalink = ""
        try:
            permalink = client.get_permalink(ig_media_id)
        except InstagramAPIError:
            pass

        PublishingAttempt.objects.create(
            scheduled_post=scheduled,
            attempt_number=attempt_num,
            container_id=container_id,
            succeeded=True,
        )
        scheduled.status = "published"
        scheduled.last_error = ""
        scheduled.save(update_fields=["status", "last_error", "updated_at"])
        draft.status = "published"
        draft.save(update_fields=["status", "updated_at"])

        return PublishedPost.objects.create(
            workspace=workspace,
            draft=draft,
            instagram_account=account,
            post_type=draft.post_type,
            ig_media_id=ig_media_id,
            ig_container_id=container_id,
            permalink=permalink,
            published_at=timezone.now(),
        )
    except InstagramAPIError as exc:
        PublishingAttempt.objects.create(
            scheduled_post=scheduled,
            attempt_number=attempt_num,
            container_id=container_id,
            http_status=exc.status_code,
            error_class="recoverable" if exc.recoverable else "permanent",
            error_message=str(exc)[:1000],
            succeeded=False,
        )
        scheduled.retry_count = attempt_num
        scheduled.last_error = str(exc)[:1000]
        if not exc.recoverable or attempt_num >= scheduled.max_retries:
            scheduled.status = "failed"
        scheduled.save(update_fields=["retry_count", "last_error", "status", "updated_at"])
        raise
