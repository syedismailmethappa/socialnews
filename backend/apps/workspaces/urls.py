from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .views import BrandKitViewSet, WorkspaceMemberViewSet, WorkspaceViewSet

router = DefaultRouter()
router.register(r"members", WorkspaceMemberViewSet, basename="workspace-member")
router.register(r"brand-kits", BrandKitViewSet, basename="brand-kit")
router.register(r"", WorkspaceViewSet, basename="workspace")

urlpatterns = [path("", include(router.urls))]
