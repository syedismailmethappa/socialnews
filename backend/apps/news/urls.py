from datetime import datetime, timezone as dt_timezone
from pathlib import Path
import cloudinary.uploader
from django.urls import include, path
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from apps.ai_agents.services import (
    IMAGE_STATUS_LABELS,
    collect_news_for_source,
    compute_article_image_status,
    is_aggregator_article_url,
    is_direct_publisher_feed_url,
    rank_daily_headlines,
    resolve_article_image,
    summarize_article_with_gemini,
    verify_article,
)
from apps.analytics.models import AuditLog
from apps.core.security import validate_external_url
from apps.media.models import MediaAsset
from apps.media.urls import _configure_cloudinary
from apps.publishing.daily_reels import get_ist_date
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin, _parse_uuid
from .models import DailyNewsSelection, NewsArticle, NewsArticleSource, NewsSummary, NewsVerification
from .rights import (
    IMAGE_LICENSE_TYPES,
    apply_image_change_invalidation,
    get_article_effective_rights_status,
    get_article_rights_label,
    record_image_audit,
    sync_article_to_video_projects,
    validate_permission_evidence,
)

ALLOWED_EDITORIAL_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_EDITORIAL_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp"}
MAX_EDITORIAL_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_EDITORIAL_IMAGE_PIXELS = 40_000_000


class NewsSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsSummary
        fields = "__all__"


class NewsVerificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsVerification
        fields = "__all__"


class NewsArticleSourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = NewsArticleSource
        fields = ("id", "publisher_name", "url", "headline", "published_at", "supports_primary_claim")


