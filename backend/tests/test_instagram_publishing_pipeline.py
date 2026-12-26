"""
Mocked test suite for the hardened NewsPilot AI Instagram publishing pipeline.

Covers:
  - Un-overridable environment DRY_RUN default and ALLOW_LIVE_PUBLISHING gate
  - Explicit live_publish_authorized requirement in backend and worker
  - Account readiness checks (workspace ownership, status, can_publish, scope, expiration, system user token)
  - Facebook Login (graph.facebook.com) and Instagram Login (graph.instagram.com) with Authorization: Bearer headers
  - Token sanitization across errors, attempts, and worker reports
  - SSRF and Cloudinary HTTPS media URL validation (including redirects)
  - Reel container creation, container ID persistence before publish, and polling all 5 statuses
  - Timeout reconciliation before retrying an uncertain publish request (no blind republish)
  - Duplicate post prevention constraints, atomic locks, and single-Reel targeted worker claiming
  - Editorial approval, workspace pause controls, and sensitive article blocking
  - Publishing worker dry-run, authorization, and single-Reel safety caps
  - Preflight and reconcile API endpoints + cross-workspace isolation

Zero real network calls or live Instagram publishing happen in this test suite.
"""
from __future__ import annotations

import sys
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.automation.services import claim_next_job
from apps.instagram.client import (
    InstagramAPIError,
    InstagramGraphClient,
    execute_scheduled_publish,
    is_dry_run_enforced,
    is_live_publish_env_allowed,
    sanitize_meta_error,
    validate_public_cloudinary_url,
    validate_publish_account,
)
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.models import ContentDraft, PublishedPost, PublishingAttempt, ScheduledPost
from apps.workspaces.models import Workspace, WorkspaceMember
from workers.publishing_worker import run_worker


def _make_response(status_code: int = 200, json_body: dict | None = None, headers: dict | None = None, text: str = "") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {"Content-Type": "video/mp4", "Content-Length": "1048576"}
    resp.is_redirect = status_code in {301, 302, 303, 307, 308}
    resp.content = b"{}" if json_body is not None else (text.encode("utf-8") if text else b"")
    resp.text = text or (str(json_body) if json_body is not None else "")
    resp.json.return_value = json_body if json_body is not None else {}
    resp.close.return_value = None
    return resp


def _create_publish_fixture(
    *,
    login_mode: str = InstagramAccount.LoginMode.FACEBOOK_LOGIN,
    scopes: list[str] | None = None,
    token_expires_at="system_user",
    can_publish: bool = True,
    account_status: str = InstagramAccount.Status.CONNECTED,
    automation_mode: str = Workspace.AutomationMode.APPROVAL,
    automation_paused: bool = False,
    approved: bool = True,
    post_type: str = ContentDraft.PostType.REEL,
    media_url: str = "https://res.cloudinary.com/demo/video/upload/v1/reel_test.mp4",
    raw_token: str = "EAABsbCS1iHgBA1234567890TESTSYSTEMUSERTOKEN99999",
):
    user = User.objects.create_user(
        email=f"editor-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    workspace = Workspace.objects.create(
        name=f"Desk {uuid.uuid4().hex[:6]}",
        owner=user,
        automation_mode=automation_mode,
        automation_paused=automation_paused,
    )
    WorkspaceMember.objects.create(workspace=workspace, user=user, role="owner")

    default_scopes = (
        ["instagram_content_publish", "instagram_basic"]
        if login_mode == InstagramAccount.LoginMode.FACEBOOK_LOGIN
        else ["instagram_business_content_publish", "instagram_business_basic"]
    )
    expires = None if token_expires_at == "system_user" else token_expires_at
    account = InstagramAccount.objects.create(
        workspace=workspace,
        username="news.isma",
        ig_user_id="17841400000000001",
        login_mode=login_mode,
        granted_scopes=scopes if scopes is not None else default_scopes,
        can_publish=can_publish,
        status=account_status,
        token_expires_at=expires,
    )
    account.set_access_token(raw_token)
    account.save(update_fields=["encrypted_access_token", "updated_at"])

    asset = MediaAsset.objects.create(
        workspace=workspace,
        title="Rendered Reel",
        asset_type=MediaAsset.AssetType.VIDEO if post_type == ContentDraft.PostType.REEL else MediaAsset.AssetType.IMAGE,
        url=media_url,
        storage_provider="cloudinary",
        mime_type="video/mp4" if post_type == ContentDraft.PostType.REEL else "image/png",
    )
    draft = ContentDraft.objects.create(
        workspace=workspace,
        title="Test Broadcast Reel",
        post_type=post_type,
        language="ta",
        caption="Test Tamil news headline update",
        hashtags=["#ISMANews", "#TamilNews"],
        status=ContentDraft.Status.APPROVED if approved else ContentDraft.Status.AWAITING_REVIEW,
        approved_by=user if approved else None,
        approved_at=timezone.now() if approved else None,
    )
    draft.media_assets.add(asset)

    scheduled = ScheduledPost.objects.create(
        workspace=workspace,
        draft=draft,
        instagram_account=account,
        scheduled_for=timezone.now() - timedelta(minutes=1),
        idempotency_key=f"idem-{uuid.uuid4().hex}",
        status=ContentDraft.Status.SCHEDULED,
    )
    return {
        "user": user,
        "workspace": workspace,
        "account": account,
        "asset": asset,
        "draft": draft,
        "scheduled": scheduled,
        "raw_token": raw_token,
    }


