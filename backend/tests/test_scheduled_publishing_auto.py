"""
Mocked test suite for automatic scheduled Instagram publishing in NewsPilot AI.

Covers:
  - Scheduled job materialization on POST /api/v1/publishing/schedule/ and sync_due_scheduled_publish_jobs()
  - Future post protection (UTC comparison; never claimed or published early)
  - Overdue due post publishing in AUTOMATIC mode with UTC + Asia/Kolkata (IST) audit output
  - Non-mutating dry-run queue inspection (never claims, increments attempts, or completes live jobs)
  - Scheduled gate enforcement (ENABLE_SCHEDULED_LIVE_PUBLISHING + ALLOW_LIVE_PUBLISHING + DRY_RUN=false)
  - Duplicate prevention (single pub:{scheduled_id} job and idempotent PublishedPost return)
  - Missing news image, invalid asset_type, unresolved image rights, and sensitive article blocking
  - Failed publishing error sanitization (no leaked access tokens)
  - Timeout reconciliation without blind republishing
  - Worker MAX_PUBLISH_PER_RUN=2 cap and UTC/IST structured logs

Zero real network calls or live Instagram publishing occur in this test suite.
"""
from __future__ import annotations

import sys
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.automation.services import claim_next_job
from apps.instagram.client import InstagramAPIError, execute_scheduled_publish
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.models import ContentDraft, PublishedPost, ScheduledPost
from apps.publishing.scheduler import (
    ensure_publish_job_for_scheduled_post,
    format_ist,
    inspect_publish_queue,
    is_scheduled_live_env_allowed,
    sync_due_scheduled_publish_jobs,
)
from apps.workspaces.models import Workspace, WorkspaceMember
from workers.publishing_worker import run_worker


