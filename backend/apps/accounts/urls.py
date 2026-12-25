from django.urls import path
from .views import (
    CSRFTokenView,
    LoginView,
    LogoutView,
    PasswordResetRequestView,
    ProfileView,
    RefreshView,
    RegisterView,
)

urlpatterns = [
    path("csrf/", CSRFTokenView.as_view(), name="auth-csrf"),
    path("register/", RegisterView.as_view(), name="auth-register"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("refresh/", RefreshView.as_view(), name="auth-refresh"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("password-reset/", PasswordResetRequestView.as_view(), name="auth-password-reset"),
    path("profile/", ProfileView.as_view(), name="auth-profile"),
]