def test_sanitize_meta_error_redacts_tokens_and_headers():
    token = "EAABsbCS1iHgBA1234567890TESTSYSTEMUSERTOKEN99999"
    ig_token = "IGQWRO1234567890ABCDEFGHIJKLMNOPQRSTUV"
    raw = (
        f"GET failed with Authorization: Bearer {token} "
        f"access_token={ig_token}&fields=id literal={token}"
    )
    cleaned = sanitize_meta_error(raw, token=token)
    assert token not in cleaned
    assert ig_token not in cleaned
    assert "[REDACTED]" in cleaned


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=True)
def test_env_dry_run_cannot_be_overridden_by_payload():
    assert is_dry_run_enforced(False) is True
    assert is_dry_run_enforced(True) is True
    assert is_dry_run_enforced(None) is True
    assert is_live_publish_env_allowed() is False


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=False)
def test_allow_live_publishing_env_required():
    assert is_dry_run_enforced(False) is False
    assert is_live_publish_env_allowed() is False


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_execute_blocks_when_env_dry_run_true():
    fx = _create_publish_fixture()
    with patch("apps.instagram.client.requests.request") as mock_req:
        with pytest.raises(InstagramAPIError) as exc:
            execute_scheduled_publish(
                fx["scheduled"],
                dry_run=False,
                live_publish_authorized=True,
                require_explicit_approval=True,
            )
    assert exc.value.error_class == "dry_run"
    mock_req.assert_not_called()


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_execute_blocks_when_allow_live_false():
    fx = _create_publish_fixture()
    with patch("apps.instagram.client.requests.request") as mock_req:
        with pytest.raises(InstagramAPIError) as exc:
            execute_scheduled_publish(
                fx["scheduled"],
                dry_run=False,
                live_publish_authorized=True,
                require_explicit_approval=True,
            )
    assert exc.value.error_class == "auth_gate"
    mock_req.assert_not_called()


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True)
@pytest.mark.django_db
def test_execute_blocks_without_explicit_live_authorization():
    fx = _create_publish_fixture()
    with patch("apps.instagram.client.requests.request") as mock_req:
        with pytest.raises(InstagramAPIError) as exc:
            execute_scheduled_publish(
                fx["scheduled"],
                dry_run=False,
                live_publish_authorized=False,
                require_explicit_approval=True,
            )
    assert exc.value.error_class == "auth_gate"
    mock_req.assert_not_called()


@pytest.mark.django_db
def test_validate_publish_account_checks_all_gates():
    fx = _create_publish_fixture()
    account = fx["account"]
    ws = fx["workspace"]

    # Non-expiring Facebook Login System User token with instagram_content_publish is valid
    assert validate_publish_account(account, ws) == []

    # Wrong workspace
    other_owner = User.objects.create_user(email=f"o-{uuid.uuid4().hex[:6]}@example.com", password="StrongPassword!123")
    other_ws = Workspace.objects.create(name="Other", owner=other_owner)
    assert any("workspace" in e.lower() for e in validate_publish_account(account, other_ws))

    # Disconnected status
    account.status = InstagramAccount.Status.DISCONNECTED
    assert any("status" in e.lower() for e in validate_publish_account(account, ws))
    account.status = InstagramAccount.Status.CONNECTED

    # can_publish=False
    account.can_publish = False
    assert any("can_publish" in e.lower() for e in validate_publish_account(account, ws))
    account.can_publish = True

    # Missing publish permission
    account.granted_scopes = ["instagram_basic"]
    assert any("permission" in e.lower() for e in validate_publish_account(account, ws))
    account.granted_scopes = ["instagram_content_publish"]

    # Expired token
    account.token_expires_at = timezone.now() - timedelta(hours=1)
    assert any("expired" in e.lower() for e in validate_publish_account(account, ws))


@pytest.mark.django_db
def test_bearer_header_used_for_both_facebook_and_instagram_login_modes():
    for mode, expected_host in [
        (InstagramAccount.LoginMode.FACEBOOK_LOGIN, "https://graph.facebook.com"),
        (InstagramAccount.LoginMode.INSTAGRAM_LOGIN, "https://graph.instagram.com"),
    ]:
        fx = _create_publish_fixture(login_mode=mode)
        client = InstagramGraphClient(fx["account"])
        assert client.base_url.startswith(expected_host)
        with patch("apps.instagram.client.requests.request", return_value=_make_response(200, {"status_code": "FINISHED"})) as mock_req:
            code, _ = client.get_container_status("179999999999")
        assert code == "FINISHED"
        _, kwargs = mock_req.call_args
        assert kwargs["headers"]["Authorization"] == f"Bearer {fx['raw_token']}"
        params = kwargs.get("params") or {}
        data = kwargs.get("data") or {}
        assert "access_token" not in params
        assert "access_token" not in data


