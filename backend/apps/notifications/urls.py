from django.urls import include, path
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from apps.workspaces.permissions import IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = "__all__"


class NotificationViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def get_queryset(self):
        return self.filter_by_workspace(Notification.objects.all())

    @action(detail=True, methods=["post"])
    def mark_read(self, request, pk=None):
        notif = self.get_object()
        notif.is_read = True
        notif.save(update_fields=["is_read", "updated_at"])
        return Response(NotificationSerializer(notif).data)


router = DefaultRouter()
router.register(r"", NotificationViewSet, basename="notification")
urlpatterns = [path("", include(router.urls))]
