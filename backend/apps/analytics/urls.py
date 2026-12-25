from django.urls import path
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.workspaces.permissions import IsWorkspaceMember
from apps.publishing.models import PublishedPost, ScheduledPost
from apps.news.models import NewsArticle
from .models import AnalyticsSnapshot


class AnalyticsOverviewView(APIView):
    """Returns real workspace publishing metrics. Unavailable Instagram insights stay null."""

    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get(self, request):
        ws_id = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
        published_count = PublishedPost.objects.filter(workspace_id=ws_id).count()
        failed_count = ScheduledPost.objects.filter(workspace_id=ws_id, status="failed").count()
        collected_today = NewsArticle.objects.filter(workspace_id=ws_id).count()
        snapshots = list(
            AnalyticsSnapshot.objects.filter(workspace_id=ws_id)
            .order_by("-snapshot_date")[:30]
            .values("snapshot_date", "reach", "views", "likes", "comments", "shares", "saves", "followers_count")
        )
        return Response({
            "published_posts": published_count,
            "failed_posts": failed_count,
            "collected_articles": collected_today,
            "snapshots": snapshots,
            "insights_available": len(snapshots) > 0,
        })


urlpatterns = [path("", AnalyticsOverviewView.as_view(), name="analytics-overview")]
