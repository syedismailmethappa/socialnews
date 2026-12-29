from django.urls import path
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.workspaces.models import Workspace, WorkspaceMember
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, _parse_uuid
from .services import build_analytics_overview, sync_instagram_insights


def _parse_days(raw_value, default: int = 30) -> int:
    if raw_value in (None, ""):
        return default
    try:
        return max(1, min(int(raw_value), 365))
    except (TypeError, ValueError):
        return default


class AnalyticsOverviewView(APIView):
    """Returns real workspace publishing metrics and synced Instagram insights. Unavailable values stay null."""

    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get(self, request):
        raw_ws = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
        ws_id = _parse_uuid(raw_ws)
        if not ws_id:
            return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        workspace = Workspace.objects.filter(id=ws_id, members__user=request.user).first()
        if not workspace:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)

        raw_days = request.query_params.get("days")
        start_date = request.query_params.get("start_date")
        end_date = request.query_params.get("end_date")
        post_type = str(request.query_params.get("post_type") or "all").strip().lower()
        days = None if (start_date or end_date) else _parse_days(raw_days, default=30)

        payload = build_analytics_overview(
            workspace,
            days=days,
            start_date_str=start_date,
            end_date_str=end_date,
            post_type=post_type,
        )
        return Response(payload)


class AnalyticsRefreshView(APIView):
    """Triggers a real Meta Graph API insights sync into AnalyticsSnapshot rows."""

    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request):
        raw_ws = request.headers.get("X-Workspace-Id") or request.data.get("workspace_id")
        ws_id = _parse_uuid(raw_ws)
        if not ws_id:
            return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        workspace = Workspace.objects.filter(
            id=ws_id,
            members__user=request.user,
            members__role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).first()
        if not workspace:
            return Response({"detail": "Workspace not found or insufficient permissions."}, status=status.HTTP_404_NOT_FOUND)

        days = _parse_days(request.data.get("days"), default=30)
        try:
            limit = max(1, min(int(request.data.get("limit") or 50), 100))
        except (TypeError, ValueError):
            limit = 50
        raw_force = request.data.get("force", True)
        force = raw_force if isinstance(raw_force, bool) else True
        post_type = str(request.data.get("post_type") or "all").strip().lower()

        sync_result = sync_instagram_insights(workspace, days=days, limit=limit, force=force)
        overview = build_analytics_overview(
            workspace,
            days=days,
            post_type=post_type,
            use_cache=False,
        )
        return Response({**overview, "sync_result": sync_result})


urlpatterns = [
    path("", AnalyticsOverviewView.as_view(), name="analytics-overview"),
    path("refresh/", AnalyticsRefreshView.as_view(), name="analytics-refresh"),
]
