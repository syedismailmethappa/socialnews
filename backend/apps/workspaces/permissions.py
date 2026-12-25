"""Workspace authorization and tenant isolation helpers."""
import uuid
from rest_framework import permissions
from apps.workspaces.models import WorkspaceMember


def _parse_uuid(value):
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


class IsWorkspaceMember(permissions.BasePermission):
    """Requires membership in the workspace referenced via header, query param, or object."""

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        raw_ws_id = (
            request.headers.get("X-Workspace-Id")
            or request.query_params.get("workspace_id")
            or (request.data.get("workspace") if isinstance(request.data, dict) else None)
        )
        if not raw_ws_id:
            return True  # Queryset filtering restricts results to user's workspaces
        ws_id = _parse_uuid(raw_ws_id)
        if not ws_id:
            return False
        return WorkspaceMember.objects.filter(workspace_id=ws_id, user=request.user).exists()

    def has_object_permission(self, request, view, obj):
        workspace_id = getattr(obj, "workspace_id", None) or getattr(obj, "id", None)
        ws_id = _parse_uuid(workspace_id)
        if not ws_id:
            return False
        return WorkspaceMember.objects.filter(workspace_id=ws_id, user=request.user).exists()


class CanEditWorkspace(permissions.BasePermission):
    """Allows write operations only to Owner, Admin, or Editor roles."""

    ALLOWED_WRITE_ROLES = {
        WorkspaceMember.Role.OWNER,
        WorkspaceMember.Role.ADMIN,
        WorkspaceMember.Role.EDITOR,
    }

    def has_object_permission(self, request, view, obj):
        workspace_id = getattr(obj, "workspace_id", None) or getattr(obj, "id", None)
        ws_id = _parse_uuid(workspace_id)
        if not ws_id:
            return False
        if request.method in permissions.SAFE_METHODS:
            return WorkspaceMember.objects.filter(workspace_id=ws_id, user=request.user).exists()
        return WorkspaceMember.objects.filter(
            workspace_id=ws_id,
            user=request.user,
            role__in=self.ALLOWED_WRITE_ROLES,
        ).exists()


class WorkspaceScopedQuerySetMixin:
    """Enforces strict workspace isolation on every DRF viewset query."""

    def get_workspace_ids(self):
        return WorkspaceMember.objects.filter(user=self.request.user).values_list("workspace_id", flat=True)

    def filter_by_workspace(self, queryset):
        ws_ids = list(self.get_workspace_ids())
        queryset = queryset.filter(workspace_id__in=ws_ids)
        raw_requested_ws = self.request.headers.get("X-Workspace-Id") or self.request.query_params.get("workspace_id")
        if raw_requested_ws:
            requested_ws = _parse_uuid(raw_requested_ws)
            if not requested_ws:
                return queryset.none()
            queryset = queryset.filter(workspace_id=requested_ws)
        return queryset
