import uuid
from django.conf import settings
from django.urls import include, path
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from rest_framework.views import APIView
from apps.ai_agents.services import generate_video_script
from apps.automation.models import AutomationJob
from apps.news.models import NewsArticle
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .models import VideoProject, VideoScene, VoiceConfiguration


class VideoSceneSerializer(serializers.ModelSerializer):
    class Meta:
        model = VideoScene
        fields = "__all__"


class VideoProjectSerializer(serializers.ModelSerializer):
    scenes = VideoSceneSerializer(many=True, read_only=True)
    output_media_url = serializers.CharField(source="output_media.url", read_only=True, default="")
    voice_name = serializers.CharField(source="voice_config.name", read_only=True, default="")

    class Meta:
        model = VideoProject
        fields = "__all__"
        extra_kwargs = {"workspace": {"required": False}}


class VoiceConfigurationSerializer(serializers.ModelSerializer):
    class Meta:
        model = VoiceConfiguration
        fields = "__all__"
        extra_kwargs = {"workspace": {"required": False}}


class VoiceConfigurationViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = VoiceConfigurationSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(VoiceConfiguration.objects.all()).order_by("language", "name")


class VideoSceneAccessPermission(permissions.BasePermission):
    """Restrict VideoScene edits/reads to members/editors of the parent VideoProject's workspace."""

    def has_object_permission(self, request, view, obj):
        from apps.workspaces.models import WorkspaceMember
        roles = (
            WorkspaceMember.Role.values
            if request.method in permissions.SAFE_METHODS
            else [WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR]
        )
        return WorkspaceMember.objects.filter(
            workspace_id=obj.project.workspace_id,
            user=request.user,
            role__in=roles,
        ).exists()


class VideoSceneViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = VideoSceneSerializer
    permission_classes = [permissions.IsAuthenticated, VideoSceneAccessPermission]

    def get_queryset(self):
        ws_ids = list(self.get_workspace_ids())
        return VideoScene.objects.select_related("project").filter(project__workspace_id__in=ws_ids).order_by("order_index")

    def perform_create(self, serializer):
        project = serializer.validated_data["project"]
        self.resolve_workspace(explicit_workspace=project.workspace, require_write_role=True)
        serializer.save()


class VoicePreviewView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember]

    def post(self, request):
        text = (request.data.get("text") or "NewsPilot AI daily briefing preview.").strip()[:240]
        voice_id = (request.data.get("voice_id") or "en-IN-NeerjaNeural").strip()
        provider = settings.TTS_PROVIDER
        return Response({
            "provider": provider,
            "voice_id": voice_id,
            "preview_text": text,
            "notice": (
                "Edge TTS is configured for development/testing preview only. "
                "Run voice synthesis via local worker or GitHub Actions runner."
            ),
        })


class VideoProjectViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = VideoProjectSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]

    def get_queryset(self):
        return self.filter_by_workspace(
            VideoProject.objects.select_related("output_media", "voice_config").prefetch_related("scenes")
        ).order_by("-created_at")

    def perform_update(self, serializer):
        serializer.save(workspace=serializer.instance.workspace)

    @action(detail=False, methods=["post"])
    def generate(self, request):
        workspace = self.resolve_workspace(require_write_role=True)
        article_ids = request.data.get("article_ids", [])
        language = request.data.get("language", "en")
        target_seconds = min(
            int(request.data.get("target_duration_seconds", 30)),
            settings.MAX_VIDEO_DURATION_SECONDS,
        )
        today_count = VideoProject.objects.filter(
            workspace=workspace,
            created_at__date=timezone.now().date(),
        ).count()
        if today_count >= settings.MAX_VIDEOS_DAILY:
            return Response(
                {"detail": f"Daily free-tier video limit reached ({settings.MAX_VIDEOS_DAILY}/day)."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        articles = list(NewsArticle.objects.filter(id__in=article_ids, workspace=workspace))
        if not articles:
            return Response({"detail": "Select at least one approved article."}, status=status.HTTP_400_BAD_REQUEST)
        script = generate_video_script(workspace, articles, language=language, target_seconds=target_seconds)
        project = VideoProject.objects.create(
            workspace=workspace,
            title=request.data.get("title") or articles[0].title[:180],
            video_type=request.data.get("video_type", "single"),
            language=language,
            target_duration_seconds=target_seconds,
            opening_hook=script.opening_hook,
            narration_script=script.narration_script,
            status=VideoProject.Status.QUEUED,
        )
        project.source_articles.set(articles)
        for idx, s in enumerate(script.scenes, start=1):
            VideoScene.objects.create(
                project=project,
                order_index=idx,
                headline=s.headline,
                on_screen_text=s.on_screen_text,
                narration_text=s.narration_text,
                visual_instruction=s.visual_instruction,
                duration_seconds=s.duration_seconds,
                source_credit=s.source_credit,
            )
        return Response(VideoProjectSerializer(project).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def render(self, request, pk=None):
        project = self.get_object()
        job = AutomationJob.objects.create(
            workspace=project.workspace,
            job_type=AutomationJob.JobType.RENDER_VIDEO,
            payload={"video_project_id": str(project.id)},
            idempotency_key=f"render-video-{project.id}-{uuid.uuid4().hex[:8]}",
            run_after=timezone.now(),
        )
        project.status = VideoProject.Status.QUEUED
        project.save(update_fields=["status", "updated_at"])
        return Response({"queued": True, "job_id": str(job.id), "project_status": project.status})

    @action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        project = self.get_object()
        return Response({
            "id": str(project.id),
            "status": project.status,
            "progress_percent": project.progress_percent,
            "error_message": project.error_message,
            "ffprobe_report": project.ffprobe_report,
        })


router = DefaultRouter()
router.register(r"voices", VoiceConfigurationViewSet, basename="voice-config")
router.register(r"scenes", VideoSceneViewSet, basename="video-scene")
router.register(r"", VideoProjectViewSet, basename="video-project")
urlpatterns = [
    path("voice-preview/", VoicePreviewView.as_view(), name="voice-preview"),
    path("", include(router.urls)),
]

