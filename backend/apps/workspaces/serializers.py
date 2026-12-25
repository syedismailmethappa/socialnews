from rest_framework import serializers
from .models import BrandKit, Workspace, WorkspaceMember


class BrandKitSerializer(serializers.ModelSerializer):
    class Meta:
        model = BrandKit
        fields = "__all__"
        read_only_fields = ("id", "created_at", "updated_at")


class WorkspaceMemberSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = WorkspaceMember
        fields = ("id", "workspace", "user", "user_email", "user_name", "role", "created_at")
        read_only_fields = ("id", "created_at")


class WorkspaceSerializer(serializers.ModelSerializer):
    brand_kit = BrandKitSerializer(read_only=True)

    class Meta:
        model = Workspace
        fields = (
            "id",
            "name",
            "owner",
            "timezone",
            "automation_mode",
            "automation_paused",
            "daily_news_limit",
            "preferred_languages",
            "preferred_categories",
            "default_region",
            "brand_kit",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "owner", "created_at", "updated_at")
