"""
Regression tests ensuring workspace automation policy fields (especially auto_24_7_enabled
and auto_approve_verified_content) are returned consistently across ALL workspace-returning
endpoints without stale caching, while preserving Owner/Admin auth and explicit confirmation.

Run in Django test environment:
  pytest tests/test_settings_policy_sync.py -v
"""
from __future__ import annotations

import uuid

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember
from apps.workspaces.serializers import WorkspaceSerializer

REQUIRED_POLICY_FIELDS = {
    "schedule_mode",
    "cycle_interval_minutes",
    "cycle_start_time_ist",
    "image_post_offset_1_minutes",
    "image_post_offset_2_minutes",
    "daily_reel_target",
    "daily_image_target",
    "daily_batch_size",
    "morning_reel_slots",
    "evening_reel_slots",
    "auto_reel_pipeline_enabled",
    "auto_24_7_enabled",
    "auto_approve_verified_content",
    "auto_prepare_ig_containers",
    "max_missed_cycles_per_tick",
    "auto_discover_licensed_images",
    "auto_approve_verified_cc_images",
    "automation_mode",
    "automation_paused",
    "role",
}


def _browser_headers() -> dict[str, str]:
    return {
        "HTTP_X_REQUESTED_WITH": "XMLHttpRequest",
        "HTTP_ORIGIN": "http://localhost:3000",
    }


