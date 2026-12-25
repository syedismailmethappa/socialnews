from pathlib import Path
import cloudinary
import cloudinary.uploader
from django.conf import settings
from django.urls import include, path
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .models import MediaAsset

ALLOWED_MIME_PREFIXES = ("image/", "video/", "audio/")
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".mp3", ".aac", ".wav", ".m4a"}


def _configure_cloudinary() -> bool:
    if not (settings.CLOUDINARY_CLOUD_NAME and settings.CLOUDINARY_API_KEY and settings.CLOUDINARY_API_SECRET):
        return False
    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        secure=True,
    )
    return True


class MediaAssetSerializer(serializers.ModelSerializer):
    linked_article_ids = serializers.SerializerMethodField()
    linked_draft_ids = serializers.SerializerMethodField()
    source_attribution = serializers.SerializerMethodField()

    class Meta:
        model = MediaAsset
        fields = "__all__"
        read_only_fields = ("id", "uploaded_by", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}

    def get_linked_article_ids(self, obj) -> list[str]:
        ids: list[str] = []
        seen: set[str] = set()
        for draft in obj.drafts.all():
            for art in draft.articles.all():
                aid = str(art.id)
                if aid not in seen:
                    seen.add(aid)
                    ids.append(aid)
        return ids

    def get_linked_draft_ids(self, obj) -> list[str]:
        return [str(d.id) for d in obj.drafts.all()]

    def get_source_attribution(self, obj) -> str:
        return obj.attribution_text or ""


class MediaAssetViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = MediaAssetSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]
    filterset_fields = ("asset_type", "is_ai_generated")
    search_fields = ("title", "attribution_text")

    def get_queryset(self):
        return (
            self.filter_by_workspace(MediaAsset.objects.all())
            .prefetch_related("drafts__articles")
            .order_by("-created_at")
        )

    def perform_create(self, serializer):
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        serializer.save(workspace=workspace, uploaded_by=self.request.user)

    def perform_update(self, serializer):
        serializer.save(workspace=serializer.instance.workspace)

    def perform_destroy(self, instance):
        if instance.storage_public_id and _configure_cloudinary():
            resource_type = "video" if instance.asset_type in {"video", "audio"} else "image"
            try:
                cloudinary.uploader.destroy(instance.storage_public_id, resource_type=resource_type)
            except Exception:
                pass
        instance.delete()

    @action(detail=False, methods=["post"])
    def upload(self, request):
        workspace = self.resolve_workspace(require_write_role=True)
        upload_file = request.FILES.get("file")
        if not upload_file:
            return Response({"detail": "No file provided."}, status=status.HTTP_400_BAD_REQUEST)
        if upload_file.size > settings.MAX_UPLOAD_SIZE_BYTES:
            return Response({"detail": "File exceeds maximum allowed size (100 MB)."}, status=status.HTTP_400_BAD_REQUEST)
        ext = Path(upload_file.name).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS or not (upload_file.content_type or "").startswith(ALLOWED_MIME_PREFIXES):
            return Response({"detail": "Unsupported media file extension or MIME type."}, status=status.HTTP_400_BAD_REQUEST)
        if not _configure_cloudinary():
            return Response(
                {"detail": "Cloudinary credentials (CLOUD_NAME, API_KEY, API_SECRET) are not configured on the backend."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        result = cloudinary.uploader.upload(upload_file, resource_type="auto", folder="newspilot_ai")
        asset = MediaAsset.objects.create(
            workspace=workspace,
            title=request.data.get("title") or upload_file.name,
            asset_type=request.data.get("asset_type", "image"),
            url=result["secure_url"],
            storage_public_id=result.get("public_id", ""),
            mime_type=upload_file.content_type or "",
            file_size_bytes=upload_file.size,
            width=result.get("width"),
            height=result.get("height"),
            duration_seconds=result.get("duration"),
            license_name=request.data.get("license_name", "Workspace Upload"),
            attribution_text=request.data.get("attribution_text", ""),
            uploaded_by=request.user,
        )
        return Response(MediaAssetSerializer(asset).data, status=status.HTTP_201_CREATED)



router = DefaultRouter()
router.register(r"", MediaAssetViewSet, basename="media-asset")
urlpatterns = [path("", include(router.urls))]
