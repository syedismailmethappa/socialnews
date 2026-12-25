from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .models import UserProfile

User = get_user_model()


def serialize_user_workspaces(user) -> list[dict]:
    """Return workspaces the user belongs to along with membership role."""
    from apps.workspaces.models import WorkspaceMember

    memberships = (
        WorkspaceMember.objects.select_related("workspace", "workspace__brand_kit")
        .filter(user=user)
        .order_by("created_at")
    )
    items = []
    for member in memberships:
        ws = member.workspace
        items.append(
            {
                "id": str(ws.id),
                "name": ws.name,
                "owner": str(ws.owner_id),
                "timezone": ws.timezone,
                "automation_mode": ws.automation_mode,
                "automation_paused": ws.automation_paused,
                "daily_news_limit": ws.daily_news_limit,
                "default_region": ws.default_region,
                "role": member.role,
                "preferred_languages": ws.preferred_languages,
                "preferred_categories": ws.preferred_categories,
            }
        )
    return items


class RegisterSerializer(serializers.ModelSerializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=10)
    full_name = serializers.CharField(max_length=160, required=False, allow_blank=True)
    workspace_name = serializers.CharField(max_length=120, required=False, allow_blank=True, write_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "full_name", "password", "workspace_name")

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def create(self, validated_data):
        workspace_name = (validated_data.pop("workspace_name", "") or "").strip()
        full_name = (validated_data.get("full_name", "") or "").strip()
        email = validated_data["email"].strip().lower()

        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=validated_data["password"],
                full_name=full_name,
            )
            UserProfile.objects.create(user=user, timezone="Asia/Kolkata")
            from apps.workspaces.models import BrandKit, Workspace, WorkspaceMember

            ws_name = workspace_name or f"{full_name or email.split('@')[0]}'s Newsroom"
            workspace = Workspace.objects.create(
                name=ws_name,
                owner=user,
                timezone="Asia/Kolkata",
                automation_mode=Workspace.AutomationMode.APPROVAL,
                preferred_languages=["en"],
            )
            WorkspaceMember.objects.create(
                workspace=workspace,
                user=user,
                role=WorkspaceMember.Role.OWNER,
            )
            BrandKit.objects.create(workspace=workspace, brand_name=ws_name)
        return user


class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Case-insensitive email login returning access token, user profile, and workspaces."""

    username_field = User.EMAIL_FIELD

    def validate(self, attrs):
        raw_email = (attrs.get(self.username_field) or "").strip().lower()
        password = attrs.get("password") or ""
        if not raw_email or not password:
            raise AuthenticationFailed("Please enter both email and password.")

        user = authenticate(request=self.context.get("request"), email=raw_email, password=password)
        if not user or not user.is_active:
            raise AuthenticationFailed("Invalid email or password.")

        self.user = user
        refresh = self.get_token(user)
        return {
            "refresh": str(refresh),
            "access": str(refresh.access_token),
            "user": UserSerializer(user).data,
            "workspaces": serialize_user_workspaces(user),
        }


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

    def to_representation(self, instance):
        # Safely recover missing UserProfile rows for legacy or admin-created users
        if not UserProfile.objects.filter(user=instance).exists():
            UserProfile.objects.get_or_create(user=instance, defaults={"timezone": "Asia/Kolkata"})
        return super().to_representation(instance)

    def update(self, instance, validated_data):
        profile_data = validated_data.pop("profile", None)
        if "full_name" in validated_data:
            instance.full_name = (validated_data["full_name"] or "").strip()
            instance.save(update_fields=["full_name"])
        if profile_data:
            profile, _ = UserProfile.objects.get_or_create(user=instance)
            for key, value in profile_data.items():
                setattr(profile, key, value)
            profile.save()
        return instance

