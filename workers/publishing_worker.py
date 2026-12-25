"""Scheduled Instagram publishing worker executed by GitHub Actions."""
from __future__ import annotations

import os
from worker_client import WorkerClient


def main() -> None:
    env_dry_run = os.getenv("DRY_RUN", "").strip().lower() in {"1", "true", "yes"}
    client = WorkerClient()
    client.wake_backend()
    while True:
        job = client.claim_job(["publish_post"])
        if not job:
            print("No pending publishing jobs.")
            break
        job_id = job["id"]
        payload = job.get("payload") or {}
        dry_run = bool(payload.get("dry_run", env_dry_run))
        try:
            client.heartbeat(job_id, progress_percent=10, status_label="checking_publish_gate")
            if dry_run:
                client.complete(
                    job_id,
                    succeeded=True,
                    result={
                        "dry_run": True,
                        "skipped_publish": True,
                        "reason": "Dry-run mode enabled; no live Instagram publish attempted.",
                    },
                )
                print(f"Dry-run skipped live publish for job {job_id}.")
                continue

            outcome = client.execute_job(job_id)
            client.complete(
                job_id,
                succeeded=bool(outcome.get("succeeded", False)),
                result=outcome.get("result", {}),
                error=outcome.get("error", ""),
            )
            print(f"Finished publish job {job_id} (succeeded={outcome.get('succeeded', False)}).")
        except Exception as exc:
            print(f"Publish job {job_id} failed: {exc}")
            client.complete(job_id, succeeded=False, error=str(exc)[:1000])


if __name__ == "__main__":
    main()
