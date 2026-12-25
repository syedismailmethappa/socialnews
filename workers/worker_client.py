"""Authenticated client for GitHub Actions workers calling Django internal job APIs."""
from __future__ import annotations

import os
from typing import Any
import requests


class WorkerClient:
    def __init__(self) -> None:
        self.base_url = os.environ["BACKEND_API_URL"].rstrip("/")
        self.token = os.environ["WORKER_SERVICE_TOKEN"]
        self.worker_id = os.getenv("GITHUB_RUN_ID", "local-worker")
        self.headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    def wake_backend(self) -> None:
        resp = requests.get(f"{self.base_url}/api/health/", timeout=60)
        resp.raise_for_status()

    def claim_job(self, job_types: list[str]) -> dict[str, Any] | None:
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/claim/",
            headers=self.headers,
            json={"worker_id": self.worker_id, "job_types": job_types},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json().get("job")

    def fetch_job_context(self, job_id: str) -> dict[str, Any]:
        resp = requests.get(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/context/",
            headers=self.headers,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def execute_job(self, job_id: str) -> dict[str, Any]:
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/execute/",
            headers=self.headers,
            timeout=180,
        )
        resp.raise_for_status()
        return resp.json()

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

    def enqueue_downstream_job(self, job_id: str, job_type: str, payload: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
        resp = requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/enqueue-next/",
            headers=self.headers,
            json={"job_type": job_type, "payload": payload, "dry_run": dry_run},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def complete(self, job_id: str, succeeded: bool, result: dict[str, Any] | None = None, error: str = "") -> None:
        requests.post(
            f"{self.base_url}/api/v1/automation/internal/jobs/{job_id}/complete/",
            headers=self.headers,
            json={"succeeded": succeeded, "result": result or {}, "error": error},
            timeout=30,
        )
