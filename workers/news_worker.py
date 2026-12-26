"""News collection & verification/ranking worker executed by GitHub Actions."""
from __future__ import annotations

import os
if __package__:
    from .worker_client import WorkerClient
else:
    from worker_client import WorkerClient


def main() -> None:
    env_dry_run = os.getenv("DRY_RUN", "").strip().lower() in {"1", "true", "yes"}
    client = WorkerClient()
    client.wake_backend()
    while True:
        job = client.claim_job(["collect_news", "verify_and_rank"])
        if not job:
            print("No pending news jobs.")
            break
        job_id = job["id"]
        payload = job.get("payload") or {}
        dry_run = bool(payload.get("dry_run", env_dry_run))
        try:
            client.heartbeat(job_id, progress_percent=10, status_label=f"executing_{job['job_type']}")
            outcome = client.execute_job(job_id)
            succeeded = bool(outcome.get("succeeded", False))
            chained_jobs: list[str] = []

            if succeeded and payload.get("chain_pipeline"):
                if job["job_type"] == "collect_news":
                    nxt = client.enqueue_downstream_job(
                        job_id,
                        "verify_and_rank",
                        {
                            "dry_run": dry_run,
                            "chain_pipeline": True,
                            "language": payload.get("language", "en"),
                            "schedule": bool(payload.get("schedule", not dry_run)),
                        },
                        dry_run=dry_run,
                    )
                    if nxt.get("job_id"):
                        chained_jobs.append(nxt["job_id"])
                elif job["job_type"] == "verify_and_rank":
                    selected_count = int((outcome.get("result") or {}).get("selected_count") or 0)
                    if selected_count > 0:
                        nxt = client.enqueue_downstream_job(
                            job_id,
                            "render_image",
                            {
                                "dry_run": dry_run,
                                "chain_carousel": True,
                                "chain_video": True,
                                "language": payload.get("language", "en"),
                                "schedule": bool(payload.get("schedule", not dry_run)),
                            },
                            dry_run=dry_run,
                        )
                        if nxt.get("job_id"):
                            chained_jobs.append(nxt["job_id"])

            result = dict(outcome.get("result") or {})
            result["dry_run"] = dry_run
            if chained_jobs:
                result["chained_jobs"] = chained_jobs

            client.complete(
                job_id,
                succeeded=succeeded,
                result=result,
                error=outcome.get("error", ""),
            )
            print(f"Finished {job['job_type']} job {job_id} (succeeded={succeeded}, dry_run={dry_run}).")
        except Exception as exc:
            print(f"News job {job_id} failed: {exc}")
            client.complete(job_id, succeeded=False, error=str(exc)[:1000])


if __name__ == "__main__":
    main()
