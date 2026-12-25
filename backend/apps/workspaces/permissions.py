"""Workspace authorization and tenant isolation helpers."""
import uuid
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied, ValidationError
from apps.workspaces.models import Workspace, WorkspaceMember


def _parse_uuid(value):
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _extract_request_workspaces(request):
    """Return (header_ws_id, body_ws_id) parsed as UUIDs or None, plus raw flags if invalid."""
    raw_header = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
    raw_body = None
    if isinstance(request.data, dict):
        raw_body = request.data.get("workspace") or request.data.get("workspace_id")
    # Handle QueryDict multipart uploads safely
    elif hasattr(request.data, "get"):
        raw_body = request.data.get("workspace") or request.data.get("workspace_id")
    return raw_header, raw_body


class IsWorkspaceMember(permissions.BasePermission):
    """Requires membership in EVERY workspace referenced via header, query param, body, or object."""

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        raw_header, raw_body = _extract_request_workspaces(request)
        if not raw_header and not raw_body:
            return True  # Queryset filtering restricts results to user's workspaces

        header_ws = _parse_uuid(raw_header) if raw_header else None
        body_ws = _parse_uuid(raw_body) if raw_body else None

        if raw_header and not header_ws:
            return False
        if raw_body and not body_ws:
            return False
        if header_ws and body_ws and header_ws != body_ws:
            return False

        target_ws = body_ws or header_ws
        return WorkspaceMember.objects.filter(workspace_id=target_ws, user=request.user).exists()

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

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        raw_header, raw_body = _extract_request_workspaces(request)
        target_raw = raw_body or raw_header
        if not target_raw:
            return True  # Object permission or perform_create enforces role
        ws_id = _parse_uuid(target_raw)
        if not ws_id:
            return False
        return WorkspaceMember.objects.filter(
            workspace_id=ws_id,
            user=request.user,
            role__in=self.ALLOWED_WRITE_ROLES,
        ).exists()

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
    """Enforces strict workspace isolation on every DRF viewset query and create."""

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

    def resolve_workspace(self, explicit_workspace=None, require_write_role=True) -> Workspace:
        raw_header, raw_body = _extract_request_workspaces(self.request)
        header_ws = _parse_uuid(raw_header) if raw_header else None
        body_ws = _parse_uuid(raw_body) if raw_body else None

        if explicit_workspace is not None:
            target_id = _parse_uuid(getattr(explicit_workspace, "id", explicit_workspace))
        else:
            target_id = body_ws or header_ws

        if header_ws and body_ws and header_ws != body_ws:
            raise PermissionDenied("Workspace mismatch between header and request body.")
        if target_id and header_ws and target_id != header_ws:
            raise PermissionDenied("Workspace mismatch between header and target workspace.")

        if not target_id:
            # Default to user's first writable workspace only if none specified
            qs = WorkspaceMember.objects.select_related("workspace").filter(user=self.request.user)
            if require_write_role:
                qs = qs.filter(role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES)
            member = qs.order_by("created_at").first()
            if not member:
                raise ValidationError({"workspace": "No authorized workspace found. Specify X-Workspace-Id."})
            return member.workspace

        member = WorkspaceMember.objects.select_related("workspace").filter(
            workspace_id=target_id,
            user=self.request.user,
        ).first()
        if not member:
            raise PermissionDenied("You do not belong to this workspace.")
        if require_write_role and member.role not in CanEditWorkspace.ALLOWED_WRITE_ROLES:
            raise PermissionDenied("You do not have permission to modify data in this workspace.")
        return member.workspace

    def perform_create(self, serializer):
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        serializer.save(workspace=workspace)

