from django.urls import path
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.ai_agents.services import _ist_day_bounds_utc
from apps.workspaces.models import WorkspaceMember
from apps.workspaces.permissions import IsWorkspaceMember, _parse_uuid
from apps.publishing.models import PublishedPost, ScheduledPost
from apps.news.models import NewsArticle
from .models import AnalyticsSnapshot


class AnalyticsOverviewView(APIView):
    """Returns real workspace publishing metrics. Unavailable Instagram insights stay null."""

    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get(self, request):
        raw_ws = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
        ws_id = _parse_uuid(raw_ws)
        if not ws_id:
            return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not WorkspaceMember.objects.filter(workspace_id=ws_id, user=request.user).exists():
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        start_utc, end_utc = _ist_day_bounds_utc()
        published_count = PublishedPost.objects.filter(workspace_id=ws_id).count()
        failed_count = ScheduledPost.objects.filter(workspace_id=ws_id, status="failed").count()
        unique_articles = NewsArticle.objects.filter(workspace_id=ws_id, is_duplicate=False).count()
        collected_today_ist = NewsArticle.objects.filter(
            workspace_id=ws_id,
            is_duplicate=False,
            created_at__gte=start_utc,
            created_at__lt=end_utc,
        ).count()
        snapshots = list(
            AnalyticsSnapshot.objects.filter(workspace_id=ws_id)
            .order_by("-snapshot_date")[:30]
            .values("snapshot_date", "reach", "views", "likes", "comments", "shares", "saves", "followers_count")
        )
        return Response({
            "published_posts": published_count,
            "failed_posts": failed_count,
            "collected_articles": unique_articles,
            "collected_today_ist": collected_today_ist,
            "snapshots": snapshots,
            "insights_available": len(snapshots) > 0,
        })


urlpatterns = [path("", AnalyticsOverviewView.as_view(), name="analytics-overview")]
