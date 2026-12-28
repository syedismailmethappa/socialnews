"""
Read-only diagnostic auditing workspace MediaAsset and NewsArticle records for
generated-output contamination, missing provenance, and unrelated NASA assignments.

NEVER modifies or deletes any database record.
"""
from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand

from apps.media.models import MediaAsset
from apps.news.media_providers import is_generated_or_rendered_asset_url, is_space_news_article
from apps.news.models import NewsArticle


def run_contamination_audit(*, workspace_id: str | None = None, sample_limit: int = 50) -> dict[str, Any]:
    """
    Execute a strictly read-only audit and return summary counts plus sample records.
    """
    media_qs = MediaAsset.objects.all()
    article_qs = NewsArticle.objects.all()
    if workspace_id:
        media_qs = media_qs.filter(workspace_id=workspace_id)
        article_qs = article_qs.filter(workspace_id=workspace_id)

    media_qs = media_qs.prefetch_related("drafts")

    suspicious_media: list[dict[str, Any]] = []
    suspicious_media_count = 0
    total_media_scanned = 0

    # Collect VideoProject output_media IDs safely (read-only)
    output_media_ids: set[str] = set()
    try:
        from apps.videos.models import VideoProject

        vp_qs = VideoProject.objects.exclude(output_media_id=None)
        if workspace_id:
            vp_qs = vp_qs.filter(workspace_id=workspace_id)
        output_media_ids = {str(mid) for mid in vp_qs.values_list("output_media_id", flat=True)}
    except Exception:
        pass

    for asset in media_qs.iterator(chunk_size=200):
        total_media_scanned += 1
        reasons: list[str] = []
        url = str(getattr(asset, "url", "") or "")
        pub_id = str(getattr(asset, "storage_public_id", "") or "")
        title = str(getattr(asset, "title", "") or "")
        lic_name = str(getattr(asset, "license_name", "") or "")
        attr = str(getattr(asset, "attribution_text", "") or "")
        asset_type = str(getattr(asset, "asset_type", "") or "").lower()
        asset_role = str(getattr(asset, "asset_role", "unknown") or "unknown").lower()
        is_gen = bool(getattr(asset, "is_generated_output", False))
        is_verified = bool(getattr(asset, "is_rights_verified", False))
        orig_url = str(getattr(asset, "source_page_url", "") or getattr(asset, "source_url", "") or "")

        looks_generated = is_generated_or_rendered_asset_url(
            url,
            storage_public_id=pub_id,
            title=title,
            license_name=lic_name,
            attribution_text=attr,
        )
        linked_to_draft = False
        try:
            drafts_rel = getattr(asset, "drafts", None)
            if drafts_rel is not None:
                linked_to_draft = bool(drafts_rel.all()[:1])
        except Exception:
            pass
        linked_to_video_output = str(asset.id) in output_media_ids

        if asset_type == "image" and not is_gen:
            if looks_generated:
                reasons.append("url_or_metadata_looks_generated")
            if linked_to_draft:
                reasons.append("linked_to_content_draft")
            if linked_to_video_output:
                reasons.append("linked_to_video_project_output")
            if asset_role == "source_photo" and is_verified and not orig_url.startswith("https://"):
                reasons.append("missing_original_source_provenance")

        if asset_type == "image" and asset_role == "source_photo" and (looks_generated or linked_to_draft or linked_to_video_output):
            reasons.append("mislabeled_as_source_photo")

        if reasons:
            suspicious_media_count += 1
            if len(suspicious_media) < sample_limit:
                suspicious_media.append(
                    {
                        "id": str(asset.id),
                        "workspace_id": str(asset.workspace_id),
                        "title": title[:120],
                        "asset_type": asset_type,
                        "asset_role": asset_role,
                        "is_generated_output": is_gen,
                        "is_rights_verified": is_verified,
                        "url": url[:240],
                        "reasons": sorted(set(reasons)),
                    }
                )

    contaminated_articles: list[dict[str, Any]] = []
    contaminated_article_count = 0
    non_space_nasa_articles: list[dict[str, Any]] = []
    non_space_nasa_count = 0
    total_articles_scanned = 0

    for art in article_qs.iterator(chunk_size=200):
        total_articles_scanned += 1
        img_url = str(getattr(art, "image_url", "") or "").strip()
        img_src = str(getattr(art, "image_source", "") or "").strip().lower()
        ev = getattr(art, "image_verification_evidence", None)
        ev_dict = ev if isinstance(ev, dict) else {}
        reasons: list[str] = []

        if img_url and img_src != "ai_illustration" and is_generated_or_rendered_asset_url(img_url):
            reasons.append("article_image_url_points_to_rendered_output")
        if img_src == "workspace_library":
            orig_src = str(ev_dict.get("original_source_url") or "").strip()
            if ev_dict.get("asset_role") != "source_photo":
                reasons.append("workspace_library_missing_source_photo_role")
            if ev_dict.get("is_generated_output") is not False:
                reasons.append("workspace_library_missing_non_generated_flag")
            if not orig_src.startswith("https://"):
                reasons.append("workspace_library_missing_original_source_url")

        if reasons:
            contaminated_article_count += 1
            if len(contaminated_articles) < sample_limit:
                contaminated_articles.append(
                    {
                        "id": str(art.id),
                        "workspace_id": str(art.workspace_id),
                        "title": str(getattr(art, "title", "") or "")[:120],
                        "image_source": img_src,
                        "image_url": img_url[:240],
                        "image_rights_status": str(getattr(art, "image_rights_status", "") or ""),
                        "reasons": reasons,
                    }
                )

        if img_src == "nasa_media":
            kws = (getattr(art, "image_search_metadata", None) or {}).get("english_keywords") if isinstance(getattr(art, "image_search_metadata", None), dict) else None
            if not is_space_news_article(
                title=str(getattr(art, "title", "") or ""),
                excerpt=str(getattr(art, "excerpt", "") or ""),
                category=str(getattr(art, "category", "") or ""),
                keywords=kws,
            ):
                non_space_nasa_count += 1
                if len(non_space_nasa_articles) < sample_limit:
                    non_space_nasa_articles.append(
                        {
                            "id": str(art.id),
                            "workspace_id": str(art.workspace_id),
                            "title": str(getattr(art, "title", "") or "")[:120],
                            "category": str(getattr(art, "category", "") or ""),
                            "image_url": img_url[:240],
                        }
                    )

    return {
        "read_only": True,
        "workspace_id": str(workspace_id) if workspace_id else None,
        "summary": {
            "media_assets_scanned": total_media_scanned,
            "suspicious_media_assets": suspicious_media_count,
            "articles_scanned": total_articles_scanned,
            "contaminated_articles": contaminated_article_count,
            "non_space_nasa_articles": non_space_nasa_count,
        },
        "suspicious_media_samples": suspicious_media,
        "contaminated_article_samples": contaminated_articles,
        "non_space_nasa_samples": non_space_nasa_articles,
    }