def _setup_workspace():
    email = f"sync-owner-{uuid.uuid4().hex[:8]}@example.com"
    password = "StrongPassword!1234"
    owner = User.objects.create_user(email=email, password=password, full_name="Sync Owner")
    editor = User.objects.create_user(
        email=f"sync-editor-{uuid.uuid4().hex[:8]}@example.com",
        password=password,
        full_name="Sync Editor",
    )
    ws = Workspace.objects.create(
        name="Sync Verification Desk",
        owner=owner,
        timezone="Asia/Kolkata",
        automation_mode=Workspace.AutomationMode.APPROVAL,
        auto_24_7_enabled=False,
        auto_approve_verified_content=False,
        auto_reel_pipeline_enabled=False,
        auto_approve_verified_cc_images=False,
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    WorkspaceMember.objects.create(workspace=ws, user=editor, role=WorkspaceMember.Role.EDITOR)
    BrandKit.objects.create(workspace=ws, brand_name=ws.name)
    return owner, editor, password, ws


def _assert_no_store(response) -> None:
    cache_ctrl = str(response.headers.get("Cache-Control") or "").lower()
    assert "no-store" in cache_ctrl, f"Expected no-store Cache-Control header, got: {cache_ctrl!r}"


@pytest.mark.django_db
def test_all_workspace_endpoints_return_persisted_policy_flags_after_refresh():
    owner, editor, password, ws = _setup_workspace()
    owner_client = APIClient()
    owner_client.force_authenticate(user=owner)
    editor_client = APIClient()
    editor_client.force_authenticate(user=editor)

    # Defaults stay False and are returned faithfully (never auto-enabled).
    initial_profile = owner_client.get("/api/v1/auth/profile/")
    assert initial_profile.status_code == 200
    _assert_no_store(initial_profile)
    init_ws = initial_profile.data["workspaces"][0]
    assert REQUIRED_POLICY_FIELDS.issubset(init_ws.keys())
    assert init_ws["auto_24_7_enabled"] is False
    assert init_ws["auto_approve_verified_content"] is False
    assert init_ws["role"] == WorkspaceMember.Role.OWNER

    # Direct PATCH must NOT alter read-only policy flags.
    patch_res = owner_client.patch(
        f"/api/v1/workspaces/{ws.id}/",
        {"auto_24_7_enabled": True, "auto_approve_verified_content": True},
        format="json",
    )
    assert patch_res.status_code == 200
    ws.refresh_from_db()
    assert ws.auto_24_7_enabled is False
    assert ws.auto_approve_verified_content is False

    # Editor cannot enable policy flags.
    denied = editor_client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {"auto_24_7_enabled": True, "auto_approve_verified_content": True, "confirmed": True},
        format="json",
    )
    assert denied.status_code == 403

    # Missing explicit confirmation must be rejected.
    unconf = owner_client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {"auto_24_7_enabled": True, "auto_approve_verified_content": True, "confirmed": False},
        format="json",
    )
    assert unconf.status_code == 400

    # Owner with confirmed=True persists both flags and returns full serialized workspace.
    enabled = owner_client.post(
        f"/api/v1/workspaces/{ws.id}/set_daily_reel_policy/",
        {
            "schedule_mode": "rolling_24_7",
            "cycle_interval_minutes": 120,
            "cycle_start_time_ist": "00:00",
            "image_post_offset_1_minutes": 5,
            "image_post_offset_2_minutes": 10,
            "auto_24_7_enabled": True,
            "auto_approve_verified_content": True,
            "confirmed": True,
        },
        format="json",
    )
    assert enabled.status_code == 200
    _assert_no_store(enabled)
    assert enabled.data["auto_24_7_enabled"] is True
    assert enabled.data["auto_approve_verified_content"] is True
    assert enabled.data["role"] == WorkspaceMember.Role.OWNER

    # Simulate full page refresh: GET /api/v1/auth/profile/
    profile_after = owner_client.get("/api/v1/auth/profile/")
    assert profile_after.status_code == 200
    _assert_no_store(profile_after)
    prof_ws = profile_after.data["workspaces"][0]
    assert REQUIRED_POLICY_FIELDS.issubset(prof_ws.keys())
    assert set(WorkspaceSerializer.Meta.fields).issubset(prof_ws.keys())
    assert prof_ws["auto_24_7_enabled"] is True
    assert prof_ws["auto_approve_verified_content"] is True
    assert prof_ws["role"] == WorkspaceMember.Role.OWNER

    # User profile PATCH response must also preserve all workspace policy fields.
    profile_patch = owner_client.patch(
        "/api/v1/auth/profile/",
        {"full_name": "Updated Sync Owner"},
        format="json",
    )
    assert profile_patch.status_code == 200
    _assert_no_store(profile_patch)
    patched_ws = profile_patch.data["workspaces"][0]
    assert patched_ws["auto_24_7_enabled"] is True
    assert patched_ws["auto_approve_verified_content"] is True

    # Fresh login response must return both flags as True.
    fresh_client = APIClient()
    login_res = fresh_client.post(
        "/api/v1/auth/login/",
        {"email": owner.email, "password": password},
        format="json",
        **_browser_headers(),
    )
    assert login_res.status_code == 200
    login_ws = login_res.data["workspaces"][0]
    assert REQUIRED_POLICY_FIELDS.issubset(login_ws.keys())
    assert login_ws["auto_24_7_enabled"] is True
    assert login_ws["auto_approve_verified_content"] is True
    assert login_ws["role"] == WorkspaceMember.Role.OWNER

    # Workspace list & detail endpoints return no-store and persisted True values.
    list_res = owner_client.get("/api/v1/workspaces/")
    assert list_res.status_code == 200
    _assert_no_store(list_res)
    rows = list_res.data["results"] if isinstance(list_res.data, dict) else list_res.data
    assert rows[0]["auto_24_7_enabled"] is True
    assert rows[0]["auto_approve_verified_content"] is True

    detail_res = owner_client.get(f"/api/v1/workspaces/{ws.id}/")
    assert detail_res.status_code == 200
    _assert_no_store(detail_res)
    assert detail_res.data["auto_24_7_enabled"] is True
    assert detail_res.data["auto_approve_verified_content"] is True

    # set_automation_mode must preserve request role and persisted policy flags.
    mode_res = owner_client.post(
        f"/api/v1/workspaces/{ws.id}/set_automation_mode/",
        {"automation_mode": "automatic", "confirmed": True},
        format="json",
    )
    assert mode_res.status_code == 200
    _assert_no_store(mode_res)
    assert mode_res.data["role"] == WorkspaceMember.Role.OWNER
    assert mode_res.data["auto_24_7_enabled"] is True
    assert mode_res.data["auto_approve_verified_content"] is True
