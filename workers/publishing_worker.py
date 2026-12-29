"""Scheduled Instagram publishing worker executed by GitHub Actions or locally on Windows 11."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    from worker_client import WorkerClient, sanitize_error
except ImportError:
    from workers.worker_client import WorkerClient, sanitize_error

try:
    _IST_TZ: dt_timezone | ZoneInfo = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Windows Python environments without tzdata fall back to fixed IST (+05:30).
    _IST_TZ = dt_timezone(timedelta(hours=5, minutes=30), name="IST")

_NON_RETRYABLE_ERROR_CLASSES = {
    "reconciliation_required",
    "auth_gate",
    "expired_token",
    "container_error",
    "dry_run",
    "target_mismatch",
    "not_due",
    "media_validation",
    "daily_cap_reached",
}

DEFAULT_MAX_PUBLISH_PER_RUN = 2


def _env_bool_default_true(env: Mapping[str, str], name: str) -> bool:
    """Fail-safe parser: returns True unless explicitly set to a false literal."""
    raw = str(env.get(name, "true")).strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _env_bool_default_false(env: Mapping[str, str], name: str) -> bool:
    """Fail-safe parser: returns True only when explicitly set to a true literal."""
    raw = str(env.get(name, "false")).strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _format_utc_and_ist(iso_value: str | None) -> str:
    if not iso_value:
        return "n/a"
    raw = str(iso_value).strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_timezone.utc)
        utc_str = parsed.astimezone(dt_timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        ist_str = parsed.astimezone(_IST_TZ).strftime("%Y-%m-%d %H:%M:%S IST")
        return f"{utc_str} ({ist_str})"
    except ValueError:
        return raw


def _now_utc_and_ist() -> str:
    now = datetime.now(dt_timezone.utc)
    return f"{now.strftime('%Y-%m-%d %H:%M:%S UTC')} ({now.astimezone(_IST_TZ).strftime('%Y-%m-%d %H:%M:%S IST')})"


def _log_safe(message: str, secret_token: str) -> None:
    print(sanitize_error(message, secret_token, max_length=2000))


def _inspect_queue_without_mutating(
    active_client: Any,
    *,
    only_scheduled_id: str | None,
    secret_token: str,
    mode_label: str,
    gate_reason: str,
    stats: dict[str, int],
) -> dict[str, int]:
    """
    Strictly read-only queue inspection used whenever live publishing is disabled or gated.
    Never calls claim_job(), execute_job(), or complete(), so real queued live jobs remain untouched.
    """
    _log_safe(
        f"[{mode_label}] {_now_utc_and_ist()} | Non-mutating queue inspection active. Reason: {gate_reason}",
        secret_token,
    )
    try:
        report = active_client.inspect_publish_queue(scheduled_post_id=only_scheduled_id, limit=50)
    except Exception as exc:
        _log_safe(f"[{mode_label}] Queue inspection failed: {exc}", secret_token)
        stats["failed"] += 1
        return stats

    items = list(report.get("items") or [])
    counts = dict(report.get("counts") or {})
    stats["inspected"] = len(items)
    _log_safe(
        f"[{mode_label}] Checked at {_format_utc_and_ist(report.get('checked_at'))} | "
        f"total={counts.get('total', len(items))} due={counts.get('due', 'n/a')} "
        f"future={counts.get('future', 'n/a')} content_ready={counts.get('content_ready', 'n/a')}",
        secret_token,
    )
    if not items:
        _log_safe(f"[{mode_label}] No scheduled publishing posts found in queue.", secret_token)
        return stats

    for item in items:
        sid = str(item.get("scheduled_post_id") or item.get("id") or "unknown")
        is_due = bool(item.get("due", True))
        status_label = str(item.get("status") or "scheduled")
        sched_fmt = _format_utc_and_ist(item.get("scheduled_for"))
        skip_reason = str(item.get("skip_reason") or gate_reason)
        permalink = str(item.get("permalink") or "")
        if is_due:
            if mode_label == "DRY_RUN":
                stats["skipped_dry_run"] += 1
            else:
                stats["blocked"] += 1
        _log_safe(
            f"[{mode_label}] scheduled_post_id={sid} | status={status_label} | due={is_due} | "
            f"scheduled_for={sched_fmt} | actual_published_at=n/a | "
            f"skip_reason={skip_reason} | permalink={permalink or 'n/a'}",
            secret_token,
        )
    return stats


def run_worker(client: Any | None = None, environ: Mapping[str, str] | None = None) -> dict[str, int]:
    env = environ if environ is not None else os.environ
    env_dry_run = _env_bool_default_true(env, "DRY_RUN")
    env_allow_live = _env_bool_default_false(env, "ALLOW_LIVE_PUBLISHING")
    env_allow_scheduled_live = _env_bool_default_false(env, "ENABLE_SCHEDULED_LIVE_PUBLISHING")
    event_source = str(env.get("PUBLISH_EVENT_SOURCE", "")).strip().lower()
    only_scheduled_id = str(env.get("PUBLISH_ONLY_SCHEDULED_ID", "")).strip() or None

    raw_max = str(env.get("MAX_PUBLISH_PER_RUN", "")).strip()
    try:
        max_publish = max(1, int(raw_max)) if raw_max else (1 if only_scheduled_id else DEFAULT_MAX_PUBLISH_PER_RUN)
    except ValueError:
        max_publish = 1 if only_scheduled_id else DEFAULT_MAX_PUBLISH_PER_RUN
    if only_scheduled_id:
        max_publish = 1

    active_client = client if client is not None else WorkerClient()
    secret_token = str(getattr(active_client, "token", "") or "")
    active_client.wake_backend()

    stats = {
        "processed": 0,
        "inspected": 0,
        "skipped_dry_run": 0,
        "published": 0,
        "blocked": 0,
        "failed": 0,
    }

    # Gate 1: Environment DRY_RUN=true can never be overridden and must never consume/complete live jobs.
    if env_dry_run:
        return _inspect_queue_without_mutating(
            active_client,
            only_scheduled_id=only_scheduled_id,
            secret_token=secret_token,
            mode_label="DRY_RUN",
            gate_reason="Environment DRY_RUN is enabled; live publish disabled and queued jobs left untouched.",
            stats=stats,
        )

    # Gate 2: Scheduled runs (native or external Cloudflare trigger) explicitly require ENABLE_SCHEDULED_LIVE_PUBLISHING=true.
    if event_source in {"schedule", "external_schedule"} and not env_allow_scheduled_live:
        return _inspect_queue_without_mutating(
            active_client,
            only_scheduled_id=only_scheduled_id,
            secret_token=secret_token,
            mode_label="BLOCKED",
            gate_reason="Scheduled live publishing blocked: ENABLE_SCHEDULED_LIVE_PUBLISHING=true is not set.",
            stats=stats,
        )

    # Gate 3: Both Django and worker environments require ALLOW_LIVE_PUBLISHING=true.
    if not env_allow_live:
        return _inspect_queue_without_mutating(
            active_client,
            only_scheduled_id=only_scheduled_id,
            secret_token=secret_token,
            mode_label="BLOCKED",
            gate_reason="Live publishing blocked: ALLOW_LIVE_PUBLISHING=true is required in worker environment.",
            stats=stats,
        )

    _log_safe(
        f"[LIVE] {_now_utc_and_ist()} | event_source={event_source or 'manual'} | "
        f"max_publish_per_run={max_publish} | target_scheduled_id={only_scheduled_id or 'all_due'}",
        secret_token,
    )

    while True:
        job = active_client.claim_job(["publish_post"], scheduled_post_id=only_scheduled_id)
        if not job:
            _log_safe(f"[LIVE] {_now_utc_and_ist()} | No due publishing jobs ready.", secret_token)
            break

        stats["processed"] += 1
        job_id = job["id"]
        payload = job.get("payload") or {}
        job_sched_id = str(payload.get("scheduled_post_id") or "").strip()
        sched_iso = job.get("scheduled_for") or payload.get("scheduled_for")
        sched_fmt = _format_utc_and_ist(sched_iso)

        if only_scheduled_id and job_sched_id != only_scheduled_id:
            msg = "Claimed job does not match PUBLISH_ONLY_SCHEDULED_ID; refusing to execute."
            active_client.complete(
                job_id,
                succeeded=False,
                result={"error_class": "target_mismatch", "no_retry": True},
                error=msg,
            )
            stats["blocked"] += 1
            _log_safe(
                f"[BLOCKED] job_id={job_id} | scheduled_post_id={job_sched_id or 'unknown'} | "
                f"scheduled_for={sched_fmt} | actual_published_at=n/a | status=blocked | "
                f"skip_reason={msg} | permalink=n/a",
                secret_token,
            )
            break

        try:
            active_client.heartbeat(job_id, progress_percent=10, status_label="checking_publish_gate")
            if payload.get("dry_run") is not False:
                reason = "Job payload dry_run is not explicitly false; live publish skipped without completing as published."
                active_client.complete(
                    job_id,
                    succeeded=False,
                    result={"dry_run": True, "skipped_publish": True, "error_class": "dry_run", "no_retry": True, "reason": reason},
                    error=reason,
                )
                stats["skipped_dry_run"] += 1
                _log_safe(
                    f"[SKIPPED] job_id={job_id} | scheduled_post_id={job_sched_id or 'unknown'} | "
                    f"scheduled_for={sched_fmt} | actual_published_at=n/a | status=skipped_dry_run | "
                    f"skip_reason={reason} | permalink=n/a",
                    secret_token,
                )
            elif payload.get("live_publish_authorized") is not True:
                msg = "Live publishing blocked: job payload is missing live_publish_authorized=true."
                active_client.complete(
                    job_id,
                    succeeded=False,
                    result={"error_class": "auth_gate", "no_retry": True},
                    error=msg,
                )
                stats["blocked"] += 1
                _log_safe(
                    f"[BLOCKED] job_id={job_id} | scheduled_post_id={job_sched_id or 'unknown'} | "
                    f"scheduled_for={sched_fmt} | actual_published_at=n/a | status=blocked | "
                    f"skip_reason={msg} | permalink=n/a",
                    secret_token,
                )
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

                res_sched_fmt = _format_utc_and_ist(result_data.get("scheduled_for") or outcome.get("scheduled_for") or sched_iso)
                pub_fmt = _format_utc_and_ist(result_data.get("published_at")) if succeeded else "n/a"
                permalink = str(result_data.get("permalink") or "")
                reconciled = bool(result_data.get("reconciled", False))
                if succeeded:
                    stats["published"] += 1
                    delay_s = result_data.get("publish_delay_seconds")
                    delay_txt = f"{delay_s}s" if delay_s is not None else "n/a"
                    _log_safe(
                        f"[PUBLISHED] job_id={job_id} | scheduled_post_id={job_sched_id or 'unknown'} | "
                        f"scheduled_for={res_sched_fmt} | actual_published_at={pub_fmt} | "
                        f"delay={delay_txt} | status=published | reconciled={reconciled} | permalink={permalink or 'n/a'}",
                        secret_token,
                    )
                else:
                    stats["failed"] += 1
                    _log_safe(
                        f"[FAILED] job_id={job_id} | scheduled_post_id={job_sched_id or 'unknown'} | "
                        f"scheduled_for={res_sched_fmt} | actual_published_at=n/a | "
                        f"status=failed | error_class={err_class or 'unknown'} | "
                        f"skip_reason={clean_error or 'Publish failed.'} | permalink={permalink or 'n/a'}",
                        secret_token,
                    )
        except Exception as exc:
            clean_exc = sanitize_error(exc, secret_token)
            _log_safe(
                f"[FAILED] job_id={job_id} | scheduled_post_id={job_sched_id or 'unknown'} | "
                f"scheduled_for={sched_fmt} | actual_published_at=n/a | status=failed | "
                f"skip_reason={clean_exc} | permalink=n/a",
                secret_token,
            )
            active_client.complete(job_id, succeeded=False, error=clean_exc)
            stats["failed"] += 1

        live_attempts = stats["published"] + stats["failed"]
        if live_attempts >= max_publish:
            _log_safe(f"[LIVE] Reached MAX_PUBLISH_PER_RUN={max_publish}; stopping run.", secret_token)
            break
        if stats["processed"] >= max_publish * 3 + 5:
            _log_safe(
                f"[LIVE] Reached safety processing ceiling ({stats['processed']}); stopping run.",
                secret_token,
            )
            break

    return stats


def main() -> None:
    run_worker()


if __name__ == "__main__":
    main()