@override_settings(ALLOWED_PUBLISH_MEDIA_HOSTS=["res.cloudinary.com"])
def test_validate_public_cloudinary_url_ssrf_protections():
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u):
        ok = validate_public_cloudinary_url("https://res.cloudinary.com/news/video/upload/v1/reel.mp4")
        assert ok.startswith("https://res.cloudinary.com/")

    for bad_url in [
        "http://res.cloudinary.com/news/video/upload/v1/reel.mp4",
        "https://evil.example.com/reel.mp4",
        "https://user:pass@res.cloudinary.com/news/reel.mp4",
        "https://localhost/reel.mp4",
        "https://169.254.169.254/latest/meta-data/",
    ]:
        with pytest.raises(InstagramAPIError) as exc:
            validate_public_cloudinary_url(bad_url)
        assert exc.value.error_class == "media_validation"


@pytest.mark.django_db
def test_media_url_redirect_to_private_host_is_blocked():
    fx = _create_publish_fixture()
    client = InstagramGraphClient(fx["account"])
    redirect_resp = _make_response(
        302,
        headers={"Location": "https://169.254.169.254/secret"},
    )
    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=redirect_resp):
        with pytest.raises(InstagramAPIError) as exc:
            client.verify_media_url_accessible(fx["asset"].url, "video/")
    assert exc.value.error_class == "media_validation"


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, INSTAGRAM_CONTAINER_MAX_POLLS=5, INSTAGRAM_CONTAINER_POLL_SECONDS=0)
@pytest.mark.django_db
def test_reel_container_persisted_before_publish_and_polls_in_progress_to_finished():
    fx = _create_publish_fixture()
    scheduled = fx["scheduled"]
    observed_states: list[str] = []

    def fake_request(method, url, params=None, data=None, headers=None, timeout=30):
        assert headers["Authorization"] == f"Bearer {fx['raw_token']}"
        if url.endswith("/media") and method == "POST":
            assert data["media_type"] == "REELS"
            assert data["share_to_feed"] == "true"
            return _make_response(200, {"id": "container_reel_101"})
        if url.endswith("/container_reel_101") and method == "GET":
            scheduled.refresh_from_db()
            # Container ID MUST already be persisted before polling completes or publish starts.
            assert scheduled.ig_container_id == "container_reel_101"
            observed_states.append("polled")
            if len(observed_states) == 1:
                return _make_response(200, {"status_code": "IN_PROGRESS"})
            return _make_response(200, {"status_code": "FINISHED"})
        if url.endswith("/media_publish") and method == "POST":
            scheduled.refresh_from_db()
            # publish_started_at & reconciliation_required MUST be saved BEFORE media_publish executes.
            assert scheduled.publish_started_at is not None
            assert scheduled.reconciliation_required is True
            assert data["creation_id"] == "container_reel_101"
            return _make_response(200, {"id": "ig_media_9001"})
        if url.endswith("/ig_media_9001") and method == "GET":
            return _make_response(200, {"permalink": "https://www.instagram.com/reel/MOCK9001/"})
        raise AssertionError(f"Unexpected call: {method} {url}")

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=_make_response(200)), \
         patch("apps.instagram.client.requests.request", side_effect=fake_request):
        published = execute_scheduled_publish(
            scheduled,
            worker_id="test-worker",
            dry_run=False,
            live_publish_authorized=True,
            require_explicit_approval=True,
        )

    assert published.ig_media_id == "ig_media_9001"
    assert published.ig_container_id == "container_reel_101"
    assert published.permalink == "https://www.instagram.com/reel/MOCK9001/"
    scheduled.refresh_from_db()
    assert scheduled.status == ContentDraft.Status.PUBLISHED
    assert scheduled.container_status == "PUBLISHED"
    assert scheduled.reconciliation_required is False
    assert scheduled.locked_at is None
    assert len(observed_states) == 2


