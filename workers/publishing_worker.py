"""Scheduled Instagram publishing worker executed by GitHub Actions or locally on Windows 11."""
from __future__ import annotations

import os
from typing import Any, Mapping

try:
    from worker_client import WorkerClient, sanitize_error
except ImportError:
    from workers.worker_client import WorkerClient, sanitize_error

_NON_RETRYABLE_ERROR_CLASSES = {
    "reconciliation_required",
    "auth_gate",
    "expired_token",
    "container_error",
    "dry_run",
    "target_mismatch",
}


def _env_bool_default_true(env: Mapping[str, str], name: str) -> bool:
    """Fail-safe parser: returns True unless explicitly set to a false literal."""
    raw = str(env.get(name, "true")).strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _env_bool_default_false(env: Mapping[str, str], name: str) -> bool:
    """Fail-safe parser: returns True only when explicitly set to a true literal."""
    raw = str(env.get(name, "false")).strip().lower()
    return raw in {"1", "true", "yes", "on"}


def run_worker(client: Any | None = None, environ: Mapping[str, str] | None = None) -> dict[str, int]:
    env = environ if environ is not None else os.environ
    env_dry_run = _env_bool_default_true(env, "DRY_RUN")
    env_allow_live = _env_bool_default_false(env, "ALLOW_LIVE_PUBLISHING")
    only_scheduled_id = str(env.get("PUBLISH_ONLY_SCHEDULED_ID", "")).strip() or None
    raw_max = str(env.get("MAX_PUBLISH_PER_RUN", "")).strip()
    try:
        max_publish = max(0, int(raw_max)) if raw_max else (1 if only_scheduled_id else 0)
    except ValueError:
        max_publish = 1 if only_scheduled_id else 0
    if only_scheduled_id:
        max_publish = 1

    active_client = client if client is not None else WorkerClient()
    secret_token = str(getattr(active_client, "token", "") or "")
    active_client.wake_backend()

    stats = {"processed": 0, "skipped_dry_run": 0, "published": 0, "blocked": 0, "failed": 0}
    while True:
        job = active_client.claim_job(["publish_post"], scheduled_post_id=only_scheduled_id)
        if not job:
            print("No pending publishing jobs.")
            break
        stats["processed"] += 1
        job_id = job["id"]
        payload = job.get("payload") or {}
        job_sched_id = str(payload.get("scheduled_post_id") or "").strip()

        if only_scheduled_id and job_sched_id != only_scheduled_id:
            msg = "Claimed job does not match PUBLISH_ONLY_SCHEDULED_ID; refusing to execute."
            active_client.complete(
                job_id,
                succeeded=False,
                result={"error_class": "target_mismatch", "no_retry": True},
                error=msg,
            )
            stats["blocked"] += 1
            print(f"Blocked publish job {job_id}: {msg}")
            break

        # Environment DRY_RUN=True can NEVER be overridden by a job payload.
        dry_run = env_dry_run or (payload.get("dry_run") is not False)
        try:
            active_client.heartbeat(job_id, progress_percent=10, status_label="checking_publish_gate")
            if dry_run:
                reason = (
                    "Environment DRY_RUN is enabled; no live Instagram publish attempted."
                    if env_dry_run
                    else "Job dry_run is not explicitly false; live publish skipped."
                )
                active_client.complete(
                    job_id,
                    succeeded=True,
                    result={"dry_run": True, "skipped_publish": True, "reason": reason},
                )
                stats["skipped_dry_run"] += 1
                print(f"Dry-run skipped live publish for job {job_id}.")
            elif not env_allow_live:
                msg = "Live publishing blocked: ALLOW_LIVE_PUBLISHING=true is required in worker environment."
                active_client.complete(
                    job_id,
                    succeeded=False,
                    result={"error_class": "auth_gate", "no_retry": True},
                    error=msg,
                )
                stats["blocked"] += 1
                print(f"Blocked publish job {job_id}: {msg}")
            elif payload.get("live_publish_authorized") is not True:
                msg = "Live publishing blocked: job payload is missing live_publish_authorized=true."
                active_client.complete(
                    job_id,
                    succeeded=False,
                    result={"error_class": "auth_gate", "no_retry": True},
                    error=msg,
                )
                stats["blocked"] += 1
                print(f"Blocked publish job {job_id}: {msg}")
            else:
                outcome = active_client.execute_job(job_id)
                succeeded = bool(outcome.get("succeeded", False))
                result_data = dict(outcome.get("result") or {})
                err_class = str(outcome.get("error_class") or result_data.get("error_class") or "")
                if err_class:
                    result_data["error_class"] = err_class
                if err_class in _NON_RETRYABLE_ERROR_CLASSES:
                    result_data["no_retry"] = True
                clean_error = sanitize_error(outcome.get("error", ""), secret_token)
                active_client.complete(
                    job_id,
                    succeeded=succeeded,
                    result=result_data,
                    error=clean_error,
                )
                if succeeded:
                    stats["published"] += 1
                else:
                    stats["failed"] += 1
                print(f"Finished publish job {job_id} (succeeded={succeeded}).")
        except Exception as exc:
            clean_exc = sanitize_error(exc, secret_token)
            print(f"Publish job {job_id} failed: {clean_exc}")
            active_client.complete(job_id, succeeded=False, error=clean_exc)
            stats["failed"] += 1

        if max_publish > 0 and stats["processed"] >= max_publish:
            break

    return stats


def main() -> None:
    run_worker()


if __name__ == "__main__":
    main()