def _make_response(status_code: int = 200, json_body: dict | None = None, headers: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {"Content-Type": "video/mp4", "Content-Length": "2048000"}
    resp.is_redirect = status_code in {301, 302, 303, 307, 308}
    resp.content = b"{}" if json_body is not None else b""
    resp.text = str(json_body) if json_body is not None else ""
    resp.json.return_value = json_body if json_body is not None else {}
    resp.close.return_value = None
    return resp


def _make_fixture(
    *,
    automation_mode: str = Workspace.AutomationMode.AUTOMATIC,
    due_offset_minutes: int = -5,
    approved: bool = True,
    post_type: str = ContentDraft.PostType.REEL,
    asset_type: str | None = None,
    license_name: str = "CC BY 4.0",
    article_image_url: str | None = "https://res.cloudinary.com/demo/image/upload/v1/news.jpg",
    article_license: str = "CC BY 4.0 - Editorial Licensed",
    is_sensitive: bool = False,
    verification_status: str = NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
    raw_token: str = "EAABsbCS1iHgBA999888777TESTSYSTEMUSERTOKEN123456",
):
    user = User.objects.create_user(
        email=f"sched-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    workspace = Workspace.objects.create(
        name=f"Auto Desk {uuid.uuid4().hex[:6]}",
        owner=user,
        automation_mode=automation_mode,
        automation_paused=False,
    )
    WorkspaceMember.objects.create(workspace=workspace, user=user, role="owner")

    account = InstagramAccount.objects.create(
        workspace=workspace,
        username="news.isma",
        ig_user_id="17841400000000009",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
        token_expires_at=None,
    )
    account.set_access_token(raw_token)
    account.save(update_fields=["encrypted_access_token", "updated_at"])

    resolved_asset_type = asset_type or (
        MediaAsset.AssetType.VIDEO if post_type == ContentDraft.PostType.REEL else MediaAsset.AssetType.IMAGE
    )
    asset = MediaAsset.objects.create(
        workspace=workspace,
        title="Scheduled Broadcast Media",
        asset_type=resolved_asset_type,
        url="https://res.cloudinary.com/demo/video/upload/v1/reel_auto.mp4",
        storage_provider="cloudinary",
        mime_type="video/mp4" if resolved_asset_type == MediaAsset.AssetType.VIDEO else "image/jpeg",
        license_name=license_name,
    )
    draft = ContentDraft.objects.create(
        workspace=workspace,
        title="Auto Scheduled Tamil Reel",
        post_type=post_type,
        language="ta",
        caption="Breaking update from ISMA NEWS",
        hashtags=["#ISMANews", "#TamilNews"],
        status=ContentDraft.Status.APPROVED if approved else ContentDraft.Status.SCHEDULED,
        approved_by=user if approved else None,
        approved_at=timezone.now() if approved else None,
    )
    draft.media_assets.add(asset)

    article = None
    if article_image_url is not None:
        article = NewsArticle.objects.create(
            workspace=workspace,
            title="Verified News Headline",
            canonical_url=f"https://example.com/news/{uuid.uuid4().hex}",
            content_hash=uuid.uuid4().hex,
            publisher_name="Example News",
            excerpt="Verified summary text.",
            category="India",
            language="ta",
            published_at=timezone.now() - timedelta(hours=1),
            image_url=article_image_url,
            image_license=article_license,
            verification_status=verification_status,
            is_sensitive=is_sensitive,
        )
        draft.articles.add(article)

    scheduled = ScheduledPost.objects.create(
        workspace=workspace,
        draft=draft,
        instagram_account=account,
        scheduled_for=timezone.now() + timedelta(minutes=due_offset_minutes),
        idempotency_key=f"auto-idem-{uuid.uuid4().hex}",
        status=ContentDraft.Status.SCHEDULED,
    )
    return {
        "user": user,
        "workspace": workspace,
        "account": account,
        "asset": asset,
        "draft": draft,
        "article": article,
        "scheduled": scheduled,
        "raw_token": raw_token,
    }


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, ENABLE_SCHEDULED_LIVE_PUBLISHING=False)
def test_scheduled_live_env_gate_requires_all_three_flags():
    assert is_scheduled_live_env_allowed() is False
    with override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, ENABLE_SCHEDULED_LIVE_PUBLISHING=True):
        assert is_scheduled_live_env_allowed() is True
    with override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=True, ENABLE_SCHEDULED_LIVE_PUBLISHING=True):
        assert is_scheduled_live_env_allowed() is False


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, ENABLE_SCHEDULED_LIVE_PUBLISHING=True)
@pytest.mark.django_db
def test_schedule_api_and_sync_materialize_job_and_keep_future_post_locked():
    fx = _make_fixture(due_offset_minutes=60)
    fx["scheduled"].delete()
    fx["draft"].status = ContentDraft.Status.APPROVED
    fx["draft"].save(update_fields=["status", "updated_at"])

    api = APIClient()
    api.force_authenticate(user=fx["user"])
    future_iso = (timezone.now() + timedelta(minutes=60)).isoformat()

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        res = api.post(
            "/api/v1/publishing/schedule/",
            {
                "draft": str(fx["draft"].id),
                "instagram_account": str(fx["account"].id),
                "scheduled_for": future_iso,
            },
            format="json",
            HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
        )
    assert res.status_code == 201, res.data
    sched = ScheduledPost.objects.get(id=res.data["id"])
    job = AutomationJob.objects.get(idempotency_key=f"pub:{sched.id}")
    assert job.payload["dry_run"] is True
    assert job.payload["live_publish_authorized"] is False

    # Future post must NOT be claimed before scheduled_for (UTC)
    assert claim_next_job(worker_id="w-future", job_types=["publish_post"], scheduled_post_id=str(sched.id)) is None

    # Forcing execute_scheduled_publish before scheduled_for must raise not_due
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        with pytest.raises(InstagramAPIError) as exc:
            execute_scheduled_publish(
                sched,
                dry_run=False,
                live_publish_authorized=True,
                check_schedule_time=True,
            )
    assert exc.value.error_class == "not_due"


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, ENABLE_SCHEDULED_LIVE_PUBLISHING=True)
@pytest.mark.django_db
def test_overdue_post_promotes_and_publishes_once_without_duplicates():
    fx = _make_fixture(due_offset_minutes=-10)
    sched = fx["scheduled"]

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        # Running sync twice must create exactly one idempotent pub:{scheduled.id} job
        first_stats = sync_due_scheduled_publish_jobs(only_scheduled_id=str(sched.id))
        second_stats = sync_due_scheduled_publish_jobs(only_scheduled_id=str(sched.id))

    assert first_stats["jobs_created"] == 1
    assert first_stats["jobs_live_ready"] == 1
    assert second_stats["jobs_created"] == 0
    assert AutomationJob.objects.filter(idempotency_key=f"pub:{sched.id}").count() == 1

    job = AutomationJob.objects.get(idempotency_key=f"pub:{sched.id}")
    assert job.payload["dry_run"] is False
    assert job.payload["live_publish_authorized"] is True

    ig_user_id = fx["account"].ig_user_id
    graph_calls: list[tuple[str, str]] = []

    def _fake_graph_request(method: str, url: str, **kwargs):
        path = urlsplit(url).path.rstrip("/")
        m = method.upper()
        graph_calls.append((m, path))
        if m == "GET" and path.endswith(f"/{ig_user_id}/content_publishing_limit"):
            return _make_response(
                200,
                {"data": [{"quota_usage": 2, "config": {"quota_total": 50, "quota_duration": 86400}}]},
            )
        if m == "POST" and path.endswith(f"/{ig_user_id}/media"):
            return _make_response(200, {"id": "container_auto_1"})
        if m == "GET" and path.endswith("/container_auto_1"):
            return _make_response(200, {"status_code": "FINISHED"})
        if m == "POST" and path.endswith(f"/{ig_user_id}/media_publish"):
            return _make_response(200, {"id": "ig_media_auto_1"})
        if m == "GET" and path.endswith("/ig_media_auto_1"):
            return _make_response(200, {"permalink": "https://www.instagram.com/reel/AUTO1/"})
        raise AssertionError(f"Unexpected Graph API request in test: {m} {url}")

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=_make_response(200)), \
         patch("apps.instagram.client.requests.request", side_effect=_fake_graph_request):
        pub1 = execute_scheduled_publish(
            sched,
            worker_id="w-live-1",
            dry_run=False,
            live_publish_authorized=True,
            check_schedule_time=True,
        )
        # Second call returns existing PublishedPost without issuing extra Graph API calls
        pub2 = execute_scheduled_publish(
            sched,
            worker_id="w-live-2",
            dry_run=False,
            live_publish_authorized=True,
            check_schedule_time=True,
        )

    assert pub1.id == pub2.id
    assert pub1.permalink == "https://www.instagram.com/reel/AUTO1/"
    assert PublishedPost.objects.filter(draft=fx["draft"]).count() == 1
    assert AutomationJob.objects.filter(idempotency_key=f"pub:{sched.id}").count() == 1
    assert sum(1 for m, p in graph_calls if m == "GET" and p.endswith(f"/{ig_user_id}/content_publishing_limit")) == 1
    assert sum(1 for m, p in graph_calls if m == "POST" and p.endswith(f"/{ig_user_id}/media")) == 1
    assert sum(1 for m, p in graph_calls if m == "GET" and p.endswith("/container_auto_1")) == 1
    assert sum(1 for m, p in graph_calls if m == "POST" and p.endswith(f"/{ig_user_id}/media_publish")) == 1
    assert sum(1 for m, p in graph_calls if m == "GET" and p.endswith("/ig_media_auto_1")) == 1
    assert "IST" in format_ist(sched.scheduled_for)


