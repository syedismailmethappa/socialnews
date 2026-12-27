from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import BrandKit, Workspace, WorkspaceMember
from .permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .serializers import BrandKitSerializer, WorkspaceMemberSerializer, WorkspaceSerializer


class WorkspaceViewSet(viewsets.ModelViewSet):
    serializer_class = WorkspaceSerializer
    permission_classes = [permissions.IsAuthenticated, CanEditWorkspace]

    def get_queryset(self):
        return Workspace.objects.filter(members__user=self.request.user).distinct()

    def perform_create(self, serializer):
        ws = serializer.save(
            owner=self.request.user,
            timezone=serializer.validated_data.get("timezone") or "Asia/Kolkata",
            automation_mode=serializer.validated_data.get("automation_mode") or Workspace.AutomationMode.APPROVAL,
        )
        WorkspaceMember.objects.create(workspace=ws, user=self.request.user, role=WorkspaceMember.Role.OWNER)
        BrandKit.objects.create(workspace=ws, brand_name=ws.name)

    @action(detail=True, methods=["post"])
    def set_automation_mode(self, request, pk=None):
        workspace = self.get_object()
        # Only Owner or Admin may change workspace publishing mode
        is_privileged = WorkspaceMember.objects.filter(
            workspace=workspace,
            user=request.user,
            role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN],
        ).exists()
        if not is_privileged:
            return Response(
                {"detail": "Only workspace owners or administrators can change automation mode."},
                status=status.HTTP_403_FORBIDDEN,
            )
        mode = request.data.get("automation_mode")
        confirmed = bool(request.data.get("confirmed", False))
        if mode == Workspace.AutomationMode.AUTOMATIC and not confirmed:
            return Response(
                {"detail": "Explicit user confirmation is required before enabling fully automatic publishing."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if mode not in Workspace.AutomationMode.values:
            return Response({"detail": "Invalid automation mode."}, status=status.HTTP_400_BAD_REQUEST)
        workspace.automation_mode = mode
        workspace.save(update_fields=["automation_mode", "updated_at"])
        return Response(WorkspaceSerializer(workspace).data)

    @action(detail=True, methods=["post"])
    def set_licensed_image_policy(self, request, pk=None):
        """
        Owner/Admin-only opt-in for Wikimedia Commons discovery and automatic approval of
        verified CC0, public domain, and CC BY images. Enabling auto-approval requires confirmed=true.
        """
        workspace = self.get_object()
        is_privileged = WorkspaceMember.objects.filter(
            workspace=workspace,
            user=request.user,
            role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN],
        ).exists()
        if not is_privileged:
            return Response(
                {"detail": "Only workspace owners or administrators can change licensed image policy."},
                status=status.HTTP_403_FORBIDDEN,
            )

        update_fields: list[str] = []
        if "auto_discover_licensed_images" in request.data:
            workspace.auto_discover_licensed_images = bool(request.data.get("auto_discover_licensed_images"))
            update_fields.append("auto_discover_licensed_images")

        if "auto_approve_verified_cc_images" in request.data:
            enable_auto_approve = request.data.get("auto_approve_verified_cc_images") is True
            if enable_auto_approve and request.data.get("confirmed") is not True:
                return Response(
                    {
                        "detail": (
                            "Explicit confirmation (confirmed=true) is required before enabling "
                            "automatic approval of verified CC0, public domain, and CC BY images."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            workspace.auto_approve_verified_cc_images = enable_auto_approve
            update_fields.append("auto_approve_verified_cc_images")

        if update_fields:
            update_fields.append("updated_at")
            workspace.save(update_fields=update_fields)
            from apps.analytics.models import AuditLog

            AuditLog.objects.create(
                workspace=workspace,
                actor=request.user,
                action="workspace_licensed_image_policy_updated",
                target_type="workspace",
                target_id=str(workspace.id),
                details={
                    "auto_discover_licensed_images": workspace.auto_discover_licensed_images,
                    "auto_approve_verified_cc_images": workspace.auto_approve_verified_cc_images,
                },
            )
        return Response(WorkspaceSerializer(workspace, context={"request": request}).data)


class WorkspaceMemberViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = WorkspaceMemberSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(WorkspaceMember.objects.select_related("user"))


class BrandKitViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = BrandKitSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(BrandKit.objects.all())

    def perform_create(self, serializer):
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        existing = BrandKit.objects.filter(workspace=workspace).first()
        if existing:
            for k, v in serializer.validated_data.items():
                if k != "workspace":
                    setattr(existing, k, v)
            existing.save()
            serializer.instance = existing
        else:
            serializer.save(workspace=workspace)

