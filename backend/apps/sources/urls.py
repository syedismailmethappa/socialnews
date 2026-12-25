from django.db import IntegrityError
from django.urls import include, path
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from apps.core.security import validate_external_url
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from apps.ai_agents.services import collect_news_for_source
from .models import NewsSource


class NewsSourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsSource
        fields = "__all__"
        read_only_fields = ("id", "last_fetched_at", "last_error", "total_articles_collected", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}
        validators = []  # Handled cleanly per resolved workspace below

    def validate_url(self, value: str) -> str:
        return validate_external_url(value, allow_http=False)


class NewsSourceViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = NewsSourceSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]
    filterset_fields = ("enabled", "category", "language", "source_type")
    search_fields = ("name", "url")

    def get_queryset(self):
        return self.filter_by_workspace(NewsSource.objects.all()).order_by("-created_at")

    def perform_create(self, serializer):
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        url = serializer.validated_data.get("url")
        if url and NewsSource.objects.filter(workspace=workspace, url=url).exists():
            raise serializers.ValidationError({"url": "A news source with this URL already exists in this workspace."})
        try:
            serializer.save(workspace=workspace)
        except IntegrityError:
            raise serializers.ValidationError({"url": "A news source with this URL already exists in this workspace."})

    def perform_update(self, serializer):
        url = serializer.validated_data.get("url")
        instance = serializer.instance
        if url and NewsSource.objects.filter(workspace=instance.workspace, url=url).exclude(pk=instance.pk).exists():
            raise serializers.ValidationError({"url": "A news source with this URL already exists in this workspace."})
        # Never allow changing workspace ownership via PATCH
        serializer.save(workspace=instance.workspace)

    @action(detail=True, methods=["post"])
    def test_connectivity(self, request, pk=None):
        source = self.get_object()
        try:
            stats = collect_news_for_source(source, max_age_hours=72)
            return Response({"ok": True, "stats": stats, "source": NewsSourceSerializer(source).data})
        except Exception as exc:
            source.last_error = str(exc)[:500]
            source.save(update_fields=["last_error", "updated_at"])
            return Response({"ok": False, "error": str(exc), "source": NewsSourceSerializer(source).data}, status=status.HTTP_400_BAD_REQUEST)


router = DefaultRouter()
router.register(r"", NewsSourceViewSet, basename="news-source")
urlpatterns = [path("", include(router.urls))]