@override_settings(
    DRY_RUN=True,
    ALLOW_LIVE_PUBLISHING=False,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=False,
    WORKER_SERVICE_TOKEN="test-worker-secret-token-abc123",
)
@pytest.mark.django_db
def test_dry_run_inspection_endpoint_is_read_only_and_redacts_tokens():
    fx = _make_fixture(due_offset_minutes=-5)
    job = AutomationJob.objects.create(
        workspace=fx["workspace"],
        job_type=AutomationJob.JobType.PUBLISH_POST,
        payload={
            "scheduled_post_id": str(fx["scheduled"].id),
            "dry_run": False,
            "live_publish_authorized": True,
        },
        idempotency_key=f"pub:{fx['scheduled'].id}",
        status=AutomationJob.Status.QUEUED,
        run_after=timezone.now() - timedelta(minutes=5),
    )

    api = APIClient()
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        res = api.get(
            "/api/v1/automation/internal/publish-queue/",
            HTTP_AUTHORIZATION="Bearer test-worker-secret-token-abc123",
        )
    assert res.status_code == 200
    assert res.data["env_dry_run"] is True
    assert res.data["scheduled_live_ready"] is False
    assert fx["raw_token"] not in str(res.data)
    assert any(item["scheduled_post_id"] == str(fx["scheduled"].id) for item in res.data["items"])

    # Real queued job MUST remain untouched (never leased, attempts still 0)
    job.refresh_from_db()
    assert job.status == AutomationJob.Status.QUEUED
    assert job.attempts == 0


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, ENABLE_SCHEDULED_LIVE_PUBLISHING=True)
@pytest.mark.django_db
def test_missing_image_wrong_asset_type_rights_pending_and_sensitive_block_auto_publish():
    # 1. Missing article image
    fx_missing_img = _make_fixture(article_image_url="")
    # 2. Image asset attached to Reel post_type
    fx_wrong_type = _make_fixture(post_type=ContentDraft.PostType.REEL, asset_type=MediaAsset.AssetType.IMAGE)
    # 3. Unresolved rights_pending on MediaAsset
    fx_rights = _make_fixture(license_name="rights_pending editorial photo")
    # 4. Sensitive article without explicit approval
    fx_sens = _make_fixture(is_sensitive=True, approved=False)

    for label, fx in (
        ("missing_image", fx_missing_img),
        ("wrong_asset_type", fx_wrong_type),
        ("rights_pending", fx_rights),
        ("sensitive", fx_sens),
    ):
        with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
            job, _, blockers = ensure_publish_job_for_scheduled_post(fx["scheduled"])
        assert job is not None, label
        assert blockers, f"Expected blocker for {label}"
        assert job.payload["dry_run"] is True, f"{label} must not promote dry_run=False"
        assert job.payload["live_publish_authorized"] is False, f"{label} must not authorize live publish"


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, ENABLE_SCHEDULED_LIVE_PUBLISHING=True)
@pytest.mark.django_db
def test_failed_publish_sanitizes_token_and_reconciliation_prevents_blind_republish():
    fx = _make_fixture(due_offset_minutes=-2)
    sched = fx["scheduled"]

    # Case A: permanent Meta 400 error redacts token
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=_make_response(200)), \
         patch(
             "apps.instagram.client.requests.request",
             return_value=_make_response(
                 400,
                 {"error": {"message": f"Invalid media for token {fx['raw_token']}", "code": 100}},
             ),
         ):
        with pytest.raises(InstagramAPIError) as exc:
            execute_scheduled_publish(
                sched,
                worker_id="w-fail",
                dry_run=False,
                live_publish_authorized=True,
                check_schedule_time=True,
            )
    assert fx["raw_token"] not in str(exc.value)

    # Case B: uncertain timeout marks reconciliation_required; subsequent publish refuses blind retry
    sched.status = ContentDraft.Status.SCHEDULED
    sched.ig_container_id = "container_reconcile_9"
    sched.reconciliation_required = True
    sched.save(update_fields=["status", "ig_container_id", "reconciliation_required", "updated_at"])

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.request") as mock_req:
        mock_req.return_value = _make_response(200, {"data": []})
        with pytest.raises(InstagramAPIError) as rec_exc:
            execute_scheduled_publish(
                sched,
                worker_id="w-rec",
                dry_run=False,
                live_publish_authorized=True,
                check_schedule_time=True,
            )
    assert rec_exc.value.error_class == "reconciliation_required"