class NewsArticleSerializer(serializers.ModelSerializer):
    summaries = NewsSummarySerializer(many=True, read_only=True)
    verification = NewsVerificationSerializer(read_only=True)
    corroborating_sources = NewsArticleSourceSerializer(many=True, read_only=True)
    effective_image_status = serializers.SerializerMethodField()
    image_status_label = serializers.SerializerMethodField()
    effective_image_rights_status = serializers.SerializerMethodField()
    image_rights_label = serializers.SerializerMethodField()
    image_rights_approved_by_email = serializers.SerializerMethodField()
    text_only_approved_by_email = serializers.SerializerMethodField()
    image_rights_audit = serializers.SerializerMethodField()
    visual_label_ta = serializers.SerializerMethodField()

    class Meta:
        model = NewsArticle
        fields = "__all__"
        read_only_fields = (
            "id",
            "content_hash",
            "image_rights_status",
            "image_rights_approved_by",
            "image_rights_approved_at",
            "image_permission_evidence",
            "image_verification_evidence",
            "image_auto_approved",
            "image_visual_type",
            "image_media_type",
            "image_download_tracking_url",
            "image_attribution_url",
            "image_search_metadata",
            "image_source_page_url",
            "image_license_url",
            "image_license_type",
            "image_rights_note",
            "text_only_approved",
            "text_only_approved_by",
            "text_only_approved_at",
            "text_only_reason",
            "image_updated_at",
            "created_at",
            "updated_at",
        )
        extra_kwargs = {"workspace": {"required": False}}

    def get_visual_label_ta(self, obj: NewsArticle) -> str:
        from .rights import get_visual_label_ta

        return get_visual_label_ta(getattr(obj, "image_visual_type", "actual"))

    def get_effective_image_status(self, obj: NewsArticle) -> str:
        eff_rights = get_article_effective_rights_status(obj)
        if eff_rights == "text_only_approved":
            return "text_only_approved"
        if eff_rights == "rejected":
            return "rights_rejected"
        if eff_rights == "authorized":
            return "available"
        if eff_rights == "rights_pending":
            return "rights_pending"
        stored = (getattr(obj, "image_status", "") or "").strip()
        if stored in IMAGE_STATUS_LABELS:
            return stored
        return compute_article_image_status(
            article_url=obj.canonical_url,
            image_url=obj.image_url,
            image_license=obj.image_license,
        )

    def get_image_status_label(self, obj: NewsArticle) -> str:
        key = self.get_effective_image_status(obj)
        if key == "text_only_approved":
            return "Text-only approved"
        if key == "rights_rejected":
            return "Image rights rejected"
        return IMAGE_STATUS_LABELS.get(key, "Manual photo required")

    def get_effective_image_rights_status(self, obj: NewsArticle) -> str:
        return get_article_effective_rights_status(obj)

    def get_image_rights_label(self, obj: NewsArticle) -> str:
        return get_article_rights_label(obj)

    def get_image_rights_approved_by_email(self, obj: NewsArticle) -> str:
        user = getattr(obj, "image_rights_approved_by", None)
        return user.email if user else ""

    def get_text_only_approved_by_email(self, obj: NewsArticle) -> str:
        user = getattr(obj, "text_only_approved_by", None)
        return user.email if user else ""

    def get_image_rights_audit(self, obj: NewsArticle) -> list[dict]:
        logs = (
            AuditLog.objects.select_related("actor")
            .filter(
                workspace_id=obj.workspace_id,
                target_type="news_article",
                target_id=str(obj.id),
                action__startswith="news_",
            )
            .order_by("-created_at")[:10]
        )
        return [
            {
                "id": str(log.id),
                "action": log.action,
                "actor_email": log.actor.email if log.actor else "",
                "details": log.details if isinstance(log.details, dict) else {},
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in logs
        ]


class NewsArticleViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = NewsArticleSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]
    filterset_fields = ("category", "language", "verification_status", "editorial_status", "is_duplicate", "is_sensitive")
    search_fields = ("title", "excerpt", "publisher_name")
    ordering_fields = ("published_at", "rank_score", "created_at")

    def get_queryset(self):
        return self.filter_by_workspace(
            NewsArticle.objects.select_related(
                "verification",
                "primary_source",
                "image_rights_approved_by",
                "text_only_approved_by",
            ).prefetch_related("summaries", "corroborating_sources")
        ).order_by("-published_at")

    def perform_create(self, serializer):
        import hashlib
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        title = serializer.validated_data.get("title", "")
        url = serializer.validated_data.get("canonical_url", "")
        content_hash = hashlib.sha256(f"{title}:{url}".encode("utf-8")).hexdigest()
        raw_img = str(serializer.validated_data.get("image_url") or "").strip()
        extra_kwargs = {}
        if raw_img:
            extra_kwargs["image_rights_status"] = NewsArticle.ImageRightsStatus.RIGHTS_PENDING
            extra_kwargs["image_status"] = "rights_pending"
            extra_kwargs["image_source"] = serializer.validated_data.get("image_source") or "manual_url"
            extra_kwargs["image_updated_at"] = timezone.now()
        serializer.save(workspace=workspace, content_hash=content_hash, **extra_kwargs)

    def perform_update(self, serializer):
        instance: NewsArticle = serializer.instance
        old_url = (instance.image_url or "").strip()
        incoming_has_img = "image_url" in serializer.validated_data
        new_url = str(serializer.validated_data.get("image_url") or "").strip() if incoming_has_img else old_url

        if incoming_has_img and new_url:
            try:
                new_url = validate_external_url(new_url, allow_http=False)[:600]
            except Exception as exc:
                raise serializers.ValidationError({"image_url": f"Image URL must be a valid public HTTPS URL: {exc}"})
            serializer.validated_data["image_url"] = new_url

        article = serializer.save(workspace=instance.workspace)
        if incoming_has_img and new_url != old_url:
            inv_fields = apply_image_change_invalidation(
                article,
                new_image_url=new_url,
                new_source="manual_url" if new_url else "",
                credit=article.image_credit,
            )
            article.save(update_fields=list(dict.fromkeys(inv_fields + ["updated_at"])))
            record_image_audit(
                workspace=article.workspace,
                actor=self.request.user,
                action="news_image_rights_invalidated",
                article=article,
                details={"previous_image_url": old_url, "new_image_url": new_url, "trigger": "article_patch"},
                request=self.request,
            )
            sync_article_to_video_projects(
                article,
                image_changed=True,
                clear_scene_overrides=bool(new_url),
                reason=f"Photo replaced on '{article.title[:70]}'. Approval reset & re-render required.",
            )

    @action(detail=False, methods=["post"])
    def collect(self, request):
        workspace = self.resolve_workspace(require_write_role=True)
        # Prioritize direct publisher RSS feeds and least-recently-fetched feeds to avoid starvation
        epoch_utc = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
        sources = sorted(
            NewsSource.objects.filter(workspace=workspace, enabled=True),
            key=lambda s: (
                0 if is_direct_publisher_feed_url(s.url) else 1,
                s.last_fetched_at or epoch_utc,
                s.reliability_tier,
                s.name.lower(),
            ),
        )
        totals = {"collected": 0, "duplicates": 0, "skipped_outdated": 0, "errors": 0, "images_backfilled": 0}
        for src in sources:
            try:
                stats = collect_news_for_source(src)
                for k, v in stats.items():
                    totals[k] = totals.get(k, 0) + v
            except Exception as exc:
                src.last_error = str(exc)[:500]
                src.save(update_fields=["last_error", "updated_at"])
                totals["errors"] += 1
        return Response({"status": "completed", "totals": totals})

    @action(detail=False, methods=["get", "post"], url_path="top-headlines")
    def top_headlines(self, request):
        raw_ws = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id") or request.data.get("workspace_id")
        ws_uuid = _parse_uuid(raw_ws)
        if not ws_uuid:
            return Response({"detail": "Valid workspace ID is required."}, status=status.HTTP_400_BAD_REQUEST)
        workspace = Workspace.objects.filter(id=ws_uuid, members__user=request.user).first()
        if not workspace:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        selected = rank_daily_headlines(workspace, limit=workspace.daily_news_limit)
        today = get_ist_date()
        DailyNewsSelection.objects.filter(workspace=workspace, selection_date=today).delete()
        for idx, art in enumerate(selected, start=1):
            DailyNewsSelection.objects.create(workspace=workspace, selection_date=today, article=art, rank=idx)
        return Response(NewsArticleSerializer(selected, many=True).data)

    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        article = self.get_object()
        verification = verify_article(article)
        return Response(NewsVerificationSerializer(verification).data)

    @action(detail=True, methods=["post"])
    def summarize(self, request, pk=None):
        article = self.get_object()
        language = request.data.get("language", "en")
        if language not in {"en", "ta", "hi"}:
            return Response({"detail": "Language must be en, ta, or hi."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            raw_force = request.data.get("force_regenerate", False)
            force_regenerate = raw_force if isinstance(raw_force, bool) else False
            summary = summarize_article_with_gemini(article, language=language, force_regenerate=force_regenerate)
            return Response(NewsSummarySerializer(summary).data)
        except Exception as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        article = self.get_object()
        article.editorial_status = NewsArticle.EditorialStatus.APPROVED
        article.verification_status = NewsArticle.VerificationStatus.APPROVED
        article.save(update_fields=["editorial_status", "verification_status", "updated_at"])
        return Response(NewsArticleSerializer(article).data)

    @action(detail=False, methods=["post"])
    def reclassify(self, request):
        from apps.news.classifier import classify_article

        workspace = self.resolve_workspace(require_write_role=True)
        articles = NewsArticle.objects.filter(workspace=workspace).select_related("primary_source")
        updated = 0
        for art in articles:
            src = art.primary_source
            res = classify_article(
                title=art.title,
                excerpt=art.excerpt,
                canonical_url=art.canonical_url,
                source_name=art.publisher_name or (src.name if src else ""),
                source_url=src.url if src else "",
                source_category=art.category,
                source_region=art.region,
            )
            if res["category"] != art.category or res["region"] != art.region:
                art.category = res["category"]
                art.region = res["region"]
                art.save(update_fields=["category", "region", "updated_at"])
                updated += 1
        return Response({"status": "completed", "updated": updated})

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        article = self.get_object()
        article.editorial_status = NewsArticle.EditorialStatus.REJECTED
        article.save(update_fields=["editorial_status", "updated_at"])
        return Response(NewsArticleSerializer(article).data)

    @action(detail=True, methods=["post"], url_path="retry-image")
    def retry_image(self, request, pk=None):
        """
        Retry original publisher URL resolution and exact article image extraction for one article.
        Optionally accepts `original_url` when an editor supplies the direct publisher article URL manually.
        """
        article = self.get_object()
        manual_url = str(request.data.get("original_url") or "").strip()
        update_fields: list[str] = []

        if manual_url:
            try:
                validated_url = validate_external_url(manual_url, allow_http=False)[:600]
            except Exception as exc:
                return Response({"detail": f"Invalid original publisher URL: {exc}"}, status=status.HTTP_400_BAD_REQUEST)
            if is_aggregator_article_url(validated_url):
                return Response(
                    {"detail": "Please supply the direct publisher article URL, not a Google News / aggregator wrapper link."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if validated_url != article.canonical_url:
                conflict = NewsArticle.objects.filter(
                    workspace_id=article.workspace_id, canonical_url=validated_url
                ).exclude(pk=article.pk).exists()
                if conflict:
                    return Response(
                        {"detail": "Another article in this workspace already uses that publisher URL."},
                        status=status.HTTP_409_CONFLICT,
                    )
                if not article.aggregator_url and is_aggregator_article_url(article.canonical_url):
                    article.aggregator_url = article.canonical_url[:600]
                    update_fields.append("aggregator_url")
                article.canonical_url = validated_url
                update_fields.append("canonical_url")

        existing_img = (article.image_url or "").strip()
        force = bool(request.data.get("force", False))
        if existing_img.startswith("https://") and not force and not manual_url:
            article.image_status = compute_article_image_status(
                article_url=article.canonical_url,
                image_url=existing_img,
                image_license=article.image_license,
            )
            article.image_error = ""
            update_fields.extend(["image_status", "image_error"])
            article.save(update_fields=list(dict.fromkeys(update_fields + ["updated_at"])))
            return Response({
                "status": "already_available",
                "article": NewsArticleSerializer(article).data,
            })

        diag = resolve_article_image(
            article_url=article.canonical_url,
            source_name=article.publisher_name,
            timeout=10,
            validate_image=True,
            license_hint=(article.image_license or "").strip(),
            allow_publisher_resolve=True,
        )
        new_pub = (diag.get("resolved_publisher_url") or "").strip()[:600]
        if new_pub and new_pub != article.canonical_url:
            if not NewsArticle.objects.filter(
                workspace_id=article.workspace_id, canonical_url=new_pub
            ).exclude(pk=article.pk).exists():
                if not article.aggregator_url and is_aggregator_article_url(article.canonical_url):
                    article.aggregator_url = article.canonical_url[:600]
                    update_fields.append("aggregator_url")
                article.canonical_url = new_pub
                update_fields.append("canonical_url")

        if diag["status"] == "found" and diag["image_url"]:
            old_img = (article.image_url or "").strip()
            new_img = diag["image_url"][:600]
            if new_img != old_img:
                inv_fields = apply_image_change_invalidation(
                    article,
                    new_image_url=new_img,
                    new_source=str(diag.get("origin") or "og_image")[:64],
                    credit=article.publisher_name,
                    license_label=diag["image_license"][:160],
                )
                update_fields.extend(inv_fields)
                record_image_audit(
                    workspace=article.workspace,
                    actor=request.user,
                    action="news_image_replaced",
                    article=article,
                    details={
                        "previous_image_url": old_img,
                        "new_image_url": new_img,
                        "origin": diag.get("origin", "og_image"),
                        "trigger": "retry_image",
                        "auto_approved": False,
                    },
                    request=request,
                )
                article.save(update_fields=list(dict.fromkeys(update_fields + ["updated_at"])))
                sync_article_to_video_projects(
                    article,
                    image_changed=True,
                    clear_scene_overrides=False,
                    reason=f"Extracted a new photo for '{article.title[:70]}'. Rights approval pending & re-render required.",
                )
            else:
                article.image_error = ""
                update_fields.append("image_error")
                article.save(update_fields=list(dict.fromkeys(update_fields + ["updated_at"])))
        else:
            article.image_error = str(diag.get("reason") or "")[:300]
            article.image_status = compute_article_image_status(
                article_url=article.canonical_url,
                image_url=article.image_url,
                image_license=article.image_license,
                resolve_status=diag.get("status", ""),
                publisher_url_status=diag.get("publisher_url_status", ""),
            )
            update_fields.extend(["image_error", "image_status"])
            article.save(update_fields=list(dict.fromkeys(update_fields + ["updated_at"])))

        return Response({
            "status": diag.get("status", "missing"),
            "origin": diag.get("origin", "none"),
            "rights_status": get_article_effective_rights_status(article),
            "resolved_publisher_url": article.canonical_url if article.aggregator_url else "",
            "reason": diag.get("reason", ""),
            "image_status": article.image_status,
            "image_status_label": IMAGE_STATUS_LABELS.get(article.image_status, "Manual photo required"),
            "article": NewsArticleSerializer(article).data,
        })

    @action(detail=True, methods=["post"], url_path="upload-photo")
    def upload_photo(self, request, pk=None):
        """Upload a PNG/JPEG/WebP replacement photo for an article via Cloudinary and reset rights to pending."""
        article = self.get_object()
        upload_file = request.FILES.get("file")
        if not upload_file:
            return Response({"detail": "No image file provided."}, status=status.HTTP_400_BAD_REQUEST)
        if upload_file.size > MAX_EDITORIAL_IMAGE_BYTES:
            return Response(
                {"detail": "Image exceeds maximum allowed size (15 MB)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ext = Path(upload_file.name).suffix.lower()
        mime = (upload_file.content_type or "").split(";")[0].strip().lower()
        if ext not in ALLOWED_EDITORIAL_IMAGE_EXTENSIONS or mime not in ALLOWED_EDITORIAL_IMAGE_MIMES:
            return Response(
                {"detail": "Only PNG, JPEG, and WebP image files are supported."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_bytes = upload_file.read()
        upload_file.seek(0)
        is_magic_ok = (
            raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
            or raw_bytes.startswith(b"\xff\xd8\xff")
            or (len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP")
        )
        if not is_magic_ok:
            return Response(
                {"detail": "Uploaded file failed PNG/JPEG/WebP binary signature verification."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            import io
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = MAX_EDITORIAL_IMAGE_PIXELS
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.verify()
            with Image.open(io.BytesIO(raw_bytes)) as img:
                w, h = img.size
            if w < 200 or h < 120:
                return Response(
                    {"detail": f"Uploaded photo is too small ({w}x{h}); minimum 200x120 pixels."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except ImportError:
            w, h = None, None
        except Exception as exc:
            return Response(
                {"detail": f"Uploaded image could not be decoded safely: {str(exc)[:140]}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not _configure_cloudinary():
            return Response(
                {"detail": "Cloudinary credentials are not configured on the backend."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        credit = str(request.data.get("credit") or request.data.get("attribution_text") or "").strip()[:180]
        license_hint = str(request.data.get("license_note") or request.data.get("license_name") or "").strip()[:120]
        try:
            result = cloudinary.uploader.upload(
                upload_file,
                resource_type="image",
                folder="newspilot_ai/editorial_photos",
            )
        except Exception as exc:
            return Response(
                {"detail": f"Image upload failed: {str(exc)[:180]}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        secure_url = str(result.get("secure_url") or "").strip()
        if not secure_url.startswith("https://"):
            return Response({"detail": "Upload did not return a secure HTTPS URL."}, status=status.HTTP_502_BAD_GATEWAY)

        old_url = (article.image_url or "").strip()
        # Keep uploaded MediaAsset marked pending until editor records permission & confirms rights
        asset = MediaAsset.objects.create(
            workspace=article.workspace,
            title=str(request.data.get("title") or upload_file.name).strip()[:180],
            asset_type=MediaAsset.AssetType.IMAGE,
            asset_role=MediaAsset.AssetRole.SOURCE_PHOTO,
            is_generated_output=False,
            is_rights_verified=False,
            source_provider="manual_upload",
            url=secure_url,
            storage_public_id=str(result.get("public_id") or "")[:255],
            mime_type=mime,
            file_size_bytes=upload_file.size,
            width=result.get("width") or w,
            height=result.get("height") or h,
            license_name=(f"{license_hint} — rights pending" if license_hint else "Manual upload — verify editorial rights")[:120],
            attribution_text=credit[:255],
            uploaded_by=request.user,
        )

        inv_fields = apply_image_change_invalidation(
            article,
            new_image_url=secure_url,
            new_source="manual_upload",
            credit=credit,
            license_label=(
                f"{license_hint} — verify editorial rights"
                if license_hint
                else "Manual upload — verify editorial rights"
            ),
        )
        article.save(update_fields=list(dict.fromkeys(inv_fields + ["updated_at"])))

        record_image_audit(
            workspace=article.workspace,
            actor=request.user,
            action="news_image_uploaded",
            article=article,
            details={
                "previous_image_url": old_url,
                "new_image_url": secure_url,
                "media_asset_id": str(asset.id),
                "credit": credit,
                "rights_status": "rights_pending",
            },
            request=request,
        )
        synced_projects = sync_article_to_video_projects(
            article,
            image_changed=True,
            clear_scene_overrides=True,
            reason=f"Photo uploaded for '{article.title[:70]}'. Record permission and re-render.",
        )

        return Response(
            {
                "status": "uploaded",
                "media_asset_id": str(asset.id),
                "synced_video_projects": synced_projects,
                "rights_status": get_article_effective_rights_status(article),
                "article": NewsArticleSerializer(article).data,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"], url_path="replace-image")
    def replace_image(self, request, pk=None):
        """Replace article photo with a validated HTTPS URL and invalidate previous rights approval."""
        article = self.get_object()
        raw_url = str(request.data.get("image_url") or "").strip()
        if not raw_url:
            return Response({"detail": "Provide a valid HTTPS image_url."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validated_url = validate_external_url(raw_url, allow_http=False)[:600]
        except Exception as exc:
            return Response({"detail": f"Invalid HTTPS image URL: {exc}"}, status=status.HTTP_400_BAD_REQUEST)

        credit = str(request.data.get("credit") or request.data.get("attribution") or "").strip()[:180]
        source = str(request.data.get("image_source") or "manual_url").strip()[:64]
        note = str(request.data.get("note") or "").strip()[:300]
        old_url = (article.image_url or "").strip()

        inv_fields = apply_image_change_invalidation(
            article,
            new_image_url=validated_url,
            new_source=source,
            credit=credit,
            license_label=f"Replaced ({source}) — verify editorial rights",
        )
        article.save(update_fields=list(dict.fromkeys(inv_fields + ["updated_at"])))

        record_image_audit(
            workspace=article.workspace,
            actor=request.user,
            action="news_image_replaced",
            article=article,
            details={
                "previous_image_url": old_url,
                "new_image_url": validated_url,
                "image_source": source,
                "credit": credit,
                "note": note,
                "rights_status": "rights_pending",
            },
            request=request,
        )
        synced_projects = sync_article_to_video_projects(
            article,
            image_changed=True,
            clear_scene_overrides=True,
            reason=f"Photo replaced on '{article.title[:70]}'. Record permission and re-render.",
        )

        return Response(
            {
                "status": "replaced",
                "synced_video_projects": synced_projects,
                "rights_status": get_article_effective_rights_status(article),
                "article": NewsArticleSerializer(article).data,
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="approve-image-rights")
    def approve_image_rights(self, request, pk=None):
        """
        Record explicit image permission and approve (or reject) image rights.
        Requires license_type, attribution, permission_evidence, and confirmed=true to approve.
        """
        article = self.get_object()
        decision = str(request.data.get("decision") or "approve").strip().lower()
        if decision not in {"approve", "reject"}:
            return Response({"detail": "Decision must be 'approve' or 'reject'."}, status=status.HTTP_400_BAD_REQUEST)

        if decision == "reject":
            reason = str(request.data.get("note") or request.data.get("reason") or "").strip()[:500]
            if not reason:
                return Response(
                    {"detail": "Provide a reason when rejecting image rights."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            article.image_rights_status = NewsArticle.ImageRightsStatus.REJECTED
            article.image_rights_note = reason
            article.image_rights_approved_by = None
            article.image_rights_approved_at = None
            article.image_status = "rights_pending"
            article.image_license = f"Rights rejected — {reason}"[:160]
            article.save(
                update_fields=[
                    "image_rights_status",
                    "image_rights_note",
                    "image_rights_approved_by",
                    "image_rights_approved_at",
                    "image_status",
                    "image_license",
                    "updated_at",
                ]
            )
            record_image_audit(
                workspace=article.workspace,
                actor=request.user,
                action="news_image_rights_rejected",
                article=article,
                details={"reason": reason, "image_url": article.image_url},
                request=request,
            )
            synced_projects = sync_article_to_video_projects(
                article,
                image_changed=False,
                reason=f"Image rights rejected for '{article.title[:70]}'. Replace photo or approve text-only.",
            )
            return Response(
                {
                    "status": "rejected",
                    "rights_status": get_article_effective_rights_status(article),
                    "synced_video_projects": synced_projects,
                    "article": NewsArticleSerializer(article).data,
                }
            )

        # Approval flow requires image URL + license_type + attribution + permission_evidence + confirmed=true
        img_url = (article.image_url or "").strip()
        if not img_url or not img_url.startswith("https://"):
            return Response(
                {"detail": "Upload or replace with a valid HTTPS photo before approving image rights."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        license_type = str(request.data.get("license_type") or "").strip().lower()
        if license_type not in IMAGE_LICENSE_TYPES:
            return Response(
                {
                    "detail": (
                        "Select a valid license_type: "
                        + ", ".join(IMAGE_LICENSE_TYPES.keys())
                        + "."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        attribution = str(request.data.get("attribution") or request.data.get("credit") or "").strip()[:180]
        if not attribution:
            return Response(
                {"detail": "Attribution / photo credit is required before approving image rights."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ok_ev, cleaned_evidence, ev_err = validate_permission_evidence(request.data.get("permission_evidence"))
        if not ok_ev:
            return Response({"detail": ev_err}, status=status.HTTP_400_BAD_REQUEST)

        confirmed = request.data.get("confirmed")
        if confirmed is not True:
            return Response(
                {"detail": "Explicit confirmation (confirmed=true) is required to approve image rights."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        note = str(request.data.get("note") or "").strip()[:500]
        license_label = IMAGE_LICENSE_TYPES[license_type]
        now = timezone.now()

        article.image_license_type = license_type
        article.image_credit = attribution
        article.image_permission_evidence = cleaned_evidence
        article.image_rights_note = note
        article.image_rights_status = NewsArticle.ImageRightsStatus.APPROVED
        article.image_auto_approved = False
        article.image_rights_approved_by = request.user
        article.image_rights_approved_at = now
        article.image_license = f"Licensed ({license_label}) — {attribution}"[:160]
        article.image_status = "available"
        article.image_error = ""
        article.text_only_approved = False
        article.text_only_approved_by = None
        article.text_only_approved_at = None
        article.text_only_reason = ""
        article.save(
            update_fields=[
                "image_license_type",
                "image_credit",
                "image_permission_evidence",
                "image_rights_note",
                "image_rights_status",
                "image_auto_approved",
                "image_rights_approved_by",
                "image_rights_approved_at",
                "image_license",
                "image_status",
                "image_error",
                "text_only_approved",
                "text_only_approved_by",
                "text_only_approved_at",
                "text_only_reason",
                "updated_at",
            ]
        )

        # Keep matching uploaded MediaAsset license metadata aligned if present
        MediaAsset.objects.filter(workspace_id=article.workspace_id, url=img_url).update(
            license_name=f"Licensed ({license_label})"[:120],
            attribution_text=attribution[:255],
        )

        record_image_audit(
            workspace=article.workspace,
            actor=request.user,
            action="news_image_rights_approved",
            article=article,
            details={
                "image_url": img_url,
                "license_type": license_type,
                "license_label": license_label,
                "attribution": attribution,
                "permission_evidence": cleaned_evidence,
                "note": note,
            },
            request=request,
        )
        synced_projects = sync_article_to_video_projects(
            article,
            image_changed=False,
            reason=f"Image rights approved for '{article.title[:70]}'.",
        )

        return Response(
            {
                "status": "approved",
                "rights_status": get_article_effective_rights_status(article),
                "synced_video_projects": synced_projects,
                "article": NewsArticleSerializer(article).data,
            }
        )

    @action(detail=True, methods=["post"], url_path="approve-text-only")
    def approve_text_only(self, request, pk=None):
        """Explicitly approve text-only coverage when no authorized photograph is available."""
        article = self.get_object()
        enable = request.data.get("enabled", True)
        if not enable:
            article.text_only_approved = False
            article.text_only_approved_by = None
            article.text_only_approved_at = None
            article.text_only_reason = ""
            if article.image_rights_status == NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED:
                article.image_rights_status = (
                    NewsArticle.ImageRightsStatus.RIGHTS_PENDING
                    if (article.image_url or "").strip()
                    else NewsArticle.ImageRightsStatus.MISSING
                )
            article.save(
                update_fields=[
                    "text_only_approved",
                    "text_only_approved_by",
                    "text_only_approved_at",
                    "text_only_reason",
                    "image_rights_status",
                    "updated_at",
                ]
            )
            record_image_audit(
                workspace=article.workspace,
                actor=request.user,
                action="news_text_only_cleared",
                article=article,
                details={},
                request=request,
            )
            sync_article_to_video_projects(article, image_changed=False)
            return Response({"status": "cleared", "article": NewsArticleSerializer(article).data})

        if request.data.get("confirmed") is not True:
            return Response(
                {"detail": "Explicit confirmation (confirmed=true) is required for text-only approval."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        reason = str(request.data.get("reason") or "").strip()[:500]
        if not reason:
            return Response(
                {"detail": "Provide an editorial reason for approving text-only coverage."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        article.text_only_approved = True
        article.text_only_approved_by = request.user
        article.text_only_approved_at = now
        article.text_only_reason = reason
        article.image_rights_status = NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED
        article.save(
            update_fields=[
                "text_only_approved",
                "text_only_approved_by",
                "text_only_approved_at",
                "text_only_reason",
                "image_rights_status",
                "updated_at",
            ]
        )
        record_image_audit(
            workspace=article.workspace,
            actor=request.user,
            action="news_text_only_approved",
            article=article,
            details={"reason": reason, "had_image_url": bool((article.image_url or "").strip())},
            request=request,
        )
        synced_projects = sync_article_to_video_projects(
            article,
            image_changed=False,
            clear_scene_overrides=True,
            reason=f"Text-only coverage approved for '{article.title[:70]}'. Re-render required to remove publisher photos.",
        )
        return Response(
            {
                "status": "text_only_approved",
                "rights_status": get_article_effective_rights_status(article),
                "synced_video_projects": synced_projects,
                "article": NewsArticleSerializer(article).data,
            }
        )

    @action(detail=True, methods=["post"], url_path="discover-licensed-image")
    def discover_licensed_image(self, request, pk=None):
        """
        Discover a licensed, relevant visual for this article. Uses the multi-source
        provider pipeline (Wikimedia, workspace library, NASA for space news, and
        configured Pexels/Unsplash/AI fallbacks) when additional providers are enabled;
        preserves the Wikimedia-only path by default.
        """
        from .media_providers import discover_multi_source_visual, has_extra_media_providers_enabled
        from .wikimedia import discover_and_apply_licensed_image

        article = self.get_object()
        explicit_query = str(request.data.get("query") or "").strip()[:120]
        force_replace = bool(request.data.get("force_replace", False))

        if has_extra_media_providers_enabled(article.workspace):
            result = discover_multi_source_visual(
                article,
                actor=request.user,
                explicit_query=explicit_query,
                force_replace=force_replace,
                timeout=10,
                validate_remote_bytes=True,
                request=request,
            )
        else:
            result = discover_and_apply_licensed_image(
                article,
                actor=request.user,
                explicit_query=explicit_query,
                force_replace=force_replace,
                timeout=10,
                validate_remote_bytes=True,
                request=request,
            )
        article.refresh_from_db()
        http_status = status.HTTP_200_OK
        if result["status"] == "error":
            http_status = status.HTTP_502_BAD_GATEWAY
        return Response(
            {
                **result,
                "article": NewsArticleSerializer(article).data,
            },
            status=http_status,
        )

    @action(detail=True, methods=["get"], url_path="image-rights-audit")
    def image_rights_audit(self, request, pk=None):
        """Return workspace-scoped audit history for an article's image rights changes."""
        article = self.get_object()
        logs = (
            AuditLog.objects.select_related("actor")
            .filter(
                workspace_id=article.workspace_id,
                target_type="news_article",
                target_id=str(article.id),
                action__startswith="news_",
            )
            .order_by("-created_at")[:50]
        )
        return Response(
            {
                "article_id": str(article.id),
                "results": [
                    {
                        "id": str(log.id),
                        "action": log.action,
                        "actor_email": log.actor.email if log.actor else "",
                        "details": log.details if isinstance(log.details, dict) else {},
                        "created_at": log.created_at.isoformat() if log.created_at else None,
                    }
                    for log in logs
                ],
            }
        )


router = DefaultRouter()
router.register(r"", NewsArticleViewSet, basename="news-article")
urlpatterns = [path("", include(router.urls))]
