from django.db import models
from apps.core.models import UUIDTimeStampedModel
from apps.core.security import decrypt_secret, encrypt_secret
from apps.workspaces.models import Workspace


class InstagramAccount(UUIDTimeStampedModel):
    class LoginMode(models.TextChoices):
        INSTAGRAM_LOGIN = "instagram_login", "Instagram Login"
        FACEBOOK_LOGIN = "facebook_login", "Facebook Login"

    class Status(models.TextChoices):
        CONNECTED = "connected", "Connected"
        EXPIRING = "expiring", "Token Expiring"
        EXPIRED = "expired", "Token Expired"
        DISCONNECTED = "disconnected", "Disconnected"
        ERROR = "error", "Permission Error"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="instagram_accounts")
    ig_user_id = models.CharField(max_length=80)
    page_id = models.CharField(max_length=80, blank=True)
    username = models.CharField(max_length=80)
    profile_picture_url = models.URLField(max_length=500, blank=True)
    login_mode = models.CharField(max_length=24, choices=LoginMode.choices, default=LoginMode.INSTAGRAM_LOGIN)
    encrypted_access_token = models.TextField()
    granted_scopes = models.JSONField(default=list)
    token_expires_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CONNECTED)
    can_publish = models.BooleanField(default=True)
    last_verified_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        db_table = "np_instagram_accounts"
        constraints = [
            models.UniqueConstraint(fields=["workspace", "ig_user_id"], name="uniq_workspace_ig_account"),
        ]

    def set_access_token(self, token: str) -> None:
        self.encrypted_access_token = encrypt_secret(token)

    def get_access_token(self) -> str:
        return decrypt_secret(self.encrypted_access_token)


class OAuthState(UUIDTimeStampedModel):
    """Single-use expiring CSRF state for official Meta OAuth callbacks."""

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE)
    state_hash = models.CharField(max_length=128, unique=True, db_index=True)
    login_mode = models.CharField(max_length=24, default="instagram_login")
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "np_oauth_states"
