from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import BrandKit, Workspace, WorkspaceMember
from .permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .serializers import BrandKitSerializer, WorkspaceMemberSerializer, WorkspaceSerializer


def _apply_no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    return response


class WorkspaceViewSet(viewsets.ModelViewSet):
    serializer_class = WorkspaceSerializer
    permission_classes = [permissions.IsAuthenticated, CanEditWorkspace]

    def get_queryset(self):
        return Workspace.objects.filter(members__user=self.request.user).distinct()

    def list(self, request, *args, **kwargs):
        return _apply_no_store(super().list(request, *args, **kwargs))

    def retrieve(self, request, *args, **kwargs):
        return _apply_no_store(super().retrieve(request, *args, **kwargs))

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
        return _apply_no_store(Response(WorkspaceSerializer(workspace, context={"request": request}).data))

    @action(detail=True, methods=["post"])
    def set_licensed_image_policy(self, request, pk=None):
        """
        Owner/Admin-only opt-in for multi-source licensed media discovery providers,
        fallback modes, and automatic approval of verified open-license images.
        Enabling auto-approval or text-only fallback requires confirmed=true.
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

        simple_provider_fields = (
            "enable_wikimedia_commons",
            "enable_pexels",
            "enable_unsplash",
            "enable_nasa_media",
            "enable_stock_video_fallback",
            "enable_illustrative_photo_fallback",
            "enable_ai_illustration_fallback",
        )
        for field_name in simple_provider_fields:
            if field_name in request.data:
                setattr(workspace, field_name, bool(request.data.get(field_name)))
                update_fields.append(field_name)

        if "enable_text_only_fallback" in request.data:
            enable_text_only = request.data.get("enable_text_only_fallback") is True
            if enable_text_only and request.data.get("confirmed") is not True:
                return Response(
                    {
                        "detail": (
                            "Explicit confirmation (confirmed=true) is required before enabling "
                            "automatic text-only video fallback."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            workspace.enable_text_only_fallback = enable_text_only
            update_fields.append("enable_text_only_fallback")

        if update_fields:
            update_fields = list(dict.fromkeys(update_fields))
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
                    "enable_wikimedia_commons": workspace.enable_wikimedia_commons,
                    "enable_pexels": workspace.enable_pexels,
                    "enable_unsplash": workspace.enable_unsplash,
                    "enable_nasa_media": workspace.enable_nasa_media,
                    "enable_stock_video_fallback": workspace.enable_stock_video_fallback,
                    "enable_illustrative_photo_fallback": workspace.enable_illustrative_photo_fallback,
                    "enable_ai_illustration_fallback": workspace.enable_ai_illustration_fallback,
                    "enable_text_only_fallback": workspace.enable_text_only_fallback,
                },
            )
        return _apply_no_store(Response(WorkspaceSerializer(workspace, context={"request": request}).data))

    @action(detail=True, methods=["get"])
    def media_provider_status(self, request, pk=None):
        """Return safe, non-secret configuration and availability status for media discovery providers."""
        from apps.news.media_providers import get_workspace_media_provider_status

        workspace = self.get_object()
        return _apply_no_store(Response(get_workspace_media_provider_status(workspace)))

    @action(detail=True, methods=["post"])
    def set_daily_reel_policy(self, request, pk=None):
        """
        Owner/Admin-only configuration for the automated 24/7 publishing schedule
        (12 Reels + 24 Image posts = 36 posts/IST day) and legacy fixed batches,
        editable IST timings/offsets, IG container pre-creation, and explicit opt-ins.
        """
        from apps.publishing.daily_reels import (
            validate_reel_slot_times,
            validate_rolling_schedule_config,
        )

        workspace = self.get_object()
        is_privileged = WorkspaceMember.objects.filter(
            workspace=workspace,
            user=request.user,
            role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN],
        ).exists()
        if not is_privileged:
            return Response(
                {"detail": "Only workspace owners or administrators can update 24/7 publishing policy."},
                status=status.HTTP_403_FORBIDDEN,
            )

        update_fields: list[str] = []
        if "schedule_mode" in request.data:
            raw_mode = str(request.data.get("schedule_mode") or "").strip()
            if raw_mode not in Workspace.ScheduleMode.values:
                return Response(
                    {"detail": "schedule_mode must be 'rolling_24_7' or 'fixed_batches'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            workspace.schedule_mode = raw_mode
            update_fields.append("schedule_mode")

        rolling_keys = {
            "cycle_interval_minutes",
            "cycle_start_time_ist",
            "image_post_offset_1_minutes",
            "image_post_offset_2_minutes",
            "max_missed_cycles_per_tick",
        }
        if rolling_keys.intersection(request.data.keys()):
            try:
                cfg = validate_rolling_schedule_config(
                    cycle_interval_minutes=request.data.get("cycle_interval_minutes", workspace.cycle_interval_minutes),
                    cycle_start_time_ist=request.data.get("cycle_start_time_ist", workspace.cycle_start_time_ist),
                    image_post_offset_1_minutes=request.data.get("image_post_offset_1_minutes", workspace.image_post_offset_1_minutes),
                    image_post_offset_2_minutes=request.data.get("image_post_offset_2_minutes", workspace.image_post_offset_2_minutes),
                    max_missed_cycles_per_tick=request.data.get("max_missed_cycles_per_tick", workspace.max_missed_cycles_per_tick),
                )
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            for k, v in cfg.items():
                setattr(workspace, k, v)
                update_fields.append(k)
            if workspace.schedule_mode == Workspace.ScheduleMode.ROLLING_24_7:
                cycles = min(12, 1440 // cfg["cycle_interval_minutes"])
                workspace.daily_reel_target = min(12, cycles)
                workspace.daily_image_target = min(24, cycles * 2)
                update_fields.extend(["daily_reel_target", "daily_image_target"])

        if "morning_reel_slots" in request.data or "evening_reel_slots" in request.data:
            raw_m = request.data.get("morning_reel_slots", workspace.morning_reel_slots)
            raw_e = request.data.get("evening_reel_slots", workspace.evening_reel_slots)
            try:
                m_clean, e_clean = validate_reel_slot_times(raw_m, raw_e)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            workspace.morning_reel_slots = m_clean
            workspace.evening_reel_slots = e_clean
            if workspace.schedule_mode == Workspace.ScheduleMode.FIXED_BATCHES:
                workspace.daily_reel_target = min(10, len(m_clean) + len(e_clean))
                update_fields.append("daily_reel_target")
            update_fields.extend(["morning_reel_slots", "evening_reel_slots"])

        if "daily_batch_size" in request.data:
            try:
                batch_sz = int(request.data.get("daily_batch_size"))
            except (TypeError, ValueError):
                return Response({"detail": "daily_batch_size must be an integer between 1 and 5."}, status=status.HTTP_400_BAD_REQUEST)
            workspace.daily_batch_size = max(1, min(5, batch_sz))
            update_fields.append("daily_batch_size")

        if "auto_prepare_ig_containers" in request.data:
            workspace.auto_prepare_ig_containers = bool(request.data.get("auto_prepare_ig_containers"))
            update_fields.append("auto_prepare_ig_containers")

        if "auto_24_7_enabled" in request.data:
            enable_24_7 = request.data.get("auto_24_7_enabled") is True
            if enable_24_7 and request.data.get("confirmed") is not True:
                return Response(
                    {
                        "detail": (
                            "Explicit confirmation (confirmed=true) is required before enabling "
                            "fully automatic 24/7 publishing (up to 36 posts/IST day)."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            workspace.auto_24_7_enabled = enable_24_7
            update_fields.append("auto_24_7_enabled")

        if "auto_reel_pipeline_enabled" in request.data:
            enable_pipeline = request.data.get("auto_reel_pipeline_enabled") is True
            if enable_pipeline and request.data.get("confirmed") is not True:
                return Response(
                    {
                        "detail": (
                            "Explicit confirmation (confirmed=true) is required before enabling "
                            "the automated daily Reel pipeline."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            workspace.auto_reel_pipeline_enabled = enable_pipeline
            update_fields.append("auto_reel_pipeline_enabled")

        if "auto_approve_verified_content" in request.data:
            enable_auto_approve = request.data.get("auto_approve_verified_content") is True
            if enable_auto_approve and request.data.get("confirmed") is not True:
                return Response(
                    {
                        "detail": (
                            "Explicit confirmation (confirmed=true) is required before enabling "
                            "automatic approval of verified, rights-cleared Reels and images."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            workspace.auto_approve_verified_content = enable_auto_approve
            update_fields.append("auto_approve_verified_content")

        if update_fields:
            update_fields.append("updated_at")
            workspace.save(update_fields=list(dict.fromkeys(update_fields)))
            from apps.analytics.models import AuditLog

            AuditLog.objects.create(
                workspace=workspace,
                actor=request.user,
                action="workspace_daily_reel_policy_updated",
                target_type="workspace",
                target_id=str(workspace.id),
                details={
                    "schedule_mode": workspace.schedule_mode,
                    "cycle_interval_minutes": workspace.cycle_interval_minutes,
                    "cycle_start_time_ist": workspace.cycle_start_time_ist,
                    "image_post_offset_1_minutes": workspace.image_post_offset_1_minutes,
                    "image_post_offset_2_minutes": workspace.image_post_offset_2_minutes,
                    "daily_reel_target": workspace.daily_reel_target,
                    "daily_image_target": workspace.daily_image_target,
                    "daily_batch_size": workspace.daily_batch_size,
                    "morning_reel_slots": workspace.morning_reel_slots,
                    "evening_reel_slots": workspace.evening_reel_slots,
                    "auto_reel_pipeline_enabled": workspace.auto_reel_pipeline_enabled,
                    "auto_24_7_enabled": workspace.auto_24_7_enabled,
                    "auto_approve_verified_content": workspace.auto_approve_verified_content,
                    "auto_prepare_ig_containers": workspace.auto_prepare_ig_containers,
                    "max_missed_cycles_per_tick": workspace.max_missed_cycles_per_tick,
                },
            )
        return _apply_no_store(Response(WorkspaceSerializer(workspace, context={"request": request}).data))

    @action(detail=True, methods=["post"])
    def set_default_automation_voice(self, request, pk=None):
        """
        Owner/Admin-only endpoint to persist the workspace's default TTS voice ID
        for future automated Reels without modifying existing VideoProject records.
        """
        from apps.videos.voice_defaults import (
            ensure_workspace_default_voices,
            validate_workspace_automation_voice_id,
        )

        workspace = self.get_object()
        is_privileged = WorkspaceMember.objects.filter(
            workspace=workspace,
            user=request.user,
            role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN],
        ).exists()
        if not is_privileged:
            return Response(
                {"detail": "Only workspace owners or administrators can change the default automation voice."},
                status=status.HTTP_403_FORBIDDEN,
            )

        raw_voice_id = str(request.data.get("default_automation_voice_id") or "").strip()
        if len(raw_voice_id) > 120:
            return Response(
                {"detail": "default_automation_voice_id must be 120 characters or fewer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        is_valid, err_msg = validate_workspace_automation_voice_id(workspace, raw_voice_id)
        if not is_valid:
            return Response({"detail": err_msg}, status=status.HTTP_400_BAD_REQUEST)

        previous_voice_id = workspace.default_automation_voice_id
        workspace.default_automation_voice_id = raw_voice_id
        workspace.save(update_fields=["default_automation_voice_id", "updated_at"])
        if raw_voice_id:
            ensure_workspace_default_voices(workspace)

        from apps.analytics.models import AuditLog

        AuditLog.objects.create(
            workspace=workspace,
            actor=request.user,
            action="workspace_default_automation_voice_updated",
            target_type="workspace",
            target_id=str(workspace.id),
            details={
                "previous_voice_id": previous_voice_id,
                "default_automation_voice_id": workspace.default_automation_voice_id,
            },
        )
        return _apply_no_store(Response(WorkspaceSerializer(workspace, context={"request": request}).data))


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

