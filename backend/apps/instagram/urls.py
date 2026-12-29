import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlencode
import requests
from django.conf import settings
from django.urls import path
from django.utils import timezone
from rest_framework import permissions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.workspaces.models import Workspace, WorkspaceMember
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, _parse_uuid
from .client import InstagramAPIError, InstagramGraphClient
from .models import InstagramAccount, OAuthState


class InstagramAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = InstagramAccount
        exclude = ("encrypted_access_token",)


class InstagramConnectView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request):
        if not settings.INSTAGRAM_APP_ID or not settings.INSTAGRAM_REDIRECT_URI:
            return Response(
                {"detail": "Instagram App credentials are not configured on the backend."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        raw_ws = request.headers.get("X-Workspace-Id") or request.data.get("workspace_id")
        ws_id = _parse_uuid(raw_ws)
        if not ws_id:
            return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        workspace = Workspace.objects.filter(
            id=ws_id,
            members__user=request.user,
            members__role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).first()
        if not workspace:
            return Response({"detail": "Workspace not found or insufficient permissions."}, status=status.HTTP_404_NOT_FOUND)

        raw_state = secrets.token_urlsafe(32)
        state_hash = hashlib.sha256(raw_state.encode("utf-8")).hexdigest()
        include_insights = bool(request.data.get("include_insights", False))
        existing_account = InstagramAccount.objects.filter(workspace=workspace).order_by("-updated_at").first()
        login_mode = (
            existing_account.login_mode
            if existing_account and existing_account.login_mode in {
                InstagramAccount.LoginMode.INSTAGRAM_LOGIN,
                InstagramAccount.LoginMode.FACEBOOK_LOGIN,
            }
            else settings.INSTAGRAM_LOGIN_MODE
        )
        OAuthState.objects.create(
            workspace=workspace,
            user=request.user,
            state_hash=state_hash,
            login_mode=login_mode,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        if include_insights:
            from apps.analytics.services import build_reauth_scopes

            base_scopes = list(settings.INSTAGRAM_OAUTH_SCOPES)
            if existing_account and existing_account.granted_scopes:
                base_scopes = [*existing_account.granted_scopes, *base_scopes]
            scopes_list = build_reauth_scopes(login_mode, base_scopes, include_insights=True)
        else:
            scopes_list = list(settings.INSTAGRAM_OAUTH_SCOPES)
        scopes = ",".join(scopes_list)
        if login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
            auth_base = "https://www.instagram.com/oauth/authorize"
        else:
            auth_base = f"https://www.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/dialog/oauth"
        query = urlencode({
            "client_id": settings.INSTAGRAM_APP_ID,
            "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
            "response_type": "code",
            "scope": scopes,
            "state": raw_state,
        })
        return Response({
            "authorization_url": f"{auth_base}?{query}",
            "login_mode": login_mode,
            "requested_scopes": scopes_list,
        })


class InstagramCallbackView(APIView):
    """Handles both GET browser OAuth redirects and POST SPA exchanges with single-use state."""

    permission_classes = [permissions.IsAuthenticated]

    def _exchange(self, user, raw_state: str, code: str):
        if not raw_state or not code:
            return Response({"detail": "Missing OAuth code or state."}, status=status.HTTP_400_BAD_REQUEST)
        state_hash = hashlib.sha256(raw_state.encode("utf-8")).hexdigest()
        state_obj = OAuthState.objects.filter(
            state_hash=state_hash,
            user=user,
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
        ).first()
        if not state_obj:
            return Response({"detail": "Invalid or expired OAuth state."}, status=status.HTTP_400_BAD_REQUEST)
        if not WorkspaceMember.objects.filter(
            workspace=state_obj.workspace,
            user=user,
            role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).exists():
            return Response({"detail": "Insufficient workspace permissions to connect Instagram."}, status=status.HTTP_403_FORBIDDEN)
        state_obj.used_at = timezone.now()
        state_obj.save(update_fields=["used_at"])

        if state_obj.login_mode == InstagramAccount.LoginMode.INSTAGRAM_LOGIN:
            token_resp = requests.post(
                "https://api.instagram.com/oauth/access_token",
                data={
                    "client_id": settings.INSTAGRAM_APP_ID,
                    "client_secret": settings.INSTAGRAM_APP_SECRET,
                    "grant_type": "authorization_code",
                    "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                    "code": code,
                },
                timeout=20,
            )
            if token_resp.status_code >= 400:
                return Response({"detail": "Instagram Login token exchange failed."}, status=status.HTTP_400_BAD_REQUEST)
            short_payload = token_resp.json()
            access_token = short_payload.get("access_token", "")
            ig_user_id = str(short_payload.get("user_id", ""))
            expires_at = timezone.now() + timedelta(hours=1)
            # Upgrade to 60-day long-lived token
            long_resp = requests.get(
                "https://graph.instagram.com/access_token",
                params={
                    "grant_type": "ig_exchange_token",
                    "client_secret": settings.INSTAGRAM_APP_SECRET,
                    "access_token": access_token,
                },
                timeout=20,
            )
            if long_resp.status_code == 200:
                long_data = long_resp.json()
                access_token = long_data.get("access_token", access_token)
                expires_at = timezone.now() + timedelta(seconds=int(long_data.get("expires_in", 60 * 86400)))
            username = short_payload.get("username", f"ig_{ig_user_id}")
            page_id = ""
        else:
            # Facebook Login mode: exchange code on graph.facebook.com and locate IG Business Account
            fb_token_resp = requests.get(
                f"https://graph.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/oauth/access_token",
                params={
                    "client_id": settings.INSTAGRAM_APP_ID,
                    "client_secret": settings.INSTAGRAM_APP_SECRET,
                    "redirect_uri": settings.INSTAGRAM_REDIRECT_URI,
                    "code": code,
                },
                timeout=20,
            )
            if fb_token_resp.status_code >= 400:
                return Response({"detail": "Facebook Login token exchange failed."}, status=status.HTTP_400_BAD_REQUEST)
            fb_data = fb_token_resp.json()
            access_token = fb_data.get("access_token", "")
            expires_at = timezone.now() + timedelta(seconds=int(fb_data.get("expires_in", 60 * 86400)))
            pages_resp = requests.get(
                f"https://graph.facebook.com/{settings.INSTAGRAM_GRAPH_API_VERSION}/me/accounts",
                params={"fields": "id,name,instagram_business_account{id,username}"},
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=20,
            )
            pages = pages_resp.json().get("data", []) if pages_resp.status_code == 200 else []
            linked = next((p for p in pages if p.get("instagram_business_account")), None)
            if not linked:
                return Response(
                    {"detail": "No Instagram Professional account linked to any accessible Facebook Page."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            page_id = linked["id"]
            ig_user_id = linked["instagram_business_account"]["id"]
            username = linked["instagram_business_account"].get("username", f"ig_{ig_user_id}")

        account, _ = InstagramAccount.objects.update_or_create(
            workspace=state_obj.workspace,
            ig_user_id=ig_user_id,
            defaults={
                "page_id": page_id,
                "username": username,
                "login_mode": state_obj.login_mode,
                "status": InstagramAccount.Status.CONNECTED,
                "granted_scopes": settings.INSTAGRAM_OAUTH_SCOPES,
                "token_expires_at": expires_at,
                "can_publish": True,
                "last_verified_at": timezone.now(),
            },
        )
        account.set_access_token(access_token)
        account.save(update_fields=["encrypted_access_token"])
        return Response(InstagramAccountSerializer(account).data)

    def get(self, request):
        return self._exchange(request.user, request.query_params.get("state", ""), request.query_params.get("code", ""))

    def post(self, request):
        return self._exchange(request.user, request.data.get("state", ""), request.data.get("code", ""))


class InstagramAccountsListView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get(self, request):
        raw_ws = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id")
        if raw_ws:
            ws_id = _parse_uuid(raw_ws)
            if not ws_id:
                return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
            qs = InstagramAccount.objects.filter(workspace_id=ws_id, workspace__members__user=request.user)
        else:
            qs = InstagramAccount.objects.filter(workspace__members__user=request.user)
        return Response(InstagramAccountSerializer(qs.distinct(), many=True).data)


class InstagramRefreshTokenView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request, pk):
        account = InstagramAccount.objects.filter(
            id=pk,
            workspace__members__user=request.user,
            workspace__members__role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).first()
        if not account:
            return Response({"detail": "Account not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            InstagramGraphClient(account).refresh_long_lived_token()
            return Response(InstagramAccountSerializer(account).data)
        except InstagramAPIError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class InstagramDisconnectView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def post(self, request, pk):
        account = InstagramAccount.objects.filter(
            id=pk,
            workspace__members__user=request.user,
            workspace__members__role__in=CanEditWorkspace.ALLOWED_WRITE_ROLES,
        ).first()
        if not account:
            return Response({"detail": "Account not found."}, status=status.HTTP_404_NOT_FOUND)
        account.status = InstagramAccount.Status.DISCONNECTED
        account.encrypted_access_token = ""
        account.can_publish = False
        account.save(update_fields=["status", "encrypted_access_token", "can_publish", "updated_at"])
        return Response({"disconnected": True})


urlpatterns = [
    path("connect/", InstagramConnectView.as_view(), name="ig-connect"),
    path("callback/", InstagramCallbackView.as_view(), name="ig-callback"),
    path("accounts/", InstagramAccountsListView.as_view(), name="ig-accounts"),
    path("refresh/<uuid:pk>/", InstagramRefreshTokenView.as_view(), name="ig-refresh"),
    path("disconnect/<uuid:pk>/", InstagramDisconnectView.as_view(), name="ig-disconnect"),
]
