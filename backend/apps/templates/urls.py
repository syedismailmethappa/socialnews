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
    """Allow reading system presets; restrict creates/edits to owning workspace Editors/Admins/Owners."""

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        from apps.workspaces.permissions import _extract_request_workspaces, _parse_uuid
        raw_header, raw_body = _extract_request_workspaces(request)
        header_ws = _parse_uuid(raw_header) if raw_header else None
        body_ws = _parse_uuid(raw_body) if raw_body else None
        if raw_header and not header_ws:
            return False
        if raw_body and not body_ws:
            return False
        if header_ws and body_ws and header_ws != body_ws:
            return False
        target_ws = body_ws or header_ws
        if not target_ws:
            return True  # Object permission / perform_create validates workspace
        return WorkspaceMember.objects.filter(
            workspace_id=target_ws,
            user=request.user,
            role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR],
        ).exists()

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
        read_only_fields = ("id", "is_system_preset", "version", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}


class ContentTemplateViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = ContentTemplateSerializer
    permission_classes = [permissions.IsAuthenticated, TemplateAccessPermission]

    def get_queryset(self):
        ws_ids = list(self.get_workspace_ids())
        raw_ws = self.request.headers.get("X-Workspace-Id") or self.request.query_params.get("workspace_id")
        if raw_ws:
            from apps.workspaces.permissions import _parse_uuid
            requested_ws = _parse_uuid(raw_ws)
            if not requested_ws or requested_ws not in ws_ids:
                return ContentTemplate.objects.none()
            return ContentTemplate.objects.filter(
                Q(workspace_id=requested_ws) | Q(is_system_preset=True)
            ).distinct().order_by("name")
        return ContentTemplate.objects.filter(
            Q(workspace_id__in=ws_ids) | Q(is_system_preset=True)
        ).distinct().order_by("name")

    def perform_create(self, serializer):
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        instance = serializer.save(workspace=workspace, is_system_preset=False, version=1)
        TemplateVersion.objects.create(
            template=instance,
            version_number=instance.version,
            canvas_json=instance.canvas_json,
            change_note=self.request.data.get("change_note", "Created via Template Studio"),
            created_by=self.request.user,
        )

    def perform_update(self, serializer):
        instance = serializer.save(
            workspace=serializer.instance.workspace,
            is_system_preset=serializer.instance.is_system_preset,
            version=serializer.instance.version + 1,
        )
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
