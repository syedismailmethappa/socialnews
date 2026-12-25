"""Root URL configuration for NewsPilot AI backend."""
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from apps.core.views import HealthCheckView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", HealthCheckView.as_view(), name="health-check"),
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
    # API v1 — IMPORTANT: register more specific /news/sources/ BEFORE /news/
    # so DefaultRouter's <pk> pattern does not swallow "sources".
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/workspaces/", include("apps.workspaces.urls")),
    path("api/v1/news/sources/", include("apps.sources.urls")),
    path("api/v1/news/", include("apps.news.urls")),
    path("api/v1/templates/", include("apps.templates.urls")),
    path("api/v1/media/", include("apps.media.urls")),
    path("api/v1/videos/", include("apps.videos.urls")),
    path("api/v1/instagram/", include("apps.instagram.urls")),
    path("api/v1/publishing/", include("apps.publishing.urls")),
    path("api/v1/automation/", include("apps.automation.urls")),
    path("api/v1/analytics/", include("apps.analytics.urls")),
    path("api/v1/notifications/", include("apps.notifications.urls")),
]
