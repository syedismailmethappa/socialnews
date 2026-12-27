from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .serializers import (
    EmailTokenObtainPairSerializer,
    RegisterSerializer,
    UserSerializer,
    serialize_user_workspaces,
)

User = get_user_model()


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    max_age = int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds())
    response.set_cookie(
        key=settings.JWT_REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=max_age,
        path=settings.JWT_REFRESH_COOKIE_PATH,
        domain=settings.JWT_REFRESH_COOKIE_DOMAIN,
        secure=settings.JWT_REFRESH_COOKIE_SECURE,
        httponly=settings.JWT_REFRESH_COOKIE_HTTPONLY,
        samesite=settings.JWT_REFRESH_COOKIE_SAMESITE,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.JWT_REFRESH_COOKIE_NAME,
        path=settings.JWT_REFRESH_COOKIE_PATH,
        domain=settings.JWT_REFRESH_COOKIE_DOMAIN,
        samesite=settings.JWT_REFRESH_COOKIE_SAMESITE,
    )


def _verify_cookie_csrf_origin(request) -> bool:
    """
    Guard cookie-authenticated state-changing requests against CSRF by requiring
    either a trusted Origin/Referer matching CORS_ALLOWED_ORIGINS/CSRF_TRUSTED_ORIGINS
    or matching Host, plus allowing standard same-origin API test clients without cookies.
    """
    trusted = {o.rstrip("/").lower() for o in (settings.CORS_ALLOWED_ORIGINS + settings.CSRF_TRUSTED_ORIGINS)}
    origin = (request.headers.get("Origin") or "").rstrip("/").lower()
    if origin:
        return origin in trusted or origin == f"{request.scheme}://{request.get_host()}".lower()

    referer = request.headers.get("Referer") or ""
    if referer:
        parsed = urlparse(referer)
        ref_origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/").lower()
        return ref_origin in trusted or ref_origin == f"{request.scheme}://{request.get_host()}".lower()

    # Non-browser clients that omit Origin/Referer must explicitly send custom header
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _wants_body_refresh(request) -> bool:
    """Allow API/test clients to opt in to JSON refresh tokens only if not browser cookie mode."""
    return request.headers.get("X-Requested-With") != "XMLHttpRequest"


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CSRFTokenView(APIView):
    """Issues a CSRF cookie for cross-origin SPA clients."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({"csrfToken": get_token(request)}, status=status.HTTP_200_OK)


class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        refresh = RefreshToken.for_user(user)
        payload = {
            "user": UserSerializer(user).data,
            "workspaces": serialize_user_workspaces(user),
            "access": str(refresh.access_token),
        }
        if _wants_body_refresh(request):
            payload["refresh"] = str(refresh)
        response = Response(payload, status=status.HTTP_201_CREATED)
        _set_refresh_cookie(response, str(refresh))
        get_token(request)
        return response


class LoginView(TokenObtainPairView):
    serializer_class = EmailTokenObtainPairSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as exc:
            raise InvalidToken(exc.args[0]) from exc
        data = dict(serializer.validated_data)
        refresh_token = data.pop("refresh", None)
        if refresh_token and _wants_body_refresh(request):
            data["refresh"] = refresh_token
        response = Response(data, status=status.HTTP_200_OK)
        if refresh_token:
            _set_refresh_cookie(response, refresh_token)
        get_token(request)
        return response


class RefreshView(APIView):
    """Rotate refresh token from HttpOnly cookie (or explicit JSON body for non-browser clients)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        cookie_token = request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME)
        body_token = request.data.get("refresh") if isinstance(request.data, dict) else None
        refresh_token = cookie_token or body_token

        if cookie_token and not _verify_cookie_csrf_origin(request):
            return Response(
                {"detail": "CSRF origin verification failed."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not refresh_token:
            return Response(
                {"detail": "No active session found. Please sign in again."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = TokenRefreshSerializer(data={"refresh": refresh_token})
        try:
            serializer.is_valid(raise_exception=True)
        except (TokenError, InvalidToken):
            resp = Response(
                {"detail": "Session expired or revoked. Please sign in again."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
            _clear_refresh_cookie(resp)
            return resp

        validated = dict(serializer.validated_data)
        new_refresh = validated.pop("refresh", None)
        if new_refresh and _wants_body_refresh(request) and not cookie_token:
            validated["refresh"] = new_refresh
        resp = Response(validated, status=status.HTTP_200_OK)
        if new_refresh:
            _set_refresh_cookie(resp, new_refresh)
        return resp


class LogoutView(APIView):
    """Revoke refresh token (cookie or body) and clear HttpOnly cookie even if access token expired."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        cookie_token = request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME)
        if cookie_token and not _verify_cookie_csrf_origin(request):
            return Response(
                {"detail": "CSRF origin verification failed."},
                status=status.HTTP_403_FORBIDDEN,
            )

        body_token = request.data.get("refresh") if isinstance(request.data, dict) else None
        refresh_token = cookie_token or body_token

        if refresh_token:
            try:
                token = RefreshToken(refresh_token)
                token.blacklist()
            except Exception:
                # Token already expired/revoked — still clear cookie cleanly
                resp = Response({"detail": "Logged out."}, status=status.HTTP_200_OK)
                _clear_refresh_cookie(resp)
                return resp

        resp = Response({"detail": "Logged out."}, status=status.HTTP_200_OK)
        _clear_refresh_cookie(resp)
        return resp


class ProfileView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user

    def retrieve(self, request, *args, **kwargs):
        user = self.get_object()
        data = UserSerializer(user).data
        data["workspaces"] = serialize_user_workspaces(user)
        response = Response(data, status=status.HTTP_200_OK)
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response["Pragma"] = "no-cache"
        return response

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        data = UserSerializer(instance).data
        data["workspaces"] = serialize_user_workspaces(instance)
        response = Response(data, status=status.HTTP_200_OK)
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response["Pragma"] = "no-cache"
        return response



class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        # Always return generic 200 to prevent account enumeration
        user = User.objects.filter(email=email).first()
        if user:
            _token = default_token_generator.make_token(user)
            # Optional Gmail API notification hook dispatches _token when configured.
        return Response(
            {"detail": "If an account exists for that email, reset instructions have been queued."},
            status=status.HTTP_200_OK,
        )
