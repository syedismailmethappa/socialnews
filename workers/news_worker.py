"""News collection & verification/ranking worker executed by GitHub Actions."""
from __future__ import annotations

import os
import sys
if __package__:
    from .worker_client import WorkerClient, sanitize_error
else:
    from worker_client import WorkerClient, sanitize_error


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _parse_workspace_ids(raw: str) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


def main() -> None:
    # Fail closed: default to DRY_RUN=True unless explicitly disabled in env.
    env_dry_run = _parse_bool_env("DRY_RUN", default=True)
    should_trigger = (
        _parse_bool_env("TRIGGER_DAILY_PIPELINE", default=False)
        or "--trigger-daily" in sys.argv[1:]
    )
    trigger_source = os.getenv("TRIGGER_SOURCE", "schedule").strip() or "schedule"
    workspace_ids = _parse_workspace_ids(os.getenv("AUTOMATION_WORKSPACE_IDS", ""))
    scheduled_for = os.getenv("SCHEDULED_FOR", "").strip() or None

    client = WorkerClient()
    client.wake_backend()

    if should_trigger:
        try:
            trigger_res = client.trigger_daily_pipeline(
                dry_run=env_dry_run,
                trigger_source=trigger_source,
                workspace_ids=workspace_ids or None,
                scheduled_for=scheduled_for,
            )
            slot_info = (trigger_res.get("slot") or {}).get("slot_ist") or ""
            print(
                f"Daily pipeline trigger (source={trigger_source}, slot={slot_info}, "
                f"automation_enabled={trigger_res.get('automation_enabled')}, "
                f"dry_run={trigger_res.get('dry_run')}, "
                f"created={trigger_res.get('created_count', 0)}, "
                f"existing={trigger_res.get('existing_count', 0)}, "
                f"skipped={trigger_res.get('skipped_count', 0)})."
            )
            if trigger_res.get("reason"):
                print(f"Trigger note: {trigger_res['reason']}")
        except Exception as exc:
            err = sanitize_error(exc, client.token)
            print(f"Failed to trigger scheduled daily pipeline: {err}")
            raise

    while True:
        job = client.claim_job(["collect_news", "verify_and_rank"])
        if not job:
            print("No pending news jobs.")
            break
        job_id = job["id"]
        payload = job.get("payload") or {}
        # Environment DRY_RUN must never be overridden by job payloads.
        dry_run = env_dry_run or bool(payload.get("dry_run", True))
        schedule = (not dry_run) and bool(payload.get("schedule", False))
        try:
            client.heartbeat(job_id, progress_percent=10, status_label=f"executing_{job['job_type']}")
            outcome = client.execute_job(job_id)
            succeeded = bool(outcome.get("succeeded", False))
            chained_jobs: list[str] = []

            if succeeded and payload.get("chain_pipeline"):
                is_rolling_24_7 = bool(
                    job.get("rolling_24_7")
                    or payload.get("rolling_24_7")
                    or (
                        job.get("workspace_auto_24_7_enabled")
                        and job.get("workspace_schedule_mode") != "fixed_batches"
                    )
                )
                if job["job_type"] == "collect_news":
                    nxt = client.enqueue_downstream_job(
                        job_id,
                        "verify_and_rank",
                        {
                            "dry_run": dry_run,
                            "chain_pipeline": True,
                            "rolling_24_7": is_rolling_24_7,
                            "language": "ta" if is_rolling_24_7 else payload.get("language", "en"),
                            "limit": payload.get("limit"),
                            "schedule": schedule,
                        },
                        dry_run=dry_run,
                    )
                    if nxt.get("job_id"):
                        chained_jobs.append(nxt["job_id"])
                elif job["job_type"] == "verify_and_rank":
                    selected_count = int((outcome.get("result") or {}).get("selected_count") or 0)
                    if selected_count > 0:
                        try:
                            prep_res = client.prepare_daily_reels(
                                dry_run=dry_run,
                                workspace_ids=[job["workspace_id"]] if job.get("workspace_id") else None,
                            )
                            print(
                                f"Daily Reel batch prep (dry_run={prep_res.get('dry_run')}, "
                                f"prepared={prep_res.get('total_prepared', 0)})."
                            )
                            if int(prep_res.get("total_prepared") or 0) > 0:
                                chained_jobs.append(f"daily_reels:{prep_res.get('total_prepared')}")
                        except Exception as prep_exc:
                            print(f"Daily Reel batch prep skipped: {sanitize_error(prep_exc, client.token)}")
                        # Rolling 24/7 workspaces route exclusively through the 3 designated Tamil cycle slots
                        # (1 Reel + 2 Images). Never enqueue legacy bulk image, carousel, or English video chains.
                        if not is_rolling_24_7 and payload.get("chain_legacy_media", True):
                            nxt = client.enqueue_downstream_job(
                                job_id,
                                "render_image",
                                {
                                    "dry_run": dry_run,
                                    "chain_carousel": True,
                                    "chain_video": True,
                                    "language": payload.get("language", "en"),
                                    "limit": payload.get("limit"),
                                    "schedule": schedule,
                                },
                                dry_run=dry_run,
                            )
                            if nxt.get("job_id"):
                                chained_jobs.append(nxt["job_id"])
                        else:
                            print("Rolling 24/7 mode active: skipping legacy bulk image/carousel/video chain.")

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
            err = sanitize_error(exc, client.token)
            print(f"News job {job_id} failed: {err}")
            client.complete(job_id, succeeded=False, error=err)


if __name__ == "__main__":
    main()
