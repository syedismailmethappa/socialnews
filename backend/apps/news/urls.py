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
from apps.core.security import validate_external_url
from apps.sources.models import NewsSource
from apps.workspaces.models import Workspace
from apps.workspaces.permissions import CanEditWorkspace, IsWorkspaceMember, WorkspaceScopedQuerySetMixin
from .models import DailyNewsSelection, NewsArticle, NewsArticleSource, NewsSummary, NewsVerification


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

    class Meta:
        model = NewsArticle
        fields = "__all__"
        read_only_fields = ("id", "content_hash", "created_at", "updated_at")
        extra_kwargs = {"workspace": {"required": False}}

    def get_effective_image_status(self, obj: NewsArticle) -> str:
        stored = (getattr(obj, "image_status", "") or "").strip()
        if stored in IMAGE_STATUS_LABELS:
            if (obj.image_url or "").strip().startswith("https://"):
                return compute_article_image_status(
                    article_url=obj.canonical_url,
                    image_url=obj.image_url,
                    image_license=obj.image_license,
                )
            return stored
        return compute_article_image_status(
            article_url=obj.canonical_url,
            image_url=obj.image_url,
            image_license=obj.image_license,
        )

    def get_image_status_label(self, obj: NewsArticle) -> str:
        return IMAGE_STATUS_LABELS.get(self.get_effective_image_status(obj), "Manual photo required")


class NewsArticleViewSet(WorkspaceScopedQuerySetMixin, viewsets.ModelViewSet):
    serializer_class = NewsArticleSerializer
    permission_classes = [permissions.IsAuthenticated, IsWorkspaceMember, CanEditWorkspace]
    filterset_fields = ("category", "language", "verification_status", "editorial_status", "is_duplicate", "is_sensitive")
    search_fields = ("title", "excerpt", "publisher_name")
    ordering_fields = ("published_at", "rank_score", "created_at")

    def get_queryset(self):
        return self.filter_by_workspace(
            NewsArticle.objects.select_related("verification", "primary_source").prefetch_related(
                "summaries", "corroborating_sources"
            )
        ).order_by("-published_at")

    def perform_create(self, serializer):
        import hashlib
        explicit_ws = serializer.validated_data.get("workspace")
        workspace = self.resolve_workspace(explicit_workspace=explicit_ws, require_write_role=True)
        title = serializer.validated_data.get("title", "")
        url = serializer.validated_data.get("canonical_url", "")
        content_hash = hashlib.sha256(f"{title}:{url}".encode("utf-8")).hexdigest()
        serializer.save(workspace=workspace, content_hash=content_hash)

    def perform_update(self, serializer):
        serializer.save(workspace=serializer.instance.workspace)

    @action(detail=False, methods=["post"])
    def collect(self, request):
        workspace = self.resolve_workspace(require_write_role=True)
        # Prioritize direct publisher RSS feeds before aggregator feeds (e.g. Google News)
        sources = sorted(
            NewsSource.objects.filter(workspace=workspace, enabled=True),
            key=lambda s: (0 if is_direct_publisher_feed_url(s.url) else 1, s.reliability_tier, s.name.lower()),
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
        ws_id = request.headers.get("X-Workspace-Id") or request.query_params.get("workspace_id") or request.data.get("workspace_id")
        workspace = Workspace.objects.filter(id=ws_id, members__user=request.user).first()
        if not workspace:
            return Response({"detail": "Workspace not found."}, status=status.HTTP_404_NOT_FOUND)
        selected = rank_daily_headlines(workspace, limit=workspace.daily_news_limit)
        today = timezone.now().date()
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
            summary = summarize_article_with_gemini(article, language=language)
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
            article.image_url = diag["image_url"][:600]
            article.image_license = diag["image_license"][:160]
            article.image_error = ""
            update_fields.extend(["image_url", "image_license", "image_error"])
        else:
            article.image_error = str(diag.get("reason") or "")[:300]
            update_fields.append("image_error")

        article.image_status = compute_article_image_status(
            article_url=article.canonical_url,
            image_url=article.image_url,
            image_license=article.image_license,
            resolve_status=diag.get("status", ""),
            publisher_url_status=diag.get("publisher_url_status", ""),
        )
        update_fields.append("image_status")
        article.save(update_fields=list(dict.fromkeys(update_fields + ["updated_at"])))

        return Response({
            "status": diag.get("status", "missing"),
            "origin": diag.get("origin", "none"),
            "rights_status": diag.get("rights_status", "missing"),
            "resolved_publisher_url": article.canonical_url if article.aggregator_url else "",
            "reason": diag.get("reason", ""),
            "image_status": article.image_status,
            "image_status_label": IMAGE_STATUS_LABELS.get(article.image_status, "Manual photo required"),
            "article": NewsArticleSerializer(article).data,
        })


router = DefaultRouter()
router.register(r"", NewsArticleViewSet, basename="news-article")
urlpatterns = [path("", include(router.urls))]