def test_worker_schedule_gate_and_max_publish_per_run_default_2(capsys):
    class FakeClient:
        def __init__(self, jobs):
            self.token = "WORKER_SECRET_NO_LEAK_777"
            self.jobs = list(jobs)
            self.inspected = 0
            self.claimed = []
            self.executed = []
            self.completed = []

        def wake_backend(self):
            pass

        def inspect_publish_queue(self, scheduled_post_id=None, limit=50):
            self.inspected += 1
            return {
                "checked_at": "2026-12-26T07:00:00+00:00",
                "counts": {"total": len(self.jobs), "due": len(self.jobs)},
                "items": [
                    {
                        "scheduled_post_id": (j.get("payload") or {}).get("scheduled_post_id"),
                        "status": "scheduled",
                        "due": True,
                        "scheduled_for": "2026-12-26T06:55:00+00:00",
                        "skip_reason": "",
                        "permalink": "",
                    }
                    for j in self.jobs
                ],
            }

        def claim_job(self, job_types, scheduled_post_id=None):
            self.claimed.append((list(job_types), scheduled_post_id))
            return self.jobs.pop(0) if self.jobs else None

        def heartbeat(self, job_id, progress_percent=None, status_label=None):
            pass

        def execute_job(self, job_id):
            self.executed.append(job_id)
            return {
                "succeeded": True,
                "result": {
                    "scheduled_for": "2026-12-26T06:55:00+00:00",
                    "published_at": "2026-12-26T07:00:05+00:00",
                    "permalink": f"https://www.instagram.com/reel/{job_id}/",
                },
            }

        def complete(self, job_id, succeeded, result=None, error=""):
            self.completed.append((job_id, succeeded, result, error))

    # 1. Scheduled event without ENABLE_SCHEDULED_LIVE_PUBLISHING=true must block & NOT mutate queue
    c_gate = FakeClient([{"id": "j1", "payload": {"scheduled_post_id": "s1", "dry_run": False, "live_publish_authorized": True}}])
    s_gate = run_worker(
        client=c_gate,
        environ={
            "PUBLISH_EVENT_SOURCE": "schedule",
            "DRY_RUN": "false",
            "ALLOW_LIVE_PUBLISHING": "true",
        },
    )
    assert s_gate["blocked"] == 1
    assert c_gate.inspected == 1
    assert c_gate.claimed == []
    assert c_gate.completed == []
    assert c_gate.executed == []

    # 2. All gates enabled caps execution at default MAX_PUBLISH_PER_RUN=2 and logs IST + permalink safely
    c_cap = FakeClient([
        {"id": "j1", "payload": {"scheduled_post_id": "s1", "dry_run": False, "live_publish_authorized": True}},
        {"id": "j2", "payload": {"scheduled_post_id": "s2", "dry_run": False, "live_publish_authorized": True}},
        {"id": "j3", "payload": {"scheduled_post_id": "s3", "dry_run": False, "live_publish_authorized": True}},
    ])
    s_cap = run_worker(
        client=c_cap,
        environ={
            "PUBLISH_EVENT_SOURCE": "schedule",
            "DRY_RUN": "false",
            "ALLOW_LIVE_PUBLISHING": "true",
            "ENABLE_SCHEDULED_LIVE_PUBLISHING": "true",
        },
    )
    out = capsys.readouterr().out
    assert s_cap["published"] == 2
    assert c_cap.executed == ["j1", "j2"]
    assert "IST" in out
    assert "https://www.instagram.com/reel/j1/" in out
    assert "WORKER_SECRET_NO_LEAK_777" not in out
