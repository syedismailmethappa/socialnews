from __future__ import annotations

import io
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import cloudinary.uploader
from django.db.models import Q
from django.http import HttpResponse
from django.urls import include, path
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter

from apps.media.models import MediaAsset
from apps.media.urls import MediaAssetSerializer, _configure_cloudinary
from apps.news.classifier import classify_article, get_verification_kicker
from apps.news.models import NewsArticle, NewsSummary
from apps.publishing.models import ContentDraft
from apps.workspaces.models import BrandKit, WorkspaceMember
from apps.workspaces.permissions import WorkspaceScopedQuerySetMixin

from .font_engine import FontRenderingError, get_font_diagnostics
from .models import ContentTemplate, TemplateVersion
from .presets import (
    ensure_system_presets,
    select_preset_for_category,
    validate_template_canvas_customization,
)
from .renderer import render_news_graphic


def _parse_uuid(value: object) -> uuid.UUID | None:
    if value is None or value == "":
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return None


class TemplateAccessPermission(permissions.BasePermission):
    """Allow reading system presets; restrict creates/edits to owning workspace Editors/Admins/Owners."""

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        from apps.workspaces.permissions import _extract_request_workspaces, _parse_uuid

        raw_header, raw_body = _extract_request_workspaces(request)
        header_ws = _parse_uuid(raw_header) if raw_header else None
        body_ws = _parse_uuid(raw_body) if raw_body else None
        if raw_header and not header_ws:
            return False
        if raw_body and not body_ws:
            return False
        if header_ws and body_ws and header_ws != body_ws:
            return False
        target_ws = body_ws or header_ws
        if not target_ws:
            return True
        return WorkspaceMember.objects.filter(
            workspace_id=target_ws,
            user=request.user,
            role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR],
        ).exists()

    def has_object_permission(self, request, view, obj):
        action_name = getattr(view, "action", None)
        if request.method in permissions.SAFE_METHODS and obj.is_system_preset:
            return True
        if action_name in {"render", "preview", "generate", "generate_with_template", "versions"} and obj.is_system_preset:
            return True
        if action_name in {"activate", "rollback"}:
            # Activation and rollback strictly require Owner or Admin membership in the workspace.
            if obj.workspace_id is not None:
                return WorkspaceMember.objects.filter(
                    workspace_id=obj.workspace_id,
                    user=request.user,
                    role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN],
                ).exists()
            # System preset activation requires Owner/Admin in the explicitly targeted workspace header.
            from apps.workspaces.permissions import _extract_request_workspaces

            raw_header, raw_body = _extract_request_workspaces(request)
            ws_id = _parse_uuid(raw_body or raw_header)
            if not ws_id:
                return False
            return WorkspaceMember.objects.filter(
                workspace_id=ws_id,
                user=request.user,
                role__in=[WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN],
            ).exists()
        if obj.workspace_id is None:
            return False
        roles = (
            WorkspaceMember.Role.values
            if request.method in permissions.SAFE_METHODS
            else [WorkspaceMember.Role.OWNER, WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR]
        )
        return WorkspaceMember.objects.filter(
            workspace_id=obj.workspace_id,
            user=request.user,
            role__in=roles,
        ).exists()


class ContentTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContentTemplate
        fields = "__all__"
        read_only_fields = ("id", "is_system_preset", "version", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}


class TemplateVersionSerializer(serializers.ModelSerializer):
    created_by_email = serializers.CharField(source="created_by.email", read_only=True, default="")

    class Meta:
        model = TemplateVersion
        fields = ("id", "version_number", "canvas_json", "change_note", "created_by", "created_by_email", "created_at")


def _format_ist_date(dt: datetime | None, timezone_name: str = "Asia/Kolkata") -> str:
    if dt is None:
        return datetime.now(ZoneInfo(timezone_name)).strftime("%d %b %Y")
    try:
        tz = ZoneInfo(timezone_name)
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return dt.astimezone(tz).strftime("%d %b %Y")


