from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from .models import UserProfile

User = get_user_model()


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=10)
    full_name = serializers.CharField(max_length=160, required=False, allow_blank=True)
    workspace_name = serializers.CharField(max_length=120, required=False, write_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "full_name", "password", "workspace_name")

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def create(self, validated_data):
        workspace_name = validated_data.pop("workspace_name", None)
        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
            full_name=validated_data.get("full_name", ""),
        )
        UserProfile.objects.create(user=user)
        # Auto-create default workspace owned by the new user
        from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember
        ws_name = workspace_name or f"{user.full_name or user.email.split('@')[0]}'s Newsroom"
        workspace = Workspace.objects.create(name=ws_name, owner=user)
        WorkspaceMember.objects.create(workspace=workspace, user=user, role=WorkspaceMember.Role.OWNER)
        BrandKit.objects.create(workspace=workspace, brand_name=ws_name)
        return user


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = ("avatar_url", "job_title", "preferred_language", "timezone", "theme", "updated_at")


class UserSerializer(serializers.ModelSerializer):
    profile = UserProfileSerializer(required=False)

    class Meta:
        model = User
        fields = ("id", "email", "full_name", "date_joined", "profile")
        read_only_fields = ("id", "email", "date_joined")

    def update(self, instance, validated_data):
        profile_data = validated_data.pop("profile", None)
        instance.full_name = validated_data.get("full_name", instance.full_name)
        instance.save(update_fields=["full_name"])
        if profile_data:
            profile, _ = UserProfile.objects.get_or_create(user=instance)
            for key, value in profile_data.items():
                setattr(profile, key, value)
            profile.save()
        return instance
