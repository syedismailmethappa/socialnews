"""
Regression tests for automatic daily news pipeline triggering:
- Internal endpoint auth via IsInternalWorker + WORKER_SERVICE_TOKEN
- Shared transactional job creation logic reused by manual & scheduled triggers
- Workspace eligibility (AUTOMATION_ENABLED, paused, manual mode, enabled sources, allowlist)
- IST schedule slot idempotency (6:00 AM IST / 6:00 PM IST), delayed runs & duplicate prevention
- Environment DRY_RUN and scheduled live publishing safeguards cannot be overridden by payloads
- news_worker triggers daily pipeline, chains collect_news -> verify_and_rank -> render_image,
  and enforces fail-closed DRY_RUN.

Run in Django test environment with isolated test DB:
  pytest backend/tests/test_daily_news_auto_trigger.py -v
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone as dt_timezone
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.automation.services import resolve_ist_schedule_slot, trigger_scheduled_daily_pipelines
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace, WorkspaceMember

WORKER_TOKEN = "test-worker-token-daily-trigger"


def _make_workspace(
    name: str,
    *,
    automation_mode: str = Workspace.AutomationMode.AUTOMATIC,
    automation_paused: bool = False,
    with_enabled_source: bool = True,
    daily_news_limit: int = 8,
    preferred_languages: list[str] | None = None,
) -> tuple[User, Workspace]:
    owner = User.objects.create_user(
        email=f"daily-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name=name,
        owner=owner,
        automation_mode=automation_mode,
        automation_paused=automation_paused,
        daily_news_limit=daily_news_limit,
        preferred_languages=preferred_languages or ["ta"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    if with_enabled_source:
        NewsSource.objects.create(
            workspace=ws,
            name=f"{name} RSS",
            url=f"https://example.org/{uuid.uuid4().hex[:8]}/rss.xml",
            source_type=NewsSource.SourceType.RSS,
            enabled=True,
            language=(preferred_languages or ["ta"])[0],
        )
    return owner, ws


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN, AUTOMATION_ENABLED=True, DRY_RUN=True)
def test_internal_daily_trigger_requires_valid_worker_token():
    client = APIClient()

    # Missing token
    r_missing = client.post("/api/v1/automation/internal/daily-cycle/", {}, format="json")
    assert r_missing.status_code in (401, 403)

    # Wrong token
    r_wrong = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {},
        format="json",
        HTTP_AUTHORIZATION="Bearer wrong-token",
    )
    assert r_wrong.status_code in (401, 403)

    # Empty configured server token denies all
    with override_settings(WORKER_SERVICE_TOKEN=""):
        r_empty = client.post(
            "/api/v1/automation/internal/daily-cycle/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
        )
        assert r_empty.status_code in (401, 403)

    # Valid token succeeds
    r_ok = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {"dry_run": True, "trigger_source": "schedule"},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert r_ok.status_code == 200, r_ok.data
    assert r_ok.data["automation_enabled"] is True


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=False,
    DRY_RUN=True,
)
def test_disabled_automation_creates_no_jobs():
    _make_workspace("Eligible WS")
    client = APIClient()
    resp = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {"dry_run": False, "trigger_source": "schedule"},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert resp.status_code == 200, resp.data
    assert resp.data["automation_enabled"] is False
    assert resp.data["triggered"] is False
    assert resp.data["created_count"] == 0
    assert resp.data["dry_run"] is True
    assert AutomationJob.objects.count() == 0


@pytest.mark.django_db
@override_settings(
    WORKER_SERVICE_TOKEN=WORKER_TOKEN,
    AUTOMATION_ENABLED=True,
    DRY_RUN=True,
    ALLOW_LIVE_PUBLISHING=False,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=False,
    DAILY_NEWS_LIMIT=6,
    MAX_IMAGES_DAILY=15,
)
def test_scheduled_trigger_filters_workspaces_and_enforces_dry_run_and_limits():
    _, ws_auto = _make_workspace("Active Auto WS", automation_mode=Workspace.AutomationMode.AUTOMATIC, daily_news_limit=10)
    _, ws_approval = _make_workspace("Active Approval WS", automation_mode=Workspace.AutomationMode.APPROVAL, daily_news_limit=4)
    _, ws_paused = _make_workspace("Paused WS", automation_paused=True)
    _, ws_manual = _make_workspace("Manual WS", automation_mode=Workspace.AutomationMode.MANUAL)
    _, ws_no_src = _make_workspace("No Source WS", with_enabled_source=False)

    client = APIClient()
    resp = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {"dry_run": False, "trigger_source": "schedule"},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert resp.status_code == 202, resp.data
    assert resp.data["created_count"] == 2
    assert resp.data["existing_count"] == 0
    assert resp.data["skipped_count"] == 3
    # Environment DRY_RUN=True cannot be overridden by dry_run=False payload
    assert resp.data["dry_run"] is True

    reasons = {row["workspace_id"]: row["reason"] for row in resp.data["skipped"]}
    assert reasons[str(ws_paused.id)] == "workspace_paused"
    assert reasons[str(ws_manual.id)] == "automation_mode_manual"
    assert reasons[str(ws_no_src.id)] == "no_enabled_news_sources"

    auto_job = AutomationJob.objects.get(workspace=ws_auto)
    assert auto_job.job_type == AutomationJob.JobType.COLLECT_NEWS
    assert auto_job.payload["chain_pipeline"] is True
    assert auto_job.payload["dry_run"] is True
    assert auto_job.payload["schedule"] is False
    # Capped by DAILY_NEWS_LIMIT=6 even though workspace requested 10
    assert auto_job.payload["limit"] == 6

    approval_job = AutomationJob.objects.get(workspace=ws_approval)
    assert approval_job.payload["limit"] == 4
    assert approval_job.payload["dry_run"] is True
    assert approval_job.payload["schedule"] is False

    # Allowlist strictly restricts to specified workspace IDs
    allow_resp = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {"dry_run": True, "trigger_source": "schedule", "workspace_ids": []},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {WORKER_TOKEN}",
    )
    assert allow_resp.status_code == 200
    assert allow_resp.data["created_count"] == 0
    assert allow_resp.data["existing_count"] == 0


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    DRY_RUN=True,
    ALLOW_LIVE_PUBLISHING=False,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=False,
)
def test_ist_schedule_slot_idempotency_and_delayed_runs():
    _, ws = _make_workspace("IST Slot WS")

    # 6:00 AM IST = 00:30 UTC
    t_6am_on_time = datetime(2026, 12, 27, 0, 30, 0, tzinfo=dt_timezone.utc)
    t_6am_delayed = datetime(2026, 12, 27, 3, 12, 0, tzinfo=dt_timezone.utc)  # 08:42 IST
    # 6:00 PM IST = 12:30 UTC
    t_6pm_on_time = datetime(2026, 12, 27, 12, 30, 0, tzinfo=dt_timezone.utc)
    t_6pm_delayed_next_day = datetime(2026, 12, 27, 19, 45, 0, tzinfo=dt_timezone.utc)  # 01:15 IST on Dec 28

    assert resolve_ist_schedule_slot(t_6am_on_time)["slot_key"] == "2026-12-27-0600_ist"
    assert resolve_ist_schedule_slot(t_6am_delayed)["slot_key"] == "2026-12-27-0600_ist"
    assert resolve_ist_schedule_slot(t_6pm_on_time)["slot_key"] == "2026-12-27-1800_ist"
    assert resolve_ist_schedule_slot(t_6pm_delayed_next_day)["slot_key"] == "2026-12-27-1800_ist"

    # First 6:00 AM IST trigger creates job
    r1 = trigger_scheduled_daily_pipelines(requested_dry_run=True, trigger_source="schedule", now=t_6am_on_time)
    assert r1["created_count"] == 1
    assert r1["existing_count"] == 0

    # Delayed 08:42 IST retry with different dry_run value MUST reuse the same slot job
    r2 = trigger_scheduled_daily_pipelines(requested_dry_run=False, trigger_source="schedule", now=t_6am_delayed)
    assert r2["created_count"] == 0
    assert r2["existing_count"] == 1
    assert r2["jobs"][0]["job_id"] == r1["jobs"][0]["job_id"]

    # 6:00 PM IST creates a distinct second daily job
    r3 = trigger_scheduled_daily_pipelines(requested_dry_run=True, trigger_source="schedule", now=t_6pm_on_time)
    assert r3["created_count"] == 1
    assert r3["jobs"][0]["job_id"] != r1["jobs"][0]["job_id"]

    # Delayed post-midnight IST retry belongs to the 6:00 PM IST slot and creates no duplicate
    r4 = trigger_scheduled_daily_pipelines(requested_dry_run=True, trigger_source="schedule", now=t_6pm_delayed_next_day)
    assert r4["created_count"] == 0
    assert r4["existing_count"] == 1
    assert r4["jobs"][0]["job_id"] == r3["jobs"][0]["job_id"]

    assert AutomationJob.objects.filter(workspace=ws).count() == 2


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=False,
)
def test_scheduled_live_gate_blocks_schedule_flag_until_explicitly_enabled():
    _, ws_auto = _make_workspace("Auto Gate WS", automation_mode=Workspace.AutomationMode.AUTOMATIC)
    _, ws_approval = _make_workspace("Approval Gate WS", automation_mode=Workspace.AutomationMode.APPROVAL)
    t_slot = datetime(2026, 12, 27, 0, 30, 0, tzinfo=dt_timezone.utc)

    # ENABLE_SCHEDULED_LIVE_PUBLISHING=False forces dry_run=True and schedule=False
    r_blocked = trigger_scheduled_daily_pipelines(requested_dry_run=False, trigger_source="schedule", now=t_slot)
    assert r_blocked["dry_run"] is True
    for row in r_blocked["jobs"]:
        job = AutomationJob.objects.get(id=row["job_id"])
        assert job.payload["dry_run"] is True
        assert job.payload["schedule"] is False

    # Even when ALL live env gates are enabled, APPROVAL workspaces never auto-schedule
    t_pm = datetime(2026, 12, 27, 12, 30, 0, tzinfo=dt_timezone.utc)
    with override_settings(ENABLE_SCHEDULED_LIVE_PUBLISHING=True):
        r_live = trigger_scheduled_daily_pipelines(requested_dry_run=False, trigger_source="schedule", now=t_pm)
        assert r_live["dry_run"] is False
        auto_job = AutomationJob.objects.get(workspace=ws_auto, payload__schedule_slot="2026-12-27-1800_ist")
        approval_job = AutomationJob.objects.get(workspace=ws_approval, payload__schedule_slot="2026-12-27-1800_ist")
        assert auto_job.payload["dry_run"] is False
        assert auto_job.payload["schedule"] is True
        assert approval_job.payload["schedule"] is False


@pytest.mark.django_db
@override_settings(WORKER_SERVICE_TOKEN=WORKER_TOKEN, AUTOMATION_ENABLED=True, DRY_RUN=True)
def test_internal_trigger_validation_rejects_bad_inputs():
    client = APIClient()
    headers = {"HTTP_AUTHORIZATION": f"Bearer {WORKER_TOKEN}"}

    r_bad_ws = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {"workspace_ids": ["not-a-uuid"]},
        format="json",
        **headers,
    )
    assert r_bad_ws.status_code == 400

    r_bad_src = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {"trigger_source": "unknown"},
        format="json",
        **headers,
    )
    assert r_bad_src.status_code == 400

    r_bad_dt = client.post(
        "/api/v1/automation/internal/daily-cycle/",
        {"scheduled_for": "not-a-timestamp"},
        format="json",
        **headers,
    )
    assert r_bad_dt.status_code == 400


@pytest.mark.django_db
@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
def test_manual_daily_trigger_reuses_shared_helper_and_enforces_pause_and_dry_run():
    owner, ws = _make_workspace("Manual Endpoint WS", automation_paused=True)
    client = APIClient()
    client.force_authenticate(user=owner)
    client.credentials(HTTP_X_WORKSPACE_ID=str(ws.id))

    # Paused workspace rejects explicit non-dry-run
    r_paused = client.post("/api/v1/automation/daily-cycle/", {"dry_run": False}, format="json")
    assert r_paused.status_code == 409

    # Dry-run succeeds and enforces backend DRY_RUN
    r_dry = client.post("/api/v1/automation/daily-cycle/", {"dry_run": True}, format="json")
    assert r_dry.status_code == 202, r_dry.data
    assert r_dry.data["dry_run"] is True
    job = AutomationJob.objects.get(id=r_dry.data["job_id"])
    assert job.payload["chain_pipeline"] is True
    assert job.payload["schedule"] is False

    # Resumed workspace still cannot override DRY_RUN=True via request payload
    ws.automation_paused = False
    ws.save(update_fields=["automation_paused"])
    r_override = client.post("/api/v1/automation/daily-cycle/", {"dry_run": False}, format="json")
    assert r_override.status_code in (200, 202)
    assert r_override.data["dry_run"] is True


def test_news_worker_triggers_daily_pipeline_and_enforces_env_dry_run(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from workers import news_worker

    monkeypatch.setenv("TRIGGER_DAILY_PIPELINE", "true")
    monkeypatch.setenv("TRIGGER_SOURCE", "schedule")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.delenv("AUTOMATION_WORKSPACE_IDS", raising=False)
    monkeypatch.setattr("sys.argv", ["news_worker.py"])

    fake_client = MagicMock()
    fake_client.token = "secret-token"
    fake_client.trigger_daily_pipeline.return_value = {
        "automation_enabled": True,
        "dry_run": True,
        "created_count": 1,
        "existing_count": 0,
        "skipped_count": 0,
        "slot": {"slot_ist": "2026-12-27 06:00:00 IST"},
    }
    # Simulate collect_news -> verify_and_rank -> done with malicious payload trying dry_run=False
    fake_client.claim_job.side_effect = [
        {
            "id": "job-collect",
            "job_type": "collect_news",
            "payload": {"chain_pipeline": True, "dry_run": False, "schedule": True, "language": "ta", "limit": 5},
        },
        {
            "id": "job-verify",
            "job_type": "verify_and_rank",
            "payload": {"chain_pipeline": True, "dry_run": False, "schedule": True, "language": "ta", "limit": 5},
        },
        None,
    ]
    fake_client.execute_job.side_effect = [
        {"succeeded": True, "result": {"collected": 4}},
        {"succeeded": True, "result": {"selected_count": 3}},
    ]
    fake_client.enqueue_downstream_job.side_effect = [
        {"job_id": "job-verify"},
        {"job_id": "job-image"},
    ]

    with patch.object(news_worker, "WorkerClient", return_value=fake_client):
        news_worker.main()

    fake_client.trigger_daily_pipeline.assert_called_once_with(
        dry_run=True,
        trigger_source="schedule",
        workspace_ids=None,
        scheduled_for=None,
    )
    # Chain preserved: collect_news -> verify_and_rank -> render_image (with carousel+video flags)
    assert fake_client.enqueue_downstream_job.call_count == 2
    first_call = fake_client.enqueue_downstream_job.call_args_list[0]
    assert first_call.args[1] == "verify_and_rank"
    assert first_call.kwargs["dry_run"] is True
    assert first_call.args[2]["schedule"] is False
    assert first_call.args[2]["limit"] == 5

    second_call = fake_client.enqueue_downstream_job.call_args_list[1]
    assert second_call.args[1] == "render_image"
    assert second_call.kwargs["dry_run"] is True
    assert second_call.args[2]["chain_carousel"] is True
    assert second_call.args[2]["chain_video"] is True
    assert second_call.args[2]["schedule"] is False