def _brand_kit_dict(workspace) -> dict:
    bk = BrandKit.objects.filter(workspace=workspace).first()
    if not bk:
        return {
            "brand_name": workspace.name,
            "instagram_username": "",
            "logo_url": "",
            "primary_color": "#090D16",
            "secondary_color": "#151E30",
            "accent_color": "#3B82F6",
            "background_color": "#0F1624",
            "headline_font": "Plus Jakarta Sans",
            "body_font": "DM Sans",
        }
    return {
        "brand_name": bk.brand_name or workspace.name,
        "instagram_username": bk.instagram_username,
        "logo_url": bk.logo_url,
        "primary_color": bk.primary_color,
        "secondary_color": bk.secondary_color,
        "accent_color": bk.accent_color,
        "background_color": bk.background_color,
        "headline_font": bk.headline_font,
        "body_font": bk.body_font,
    }


def _build_article_graphic_context(
    article: NewsArticle,
    language: str,
    workspace,
    overrides: dict | None = None,
) -> tuple[dict, list[str]]:
    """Build real graphic text context from NewsArticle + NewsSummary + BrandKit (never placeholders)."""
    warnings: list[str] = []
    summary_obj = (
        NewsSummary.objects.filter(article=article, language=language).first()
        or NewsSummary.objects.filter(article=article, language="en").first()
    )
    if summary_obj and summary_obj.language != language:
        warnings.append(
            f"No saved {language.upper()} AI summary found; fell back to saved {summary_obj.language.upper()} summary."
        )
    elif not summary_obj:
        warnings.append(
            f"No saved {language.upper()} AI summary found; populated directly from article title and excerpt."
        )

    bk = _brand_kit_dict(workspace)
    source_obj = article.primary_source
    classification = classify_article(
        title=article.title,
        excerpt=article.excerpt,
        canonical_url=article.canonical_url,
        source_name=article.publisher_name or (source_obj.name if source_obj else ""),
        source_url=source_obj.url if source_obj else "",
        source_category=article.category,
        source_region=article.region,
    )
    resolved_category = classification["category"]
    resolved_region = classification["region"]

    badge_label = resolved_category.replace("_", " ").upper()
    if language == "ta":
        from apps.videos.tamil_narration import localize_tamil_category

        badge_label = localize_tamil_category(resolved_category)

    context = {
        "headline": (summary_obj.headline if summary_obj and summary_obj.headline else article.title),
        "summary": (summary_obj.summary if summary_obj and summary_obj.summary else article.excerpt),
        "category": resolved_category,
        "region": resolved_region,
        "badge": badge_label,
        "kicker": get_verification_kicker(article),
        "date": _format_ist_date(article.published_at, workspace.timezone),
        "source": article.publisher_name or "Verified Source",
        "brand_name": bk["brand_name"],
        "logo_url": bk["logo_url"],
    }
    if overrides and isinstance(overrides, dict):
        for key in ("headline", "summary", "category", "region", "badge", "kicker", "date", "source", "brand_name", "logo_url"):
            if key in overrides and overrides[key] is not None and str(overrides[key]).strip() != "":
                context[key] = str(overrides[key]).strip()
    return context, warnings


class ContentTemplateViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = ContentTemplateSerializer
    permission_classes = [permissions.IsAuthenticated, TemplateAccessPermission]

    def get_queryset(self):
        ensure_system_presets()
        ws_ids = list(self.get_workspace_ids())
        raw_ws = self.request.headers.get("X-Workspace-Id") or self.request.query_params.get("workspace_id")
        if raw_ws:
            from apps.workspaces.permissions import _parse_uuid

            requested_ws = _parse_uuid(raw_ws)
            if not requested_ws or requested_ws not in ws_ids:
                return ContentTemplate.objects.none()
            return ContentTemplate.objects.filter(
                Q(workspace_id=requested_ws) | Q(is_system_preset=True)
            ).distinct().order_by("-is_system_preset", "name")
        return ContentTemplate.objects.filter(
            Q(workspace_id__in=ws_ids) | Q(is_system_preset=True)
        ).distinct().order_by("-is_system_preset", "name")

    def perform_create(self, serializer):
        from rest_framework.exceptions import ValidationError

        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        raw_canvas = serializer.validated_data.get("canvas_json") or {}
        try:
            validated_canvas = validate_template_canvas_customization(raw_canvas)
        except ValueError as exc:
            raise ValidationError({"canvas_json": str(exc)}) from exc
        # New custom templates start inactive by default until explicitly activated by Owner/Admin.
        is_active = bool(serializer.validated_data.get("is_active", False))
        instance = serializer.save(
            workspace=workspace,
            is_system_preset=False,
            is_active=is_active,
            canvas_json=validated_canvas,
            version=1,
        )
        TemplateVersion.objects.create(
            template=instance,
            version_number=instance.version,
            canvas_json=instance.canvas_json,
            change_note=str(self.request.data.get("change_note") or "Created via Template Studio")[:255],
            created_by=self.request.user,
        )

    def perform_update(self, serializer):
        from rest_framework.exceptions import PermissionDenied, ValidationError

        if serializer.instance.is_system_preset:
            raise PermissionDenied("System presets cannot be modified directly. Save a workspace copy instead.")
        raw_canvas = serializer.validated_data.get("canvas_json", serializer.instance.canvas_json or {})
        try:
            validated_canvas = validate_template_canvas_customization(raw_canvas)
        except ValueError as exc:
            raise ValidationError({"canvas_json": str(exc)}) from exc
        instance = serializer.save(
            workspace=serializer.instance.workspace,
            is_system_preset=False,
            canvas_json=validated_canvas,
            version=serializer.instance.version + 1,
        )
        TemplateVersion.objects.create(
            template=instance,
            version_number=instance.version,
            canvas_json=instance.canvas_json,
            change_note=str(self.request.data.get("change_note") or "Updated via Template Studio")[:255],
            created_by=self.request.user,
        )

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        """Toggle template activation for future renders only (Owner/Admin only)."""
        template = self.get_object()
        next_active = bool(request.data.get("is_active", True))
        template.is_active = next_active
        template.save(update_fields=["is_active", "updated_at"])
        return Response(
            {
                "id": str(template.id),
                "name": template.name,
                "is_active": template.is_active,
                "applies_to": "future_content_only",
            }
        )

    @action(detail=True, methods=["post"])
    def rollback(self, request, pk=None):
        """Restore a previous TemplateVersion snapshot for future renders only (Owner/Admin only)."""
        template = self.get_object()
        if template.is_system_preset:
            return Response(
                {"detail": "System presets cannot be rolled back directly."},
                status=status.HTTP_403_FORBIDDEN,
            )
        raw_version = request.data.get("version_number")
        try:
            target_num = int(raw_version)
        except (TypeError, ValueError):
            return Response(
                {"detail": "version_number must be an integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        target_version = template.versions.filter(version_number=target_num).first()
        if not target_version:
            return Response(
                {"detail": f"Template version {target_num} not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            validated_canvas = validate_template_canvas_customization(target_version.canvas_json or {})
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        template.canvas_json = validated_canvas
        template.version = template.version + 1
        template.save(update_fields=["canvas_json", "version", "updated_at"])
        TemplateVersion.objects.create(
            template=template,
            version_number=template.version,
            canvas_json=validated_canvas,
            change_note=f"Rolled back to v{target_num}",
            created_by=request.user,
        )
        return Response(
            {
                "template": ContentTemplateSerializer(template).data,
                "rolled_back_to": target_num,
                "new_version": template.version,
                "applies_to": "future_content_only",
            }
        )

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        template = self.get_object()
        qs = template.versions.select_related("created_by").order_by("-version_number")
        return Response(TemplateVersionSerializer(qs, many=True).data)

    @action(detail=False, methods=["get"], url_path="font-status")
    def font_status(self, request):
        return Response(get_font_diagnostics())

    @action(detail=True, methods=["post"])
    def render(self, request, pk=None):
        template = self.get_object()
        merged_canvas = dict(template.canvas_json or {})
        incoming_canvas = request.data.get("canvas_json")
        if isinstance(incoming_canvas, dict):
            merged_canvas.update(incoming_canvas)

        brand_kit = request.data.get("brand_kit") if isinstance(request.data.get("brand_kit"), dict) else {}
        context = request.data.get("context") if isinstance(request.data.get("context"), dict) else {}
        format_key = str(request.data.get("format") or template.format or "1080x1350")
        language = str(request.data.get("language") or template.language or "en")

        try:
            png_bytes, meta = render_news_graphic(
                format_key=format_key,
                context=context,
                language=language,
                brand_accent=str(request.data.get("brand_accent") or merged_canvas.get("accentColor") or "#3B82F6"),
                canvas_json=merged_canvas,
                brand_kit=brand_kit,
            )
        except FontRenderingError as exc:
            return Response({"detail": str(exc), "font_diagnostics": get_font_diagnostics()}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

        resp = HttpResponse(png_bytes, content_type="image/png")
        resp["X-Image-Width"] = str(meta["width"])
        resp["X-Image-Height"] = str(meta["height"])
        resp["X-Layout-Variant"] = meta["layout_variant"]
        resp["X-Shaping-Engine"] = meta["shaping_engine"]
        resp["X-Overflow-Warning"] = "true" if meta["overflow_detected"] else "false"
        resp["Access-Control-Expose-Headers"] = "X-Image-Width, X-Image-Height, X-Layout-Variant, X-Shaping-Engine, X-Overflow-Warning"
        return resp

    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        return self.render(request, pk=pk)

    def _run_generate(self, request, explicit_template: ContentTemplate | None = None):
        workspace = self.resolve_workspace(require_write_role=True)
        article_id = request.data.get("article_id")
        if not article_id:
            return Response({"detail": "article_id is required to generate a news graphic."}, status=status.HTTP_400_BAD_REQUEST)

        article_uuid = _parse_uuid(article_id)
        article = (
            NewsArticle.objects.filter(id=article_uuid, workspace=workspace).first()
            if article_uuid
            else None
        )
        if not article:
            return Response({"detail": "Article not found in this workspace."}, status=status.HTTP_404_NOT_FOUND)

        # Editorial safety rule: sensitive unapproved articles require explicit human approval
        if article.is_sensitive and article.editorial_status != NewsArticle.EditorialStatus.APPROVED:
            return Response(
                {
                    "detail": (
                        "Sensitive news story requires explicit human editor approval before "
                        "generating a graphic. Approve the article in Editorial Newsroom first."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        language = str(request.data.get("language") or article.language or "en").lower()
        if language not in {"en", "ta", "hi"}:
            language = "en"

        brand_kit = _brand_kit_dict(workspace)
        overrides = request.data.get("overrides") if isinstance(request.data.get("overrides"), dict) else {}
        context, warnings = _build_article_graphic_context(article, language, workspace, overrides=overrides)

        # Persist corrected classification if the article was previously misclassified (e.g., BBC World -> India)
        if context["category"] != article.category or context["region"] != article.region:
            article.category = context["category"]
            article.region = context["region"]
            article.save(update_fields=["category", "region", "updated_at"])

        template = explicit_template
        template_id = request.data.get("template_id")
        if template is None and template_id:
            template_uuid = _parse_uuid(template_id)
            if template_uuid is not None:
                template = ContentTemplate.objects.filter(
                    Q(id=template_uuid) & (Q(workspace=workspace) | Q(is_system_preset=True))
                ).first()
        if template is None:
            template = select_preset_for_category(context["category"])
        if template is None:
            return Response({"detail": "No news template available."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        merged_canvas = dict(template.canvas_json or {})
        incoming_canvas = request.data.get("canvas_json")
        if isinstance(incoming_canvas, dict):
            merged_canvas.update(incoming_canvas)

        format_key = str(request.data.get("format") or template.format or "1080x1350")
        try:
            png_bytes, meta = render_news_graphic(
                format_key=format_key,
                context=context,
                language=language,
                brand_accent=str(merged_canvas.get("accentColor") or brand_kit.get("accent_color") or "#3B82F6"),
                canvas_json=merged_canvas,
                brand_kit=brand_kit,
            )
        except FontRenderingError as exc:
            return Response(
                {"detail": str(exc), "font_diagnostics": get_font_diagnostics()},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        if meta["overflow_detected"]:
            warnings.append("Long headline or summary was auto-fitted and clipped with ellipsis inside safe margins.")

        upload_requested = bool(request.data.get("upload_to_cloudinary", True))
        if not upload_requested:
            resp = HttpResponse(png_bytes, content_type="image/png")
            resp["X-Image-Width"] = str(meta["width"])
            resp["X-Image-Height"] = str(meta["height"])
            resp["X-Template-Name"] = template.name
            resp["X-Overflow-Warning"] = "true" if meta["overflow_detected"] else "false"
            resp["Access-Control-Expose-Headers"] = "X-Image-Width, X-Image-Height, X-Template-Name, X-Overflow-Warning"
            return resp

        if not _configure_cloudinary():
            return Response(
                {
                    "detail": (
                        "Cloudinary credentials (CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET) "
                        "are not configured on the backend. Graphic was rendered successfully but not uploaded."
                    ),
                    "rendered_dimensions": {"width": meta["width"], "height": meta["height"]},
                    "template_id": str(template.id),
                    "template_name": template.name,
                    "warnings": warnings,
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        upload_buf = io.BytesIO(png_bytes)
        upload_buf.name = f"newspilot-{article.id}-{language}.png"
        result = cloudinary.uploader.upload(
            upload_buf,
            resource_type="image",
            folder=f"newspilot_ai/{workspace.id}/graphics",
            format="png",
        )

        attribution = f"Source: {context['source']} | Article: {article.id} | Lang: {language.upper()} | Template: {template.name}"
        asset = MediaAsset.objects.create(
            workspace=workspace,
            title=f"{context['headline'][:120]} ({language.upper()})",
            asset_type=MediaAsset.AssetType.IMAGE,
            asset_role=MediaAsset.AssetRole.TEMPLATE,
            is_generated_output=True,
            is_rights_verified=False,
            source_provider="template_renderer",
            url=result["secure_url"],
            storage_provider="cloudinary",
            storage_public_id=result.get("public_id", ""),
            mime_type="image/png",
            file_size_bytes=len(png_bytes),
            width=int(result.get("width") or meta["width"]),
            height=int(result.get("height") or meta["height"]),
            is_ai_generated=True,
            license_name="Generated Editorial Graphic",
            attribution_text=attribution,
            uploaded_by=request.user,
        )

        # Link MediaAsset to NewsArticle via a DRAFT ContentDraft (never auto-published!)
        draft = ContentDraft.objects.create(
            workspace=workspace,
            title=f"Graphic: {context['headline'][:150]}",
            post_type=ContentDraft.PostType.IMAGE,
            language=language,
            caption=context["summary"],
            hashtags=[],
            source_attribution=f"Source: {context['source']}",
            status=ContentDraft.Status.DRAFT,
        )
        draft.articles.add(article)
        draft.media_assets.add(asset)

        return Response(
            {
                "media_asset": MediaAssetSerializer(asset).data,
                "draft_id": str(draft.id),
                "article_id": str(article.id),
                "template_id": str(template.id),
                "template_name": template.name,
                "classified_category": context["category"],
                "classified_region": context["region"],
                "kicker": context["kicker"],
                "shaping_engine": meta["shaping_engine"],
                "dimensions": {"width": meta["width"], "height": meta["height"]},
                "overflow_detected": meta["overflow_detected"],
                "warnings": warnings,
                "auto_published": False,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["post"])
    def generate(self, request):
        return self._run_generate(request, explicit_template=None)

    @action(detail=True, methods=["post"], url_path="generate")
    def generate_with_template(self, request, pk=None):
        template = self.get_object()
        return self._run_generate(request, explicit_template=template)


router = DefaultRouter()
router.register(r"", ContentTemplateViewSet, basename="content-template")
urlpatterns = [path("", include(router.urls))]
