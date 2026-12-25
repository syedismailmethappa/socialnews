from django.db.models import Q
from django.http import HttpResponse
from django.urls import include, path
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.routers import DefaultRouter
from apps.workspaces.models import WorkspaceMember
from apps.workspaces.permissions import WorkspaceScopedQuerySetMixin
from .models import ContentTemplate, TemplateVersion
from .renderer import render_template_png


class TemplateAccessPermission(permissions.BasePermission):
    """Allow reading system presets; restrict edits to owning workspace Editors/Admins/Owners."""

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS and obj.is_system_preset:
            return True
        if obj.workspace_id is None:
            return False
        roles = (
            WorkspaceMember.Role.values
            if request.method in permissions.SAFE_METHODS
            else [WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR]
        )
        return WorkspaceMember.objects.filter(
            workspace_id=obj.workspace_id,
            user=request.user,
            role__in=roles,
        ).exists()


class ContentTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContentTemplate
        fields = "__all__"


class ContentTemplateViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = ContentTemplateSerializer
    permission_classes = [permissions.IsAuthenticated, TemplateAccessPermission]

    def get_queryset(self):
        ws_ids = list(self.get_workspace_ids())
        return ContentTemplate.objects.filter(
            Q(workspace_id__in=ws_ids) | Q(is_system_preset=True)
        ).distinct().order_by("name")

    def perform_update(self, serializer):
        instance = serializer.save(version=serializer.instance.version + 1)
        TemplateVersion.objects.create(
            template=instance,
            version_number=instance.version,
            canvas_json=instance.canvas_json,
            change_note=self.request.data.get("change_note", "Updated via Template Studio"),
            created_by=self.request.user,
        )

    @action(detail=True, methods=["post"])
    def render(self, request, pk=None):
        template = self.get_object()
        png_bytes = render_template_png(
            format_key=template.format,
            context=request.data.get("context", {}),
            language=request.data.get("language", template.language),
            brand_accent=request.data.get("brand_accent", "#3B82F6"),
        )
        return HttpResponse(png_bytes, content_type="image/png")

    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        return self.render(request, pk=pk)


router = DefaultRouter()
router.register(r"", ContentTemplateViewSet, basename="content-template")
urlpatterns = [path("", include(router.urls))]
