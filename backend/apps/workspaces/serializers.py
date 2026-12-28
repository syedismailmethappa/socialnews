from rest_framework import serializers
from .models import BrandKit, Workspace, WorkspaceMember


class BrandKitSerializer(serializers.ModelSerializer):
    class Meta:
        model = BrandKit
        fields = "__all__"
        read_only_fields = ("id", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}



class WorkspaceMemberSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = WorkspaceMember
        fields = ("id", "workspace", "user", "user_email", "user_name", "role", "created_at")
        read_only_fields = ("id", "created_at")


class WorkspaceSerializer(serializers.ModelSerializer):
    brand_kit = BrandKitSerializer(read_only=True)
    role = serializers.SerializerMethodField()

    class Meta:
        model = Workspace
        fields = (
            "id",
            "name",
            "owner",
            "role",
            "timezone",
            "automation_mode",
            "automation_paused",
            "daily_news_limit",
            "schedule_mode",
            "cycle_interval_minutes",
            "cycle_start_time_ist",
            "image_post_offset_1_minutes",
            "image_post_offset_2_minutes",
            "daily_reel_target",
            "daily_image_target",
            "daily_batch_size",
            "morning_reel_slots",
            "evening_reel_slots",
            "auto_reel_pipeline_enabled",
            "auto_24_7_enabled",
            "auto_approve_verified_content",
            "auto_prepare_ig_containers",
            "max_missed_cycles_per_tick",
            "preferred_languages",
            "preferred_categories",
            "default_region",
            "auto_discover_licensed_images",
            "auto_approve_verified_cc_images",
            "enable_wikimedia_commons",
            "enable_pexels",
            "enable_unsplash",
            "enable_nasa_media",
            "enable_stock_video_fallback",
            "enable_illustrative_photo_fallback",
            "enable_ai_illustration_fallback",
            "enable_text_only_fallback",
            "default_automation_voice_id",
            "brand_kit",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "owner",
            "role",
            "auto_approve_verified_cc_images",
            "enable_wikimedia_commons",
            "enable_pexels",
            "enable_unsplash",
            "enable_nasa_media",
            "enable_stock_video_fallback",
            "enable_illustrative_photo_fallback",
            "enable_ai_illustration_fallback",
            "enable_text_only_fallback",
            "default_automation_voice_id",
            "auto_reel_pipeline_enabled",
            "auto_24_7_enabled",
            "auto_approve_verified_content",
            "created_at",
            "updated_at",
        )

    def get_role(self, obj) -> str:
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return "viewer"
        member = WorkspaceMember.objects.filter(workspace=obj, user=request.user).first()
        return member.role if member else "viewer"