@pytest.mark.django_db
def test_container_polling_handles_error_expired_and_published_statuses():
    fx = _create_publish_fixture()
    client = InstagramGraphClient(fx["account"])

    with patch("apps.instagram.client.requests.request", return_value=_make_response(200, {"status_code": "PUBLISHED"})):
        assert client.wait_for_container_ready("c_pub", max_polls=2, delay_seconds=0) == "PUBLISHED"

    with patch("apps.instagram.client.requests.request", return_value=_make_response(200, {"status_code": "ERROR", "status": "Codec unsupported"})):
        with pytest.raises(InstagramAPIError) as exc_err:
            client.wait_for_container_ready("c_err", max_polls=2, delay_seconds=0)
        assert exc_err.value.error_class == "container_error"

    with patch("apps.instagram.client.requests.request", return_value=_make_response(200, {"status_code": "EXPIRED"})):
        with pytest.raises(InstagramAPIError) as exc_exp:
            client.wait_for_container_ready("c_exp", max_polls=2, delay_seconds=0)
        assert exc_exp.value.error_class == "container_expired"


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, INSTAGRAM_CONTAINER_MAX_POLLS=3, INSTAGRAM_CONTAINER_POLL_SECONDS=0)
@pytest.mark.django_db
def test_timeout_reconciles_existing_published_reel_without_republishing():
    fx = _create_publish_fixture()
    scheduled = fx["scheduled"]
    publish_calls = 0

    def fake_request(method, url, params=None, data=None, headers=None, timeout=30):
        nonlocal publish_calls
        if url.endswith("/media") and method == "POST":
            return _make_response(200, {"id": "container_timeout_1"})
        if url.endswith("/container_timeout_1") and method == "GET":
            return _make_response(200, {"status_code": "FINISHED"})
        if url.endswith("/media_publish") and method == "POST":
            publish_calls += 1
            raise requests.Timeout(f"Read timed out Authorization: Bearer {fx['raw_token']}")
        if url.endswith("/media") and method == "GET":
            return _make_response(
                200,
                {
                    "data": [
                        {
                            "id": "ig_reconciled_42",
                            "caption": "Test Tamil news headline update\n\n#ISMANews #TamilNews",
                            "permalink": "https://www.instagram.com/reel/RECON42/",
                            "timestamp": timezone.now().isoformat(),
                            "media_type": "REELS",
                        }
                    ]
                },
            )
        raise AssertionError(f"Unexpected call: {method} {url}")

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=_make_response(200)), \
         patch("apps.instagram.client.requests.request", side_effect=fake_request):
        published = execute_scheduled_publish(
            scheduled,
            dry_run=False,
            live_publish_authorized=True,
            require_explicit_approval=True,
        )

    assert publish_calls == 1
    assert published.ig_media_id == "ig_reconciled_42"
    assert published.reconciled_at is not None
    scheduled.refresh_from_db()
    assert scheduled.reconciliation_required is False
    assert scheduled.status == ContentDraft.Status.PUBLISHED


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True, INSTAGRAM_CONTAINER_MAX_POLLS=3, INSTAGRAM_CONTAINER_POLL_SECONDS=0)
@pytest.mark.django_db
def test_unresolved_timeout_blocks_blind_retry_and_sanitizes_attempt_error():
    fx = _create_publish_fixture()
    scheduled = fx["scheduled"]
    publish_calls = 0

    def fake_request(method, url, params=None, data=None, headers=None, timeout=30):
        nonlocal publish_calls
        if url.endswith("/media") and method == "POST":
            return _make_response(200, {"id": "container_uncertain_2"})
        if url.endswith("/container_uncertain_2") and method == "GET":
            return _make_response(200, {"status_code": "FINISHED"})
        if url.endswith("/media_publish") and method == "POST":
            publish_calls += 1
            raise requests.Timeout(f"Gateway timeout access_token={fx['raw_token']}")
        if url.endswith("/media") and method == "GET":
            return _make_response(200, {"data": []})
        raise AssertionError(f"Unexpected call: {method} {url}")

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), \
         patch("apps.instagram.client.requests.head", return_value=_make_response(200)), \
         patch("apps.instagram.client.requests.request", side_effect=fake_request):
        with pytest.raises(InstagramAPIError) as first_exc:
            execute_scheduled_publish(scheduled, dry_run=False, live_publish_authorized=True, require_explicit_approval=True)

        assert first_exc.value.error_class == "uncertain_timeout"
        scheduled.refresh_from_db()
        assert scheduled.reconciliation_required is True
        assert fx["raw_token"] not in scheduled.last_error
        attempt = PublishingAttempt.objects.filter(scheduled_post=scheduled).first()
        assert attempt is not None and fx["raw_token"] not in attempt.error_message

        # Second execution attempt MUST refuse blind republish and MUST NOT call media_publish again!
        with pytest.raises(InstagramAPIError) as second_exc:
            execute_scheduled_publish(scheduled, dry_run=False, live_publish_authorized=True, require_explicit_approval=True)
        assert second_exc.value.error_class == "reconciliation_required"

    assert publish_calls == 1

    # Retry API endpoint must also reject blind retry while reconciliation_required=True
    api = APIClient()
    api.force_authenticate(user=fx["user"])
    resp = api.post(
        f"/api/v1/publishing/schedule/{scheduled.id}/retry/",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert resp.status_code == 409


@pytest.mark.django_db
def test_database_constraints_and_single_reel_targeted_claim():
    fx = _create_publish_fixture()
    fx2 = _create_publish_fixture()

    # Duplicate active schedule for same workspace + draft + account is rejected by DB constraint
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ScheduledPost.objects.create(
                workspace=fx["workspace"],
                draft=fx["draft"],
                instagram_account=fx["account"],
                scheduled_for=timezone.now(),
                idempotency_key=f"dup-{uuid.uuid4().hex}",
                status=ContentDraft.Status.SCHEDULED,
            )

    # Queue two publish jobs, target only fx2's scheduled_post_id
    j1 = AutomationJob.objects.create(
        workspace=fx["workspace"],
        job_type=AutomationJob.JobType.PUBLISH_POST,
        payload={"scheduled_post_id": str(fx["scheduled"].id), "dry_run": True},
        idempotency_key=f"j1-{uuid.uuid4().hex}",
        priority=1,
        run_after=timezone.now() - timedelta(minutes=5),
    )
    j2 = AutomationJob.objects.create(
        workspace=fx2["workspace"],
        job_type=AutomationJob.JobType.PUBLISH_POST,
        payload={"scheduled_post_id": str(fx2["scheduled"].id), "dry_run": True},
        idempotency_key=f"j2-{uuid.uuid4().hex}",
        priority=5,
        run_after=timezone.now() - timedelta(minutes=1),
    )
    claimed = claim_next_job(
        worker_id="single-test",
        job_types=["publish_post"],
        scheduled_post_id=str(fx2["scheduled"].id),
    )
    assert claimed is not None and claimed.id == j2.id
    j1.refresh_from_db()
    assert j1.status == AutomationJob.Status.QUEUED


@override_settings(DRY_RUN=False, ALLOW_LIVE_PUBLISHING=True)
@pytest.mark.django_db
def test_editorial_approval_pause_and_sensitive_article_gates():
    # Unapproved draft in manual_approval mode is blocked
    fx_unapproved = _create_publish_fixture(approved=False, automation_mode=Workspace.AutomationMode.APPROVAL)
    with pytest.raises(InstagramAPIError) as exc1:
        execute_scheduled_publish(fx_unapproved["scheduled"], dry_run=False, live_publish_authorized=True)
    assert exc1.value.error_class == "auth_gate"

    # Paused workspace blocks even when approved
    fx_paused = _create_publish_fixture(approved=True, automation_paused=True)
    with pytest.raises(InstagramAPIError) as exc2:
        execute_scheduled_publish(fx_paused["scheduled"], dry_run=False, live_publish_authorized=True)
    assert exc2.value.error_class == "paused"

    # Sensitive article blocks unapproved publish even in AUTOMATIC mode
    fx_sens = _create_publish_fixture(approved=False, automation_mode=Workspace.AutomationMode.AUTOMATIC)
    art = NewsArticle.objects.create(
        workspace=fx_sens["workspace"],
        title="Sensitive breaking inquiry",
        canonical_url=f"https://example.org/{uuid.uuid4().hex}",
        content_hash=uuid.uuid4().hex,
        publisher_name="Wire",
        category="india",
        is_sensitive=True,
        published_at=timezone.now(),
    )
    fx_sens["draft"].articles.add(art)
    with pytest.raises(InstagramAPIError) as exc3:
        execute_scheduled_publish(fx_sens["scheduled"], dry_run=False, live_publish_authorized=True)
    assert exc3.value.error_class == "auth_gate"


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_preflight_endpoint_and_workspace_isolation():
    fx = _create_publish_fixture()
    other_user = User.objects.create_user(email=f"other-{uuid.uuid4().hex[:6]}@example.com", password="StrongPassword!123")
    other_ws = Workspace.objects.create(name="Other Desk", owner=other_user)
    WorkspaceMember.objects.create(workspace=other_ws, user=other_user, role="owner")

    api = APIClient()
    api.force_authenticate(user=fx["user"])
    res = api.get(
        f"/api/v1/publishing/schedule/{fx['scheduled'].id}/preflight/",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert res.status_code == 200
    assert res.data["ready_for_live_publish"] is False
    assert res.data["env_dry_run"] is True
    assert res.data["account_username"] == "news.isma"
    assert fx["raw_token"] not in str(res.data)

    # Attempting to override DRY_RUN=True via publish API must return 409
    override_res = api.post(
        f"/api/v1/publishing/schedule/{fx['scheduled'].id}/publish/",
        {"dry_run": False, "live_publish_authorized": True},
        format="json",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert override_res.status_code == 409

    # Cross-workspace access must be denied
    api.force_authenticate(user=other_user)
    denied = api.get(
        f"/api/v1/publishing/schedule/{fx['scheduled'].id}/preflight/",
        HTTP_X_WORKSPACE_ID=str(other_ws.id),
    )
    assert denied.status_code == 404


def test_worker_respects_env_dry_run_allow_live_auth_and_single_reel_cap():
    class FakeClient:
        def __init__(self, jobs):
            self.token = "WORKER_SECRET_TOKEN_XYZ123"
            self.jobs = list(jobs)
            self.claimed_filters = []
            self.executed = []
            self.completed = []

        def wake_backend(self):
            pass

        def inspect_publish_queue(self, scheduled_post_id=None, limit=50):
            items = [
                {
                    "scheduled_post_id": (j.get("payload") or {}).get("scheduled_post_id"),
                    "status": "scheduled",
                    "due": True,
                    "scheduled_for": "2026-12-26T00:00:00+00:00",
                    "skip_reason": "",
                    "permalink": "",
                }
                for j in self.jobs
                if not scheduled_post_id or (j.get("payload") or {}).get("scheduled_post_id") == scheduled_post_id
            ]
            return {"checked_at": "2026-12-26T00:01:00+00:00", "counts": {"total": len(items), "due": len(items)}, "items": items}

        def claim_job(self, job_types, scheduled_post_id=None):
            self.claimed_filters.append((list(job_types), scheduled_post_id))
            return self.jobs.pop(0) if self.jobs else None

        def heartbeat(self, job_id, progress_percent=None, status_label=None):
            pass

        def execute_job(self, job_id):
            self.executed.append(job_id)
            return {"succeeded": True, "result": {"ig_media_id": "mock_1"}}

        def complete(self, job_id, succeeded, result=None, error=""):
            self.completed.append((job_id, succeeded, result, error))

    # 1. Default env (DRY_RUN unset) inspects queue without claiming, completing, or executing
    c1 = FakeClient([{"id": "j1", "payload": {"scheduled_post_id": "s1", "dry_run": False, "live_publish_authorized": True}}])
    s1 = run_worker(client=c1, environ={})
    assert s1["skipped_dry_run"] == 1
    assert c1.claimed_filters == []
    assert c1.completed == []
    assert c1.executed == []

    # 2. DRY_RUN=false without ALLOW_LIVE_PUBLISHING=true is blocked without mutating queue
    c2 = FakeClient([{"id": "j2", "payload": {"scheduled_post_id": "s2", "dry_run": False, "live_publish_authorized": True}}])
    s2 = run_worker(client=c2, environ={"DRY_RUN": "false"})
    assert s2["blocked"] == 1
    assert c2.claimed_filters == []
    assert c2.completed == []
    assert c2.executed == []

    # 3. Missing live_publish_authorized=true in payload is blocked
    c3 = FakeClient([{"id": "j3", "payload": {"scheduled_post_id": "s3", "dry_run": False}}])
    s3 = run_worker(client=c3, environ={"DRY_RUN": "false", "ALLOW_LIVE_PUBLISHING": "true"})
    assert s3["blocked"] == 1
    assert c3.executed == []

    # 4. PUBLISH_ONLY_SCHEDULED_ID executes at most one targeted job
    c4 = FakeClient([
        {"id": "j4", "payload": {"scheduled_post_id": "target-1", "dry_run": False, "live_publish_authorized": True}},
        {"id": "j5", "payload": {"scheduled_post_id": "target-2", "dry_run": False, "live_publish_authorized": True}},
    ])
    s4 = run_worker(
        client=c4,
        environ={
            "DRY_RUN": "false",
            "ALLOW_LIVE_PUBLISHING": "true",
            "PUBLISH_ONLY_SCHEDULED_ID": "target-1",
            "MAX_PUBLISH_PER_RUN": "5",
        },
    )
    assert c4.claimed_filters == [(["publish_post"], "target-1")]
    assert c4.executed == ["j4"]
    assert s4["published"] == 1
    assert s4["processed"] == 1


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_calendar_schedule_api_persists_and_returns_enriched_fields():
    fx = _create_publish_fixture(approved=True)
    # Remove fixture's default schedule so we exercise real POST /publishing/schedule/
    fx["scheduled"].delete()
    fx["draft"].status = ContentDraft.Status.APPROVED
    fx["draft"].save(update_fields=["status", "updated_at"])

    api = APIClient()
    api.force_authenticate(user=fx["user"])
    target_iso = (timezone.now() + timedelta(hours=2)).isoformat()
    create_res = api.post(
        "/api/v1/publishing/schedule/",
        {
            "draft": str(fx["draft"].id),
            "instagram_account": str(fx["account"].id),
            "scheduled_for": target_iso,
        },
        format="json",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert create_res.status_code == 201, create_res.data
    assert create_res.data["account_handle"] == "news.isma"
    assert create_res.data["media_thumbnail_url"] == fx["asset"].url
    assert create_res.data["media_type"] == MediaAsset.AssetType.VIDEO
    assert len(create_res.data["media_items"]) == 1
    assert create_res.data["duplicate_article_warnings"] == []

    fx["draft"].refresh_from_db()
    assert fx["draft"].status == ContentDraft.Status.SCHEDULED
    assert fx["draft"].approved_by_id == fx["user"].id
    assert fx["draft"].approved_at is not None

    # Reschedule via PATCH saves updated timestamp
    new_iso = (timezone.now() + timedelta(hours=5)).isoformat()
    patch_res = api.patch(
        f"/api/v1/publishing/schedule/{create_res.data['id']}/",
        {"scheduled_for": new_iso},
        format="json",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert patch_res.status_code == 200, patch_res.data
    assert patch_res.data["id"] == create_res.data["id"]

    # Draft list exposes enriched media, schedule summary & approval metadata consumed by CalendarPage
    draft_list = api.get("/api/v1/publishing/drafts/", HTTP_X_WORKSPACE_ID=str(fx["workspace"].id))
    assert draft_list.status_code == 200, draft_list.data
    rows = draft_list.data["results"] if isinstance(draft_list.data, dict) else draft_list.data
    matched = next(d for d in rows if d["id"] == str(fx["draft"].id))
    assert matched["active_schedule"]["id"] == create_res.data["id"]
    assert matched["media_items"][0]["url"] == fx["asset"].url
    assert matched["approved_by_email"] == fx["user"].email


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_calendar_prevents_duplicate_and_unapproved_scheduling():
    fx = _create_publish_fixture(approved=True)
    api = APIClient()
    api.force_authenticate(user=fx["user"])

    # Second active schedule for the same draft must return 409
    dup_res = api.post(
        "/api/v1/publishing/schedule/",
        {
            "draft": str(fx["draft"].id),
            "instagram_account": str(fx["account"].id),
            "scheduled_for": (timezone.now() + timedelta(hours=3)).isoformat(),
        },
        format="json",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert dup_res.status_code == 409, dup_res.data

    # Unapproved draft must not be schedulable
    unapproved = _create_publish_fixture(approved=False)
    unapproved["scheduled"].delete()
    unapproved["draft"].status = ContentDraft.Status.AWAITING_REVIEW
    unapproved["draft"].save(update_fields=["status", "updated_at"])
    unapp_api = APIClient()
    unapp_api.force_authenticate(user=unapproved["user"])
    unapp_res = unapp_api.post(
        "/api/v1/publishing/schedule/",
        {
            "draft": str(unapproved["draft"].id),
            "instagram_account": str(unapproved["account"].id),
            "scheduled_for": (timezone.now() + timedelta(hours=1)).isoformat(),
        },
        format="json",
        HTTP_X_WORKSPACE_ID=str(unapproved["workspace"].id),
    )
    assert unapp_res.status_code == 409, unapp_res.data

    # Already-published draft cannot be scheduled, edited, or re-approved
    PublishedPost.objects.create(
        workspace=fx["workspace"],
        draft=fx["draft"],
        instagram_account=fx["account"],
        post_type=fx["draft"].post_type,
        ig_media_id=f"ig_pub_{uuid.uuid4().hex[:10]}",
        permalink="https://www.instagram.com/reel/PUBTEST/",
        published_at=timezone.now(),
    )
    fx["draft"].status = ContentDraft.Status.PUBLISHED
    fx["draft"].save(update_fields=["status", "updated_at"])
    assert api.patch(
        f"/api/v1/publishing/drafts/{fx['draft'].id}/",
        {"caption": "Edited after publish"},
        format="json",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    ).status_code == 409
    assert api.post(
        f"/api/v1/publishing/drafts/{fx['draft'].id}/approve/",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    ).status_code == 409


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_calendar_cancel_restores_approved_draft_and_cancels_queued_job():
    fx = _create_publish_fixture(approved=True)
    sched = fx["scheduled"]
    fx["draft"].status = ContentDraft.Status.SCHEDULED
    fx["draft"].save(update_fields=["status", "updated_at"])
    job = AutomationJob.objects.create(
        workspace=fx["workspace"],
        job_type=AutomationJob.JobType.PUBLISH_POST,
        payload={"scheduled_post_id": str(sched.id), "dry_run": True},
        idempotency_key=f"pub-cancel-{uuid.uuid4().hex}",
        status=AutomationJob.Status.QUEUED,
        run_after=timezone.now() + timedelta(minutes=30),
    )

    api = APIClient()
    api.force_authenticate(user=fx["user"])
    cancel_res = api.post(
        f"/api/v1/publishing/schedule/{sched.id}/cancel/",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert cancel_res.status_code == 200, cancel_res.data
    assert cancel_res.data["status"] == ContentDraft.Status.CANCELLED
    fx["draft"].refresh_from_db()
    assert fx["draft"].status == ContentDraft.Status.APPROVED
    job.refresh_from_db()
    assert job.status == AutomationJob.Status.CANCELLED

    # Draft can be cleanly rescheduled again after cancelling
    re_res = api.post(
        "/api/v1/publishing/schedule/",
        {
            "draft": str(fx["draft"].id),
            "instagram_account": str(fx["account"].id),
            "scheduled_for": (timezone.now() + timedelta(hours=4)).isoformat(),
        },
        format="json",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert re_res.status_code == 201, re_res.data


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_calendar_cancel_blocks_reconciliation_required_and_published():
    fx = _create_publish_fixture(approved=True)
    sched = fx["scheduled"]
    sched.reconciliation_required = True
    sched.save(update_fields=["reconciliation_required", "updated_at"])

    api = APIClient()
    api.force_authenticate(user=fx["user"])
    blocked = api.post(
        f"/api/v1/publishing/schedule/{sched.id}/cancel/",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert blocked.status_code == 409

    sched.reconciliation_required = False
    sched.status = ContentDraft.Status.PUBLISHED
    sched.save(update_fields=["reconciliation_required", "status", "updated_at"])
    blocked_pub = api.post(
        f"/api/v1/publishing/schedule/{sched.id}/cancel/",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert blocked_pub.status_code == 409


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_draft_preflight_endpoint_is_read_only_and_workspace_isolated():
    fx = _create_publish_fixture(approved=True)
    fx["scheduled"].delete()
    fx["draft"].status = ContentDraft.Status.APPROVED
    fx["draft"].save(update_fields=["status", "updated_at"])

    api = APIClient()
    api.force_authenticate(user=fx["user"])
    res = api.get(
        f"/api/v1/publishing/drafts/{fx['draft'].id}/preflight/",
        {"instagram_account_id": str(fx["account"].id), "dry_run": "false", "live_publish_authorized": "true"},
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert res.status_code == 200
    assert res.data["ready_for_live_publish"] is False
    assert res.data["env_dry_run"] is True
    assert res.data["allow_live_publishing_env"] is False
    assert res.data["explicitly_approved"] is True
    assert res.data["account_username"] == "news.isma"
    assert fx["raw_token"] not in str(res.data)
    # Must NOT have created any ScheduledPost row
    assert ScheduledPost.objects.filter(draft=fx["draft"]).count() == 0

    # Dry-run check on publish endpoint must return 200 skipped without creating PublishedPost
    sched = ScheduledPost.objects.create(
        workspace=fx["workspace"],
        draft=fx["draft"],
        instagram_account=fx["account"],
        scheduled_for=timezone.now(),
        idempotency_key=f"drycheck-{uuid.uuid4().hex}",
        status=ContentDraft.Status.SCHEDULED,
    )
    dry_pub = api.post(
        f"/api/v1/publishing/schedule/{sched.id}/publish/",
        {"dry_run": True, "live_publish_authorized": False},
        format="json",
        HTTP_X_WORKSPACE_ID=str(fx["workspace"].id),
    )
    assert dry_pub.status_code == 200
    assert dry_pub.data["dry_run"] is True
    assert dry_pub.data["skipped_publish"] is True
    assert PublishedPost.objects.filter(draft=fx["draft"]).count() == 0

    # Other workspace cannot access preflight
    other_user = User.objects.create_user(email=f"iso-{uuid.uuid4().hex[:6]}@example.com", password="StrongPassword!123")
    other_ws = Workspace.objects.create(name="Isolated Desk", owner=other_user)
    WorkspaceMember.objects.create(workspace=other_ws, user=other_user, role="owner")
    api.force_authenticate(user=other_user)
    denied = api.get(
        f"/api/v1/publishing/drafts/{fx['draft'].id}/preflight/",
        HTTP_X_WORKSPACE_ID=str(other_ws.id),
    )
    assert denied.status_code == 404


@override_settings(DRY_RUN=True, ALLOW_LIVE_PUBLISHING=False)
@pytest.mark.django_db
def test_duplicate_article_warnings_returned_for_overlapping_drafts():
    fx1 = _create_publish_fixture(approved=True)
    shared_article = NewsArticle.objects.create(
        workspace=fx1["workspace"],
        title="Metro Phase 2 Corridor Update",
        canonical_url=f"https://example.org/{uuid.uuid4().hex}",
        content_hash=uuid.uuid4().hex,
        publisher_name="Wire",
        category="chennai",
        published_at=timezone.now(),
    )
    fx1["draft"].articles.add(shared_article)

    second_draft = ContentDraft.objects.create(
        workspace=fx1["workspace"],
        title="Second Reel Same Story",
        post_type=ContentDraft.PostType.REEL,
        language="ta",
        caption="Repeated story caption",
        status=ContentDraft.Status.APPROVED,
        approved_by=fx1["user"],
        approved_at=timezone.now(),
    )
    second_draft.articles.add(shared_article)

    api = APIClient()
    api.force_authenticate(user=fx1["user"])
    draft_res = api.get(
        f"/api/v1/publishing/drafts/{second_draft.id}/",
        HTTP_X_WORKSPACE_ID=str(fx1["workspace"].id),
    )
    assert draft_res.status_code == 200
    assert len(draft_res.data["duplicate_article_warnings"]) == 1
    assert draft_res.data["duplicate_article_warnings"][0]["other_draft_id"] == str(fx1["draft"].id)

    sched_res = api.get(
        f"/api/v1/publishing/schedule/{fx1['scheduled'].id}/",
        HTTP_X_WORKSPACE_ID=str(fx1["workspace"].id),
    )
    assert sched_res.status_code == 200
    assert len(sched_res.data["duplicate_article_warnings"]) == 1
    assert sched_res.data["duplicate_article_warnings"][0]["other_draft_id"] == str(second_draft.id)
