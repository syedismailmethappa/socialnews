"""Authenticated client for GitHub Actions workers calling Django internal job APIs."""
from __future__ import annotations

import os
import re
from typing import Any
import requests

_SECRET_REDACT_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-\._~\+\/]+=*", re.IGNORECASE),
    re.compile(r"(access_token|client_secret|appsecret_proof|authorization)([\"']?\s*[:=]\s*[\"']?)([^\"'\s&,}]+)", re.IGNORECASE),
    re.compile(r"\bEAA[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bIG[A-Za-z0-9_\-\.]{16,}\b"),
)


def sanitize_error(message: Any, extra_secret: str = "", max_length: int = 1000) -> str:
    """Strip Meta access tokens, Bearer headers, and worker service tokens from error output."""
    text = str(message or "")
    if extra_secret and len(extra_secret) >= 6:
        text = text.replace(extra_secret, "[REDACTED]")
    for pattern in _SECRET_REDACT_PATTERNS:
        if pattern.groups >= 3:
            text = pattern.sub(r"\1\2[REDACTED]", text)
        elif pattern.groups == 1:
            text = pattern.sub(r"\1[REDACTED]", text)
        else:
            text = pattern.sub("[REDACTED]", text)
    return text.strip()[:max_length]


class WorkerClient:
    def __init__(self) -> None:
        self.base_url = os.environ["BACKEND_API_URL"].rstrip("/")
        self.token = os.environ["WORKER_SERVICE_TOKEN"]
        self.worker_id = os.getenv("GITHUB_RUN_ID", "local-worker")
        self.headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    def wake_backend(self) -> None:
        resp = requests.get(f"{self.base_url}/api/health/", timeout=60)
        resp.raise_for_status()

    def claim_job(self, job_types: list[str], scheduled_post_id: str | None = None) -> dict[str, Any] | None:
        body: dict[str, Any] = {"worker_id": self.worker_id, "job_types": job_types}
        if scheduled_post_id:
            body["scheduled_post_id"] = str(scheduled_post_id).strip()
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/claim/",
            headers=self.headers,
            json=body,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json().get("job")

    def trigger_daily_pipeline(
        self,
        *,
        dry_run: bool = True,
        trigger_source: str = "schedule",
        workspace_ids: list[str] | None = None,
        scheduled_for: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "dry_run": bool(dry_run),
            "trigger_source": str(trigger_source or "schedule"),
        }
        if workspace_ids:
            body["workspace_ids"] = [str(w).strip() for w in workspace_ids if str(w).strip()]
        if scheduled_for:
            body["scheduled_for"] = str(scheduled_for).strip()
        if language:
            body["language"] = str(language).strip().lower()
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/daily-cycle/",
            headers=self.headers,
            json=body,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def prepare_daily_reels(
        self,
        *,
        dry_run: bool = True,
        batch: str | None = None,
        workspace_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"dry_run": bool(dry_run)}
        if batch:
            body["batch"] = str(batch).strip().lower()
        if workspace_ids:
            body["workspace_ids"] = [str(w).strip() for w in workspace_ids if str(w).strip()]
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/prepare-daily-reels/",
            headers=self.headers,
            json=body,
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()

    def inspect_publish_queue(self, scheduled_post_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": max(1, min(100, int(limit)))}
        if scheduled_post_id:
            params["scheduled_post_id"] = str(scheduled_post_id).strip()
        resp = requests.get(
            f"{self.base_url}/api/v1/automation/internal/publish-queue/",
            headers=self.headers,
            params=params,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def fetch_job_context(self, job_id: str) -> dict[str, Any]:
        resp = requests.get(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/context/",
            headers=self.headers,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def execute_job(self, job_id: str) -> dict[str, Any]:
        try:
            resp = requests.post(
                f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/execute/",
                headers=self.headers,
                timeout=180,
            )
        except requests.RequestException as exc:
            raise RuntimeError(sanitize_error(f"Worker execute request failed: {exc}", self.token)) from exc

        try:
            body = resp.json() if resp.content else {}
        except ValueError:
            body = {}

        if resp.status_code >= 400:
            raw_error = body.get("error") or body.get("detail") or f"HTTP {resp.status_code}"
            return {
                "succeeded": False,
                "error": sanitize_error(raw_error, self.token),
                "error_class": str(body.get("error_class") or ""),
                "recoverable": bool(body.get("recoverable", False)),
                "status_code": resp.status_code,
            }
        if isinstance(body, dict) and body.get("error"):
            body["error"] = sanitize_error(body["error"], self.token)
        return body

    def heartbeat(self, job_id: str, progress_percent: int | None = None, status_label: str | None = None) -> None:
        payload: dict[str, Any] = {}
        if progress_percent is not None:
            payload["progress_percent"] = progress_percent
        if status_label:
            payload["status_label"] = status_label
        requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/heartbeat/",
            headers=self.headers,
            json=payload,
            timeout=15,
        )

    def register_media_asset(self, job_id: str, asset_payload: dict[str, Any]) -> dict[str, Any]:
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/register-media/",
            headers=self.headers,
            json=asset_payload,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def create_draft_and_schedule(self, job_id: str, draft_payload: dict[str, Any]) -> dict[str, Any]:
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/create-draft/",
            headers=self.headers,
            json=draft_payload,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def enqueue_downstream_job(self, job_id: str, job_type: str, payload: dict[str, Any], dry_run: bool = True) -> dict[str, Any]:
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/enqueue-next/",
            headers=self.headers,
            json={"job_type": job_type, "payload": payload, "dry_run": dry_run},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def complete(self, job_id: str, succeeded: bool, result: dict[str, Any] | None = None, error: str = "") -> None:
        clean_err = sanitize_error(error, self.token) if error else ""
        requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/complete/",
            headers=self.headers,
            json={"succeeded": succeeded, "result": result or {}, "error": clean_err},
            timeout=30,
        )