class Command(BaseCommand):
    help = "Read-only diagnostic auditing workspace media & articles for generated-output contamination."

    def add_arguments(self, parser):
        parser.add_argument("--workspace-id", dest="workspace_id", default=None, help="Optional workspace UUID to scope the audit.")
        parser.add_argument("--json", action="store_true", dest="as_json", help="Print audit report as JSON.")

    def handle(self, *args, **options):
        report = run_contamination_audit(workspace_id=options.get("workspace_id"))
        if options.get("as_json"):
            self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
            return

        s = report["summary"]
        self.stdout.write("Read-Only Media Contamination Audit (no records modified or deleted)")
        self.stdout.write(f"- Media assets scanned: {s['media_assets_scanned']}")
        self.stdout.write(f"- Suspicious/rendered media assets: {s['suspicious_media_assets']}")
        self.stdout.write(f"- Articles scanned: {s['articles_scanned']}")
        self.stdout.write(f"- Contaminated articles: {s['contaminated_articles']}")
        self.stdout.write(f"- Non-space NASA articles: {s['non_space_nasa_articles']}")
        if report["suspicious_media_samples"]:
            self.stdout.write("\nSample suspicious media assets:")
            for item in report["suspicious_media_samples"][:10]:
                self.stdout.write(f"  * {item['id']} [{','.join(item['reasons'])}] {item['url']}")
        if report["contaminated_article_samples"]:
            self.stdout.write("\nSample contaminated articles:")
            for item in report["contaminated_article_samples"][:10]:
                self.stdout.write(f"  * {item['id']} [{','.join(item['reasons'])}] {item['title']}")
        if report["non_space_nasa_samples"]:
            self.stdout.write("\nSample non-space NASA articles:")
            for item in report["non_space_nasa_samples"][:10]:
                self.stdout.write(f"  * {item['id']} (category={item['category']}) {item['title']}")
