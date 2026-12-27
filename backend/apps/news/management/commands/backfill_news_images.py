"""
Backfill missing news article images across existing NewsArticle records.

Features:
- Checks each referenced NewsSource RSS feed first (media:content, media:thumbnail,
  media:group, enclosures, inline HTML <img> including data-src/srcset/escaped HTML).
- Falls back to permitted article page metadata (og:image, twitter:image,
  Schema.org NewsArticle JSON-LD, <link rel="image_src">).
- Validates HTTPS, redirects, public IPs, MIME type, JPEG/PNG/WebP magic bytes,
  file size, and decoded dimensions via resolve_article_image().
- Flags aggregator wrapper URLs (e.g. Google News) as 'restricted' instead of
  pulling aggregator logos.
- Never invents licensing, never creates duplicates, preserves editorial_status,
  verification_status, and publishing history, and never auto-publishes.
"""
from __future__ import annotations

import uuid
from typing import Any

import feedparser
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from apps.ai_agents.services import (
    compute_article_image_status,
    is_aggregator_article_url,
    resolve_article_image,
    resolve_publisher_url,
)
from apps.core.security import safe_http_get
from apps.news.models import NewsArticle


def _normalize_entry_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _load_feed_entry_map(feed_url: str, timeout: int = 12) -> tuple[dict[str, dict[str, Any]], str]:
    """Fetch an RSS/Atom feed safely once and index entries by canonical link."""
    cleaned = (feed_url or "").strip()
    if not cleaned.startswith("https://"):
        return {}, "Feed URL is not HTTPS."
    try:
        resp = safe_http_get(
            cleaned,
            timeout=timeout,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; NewsPilotAI/1.0; +https://newspilot.ai)",
                "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml;q=0.9,*/*;q=0.5",
            },
            max_bytes=2 * 1024 * 1024,
        )
    except Exception as exc:
        return {}, f"Feed fetch failed: {str(exc)[:140]}"
    try:
        if resp.status_code >= 400:
            return {}, f"Feed returned HTTP {resp.status_code}."
        parsed = feedparser.parse(resp.content)
        mapping: dict[str, dict[str, Any]] = {}
        for entry in parsed.entries or []:
            link = _normalize_entry_url(str(entry.get("link") or ""))
            if link and link not in mapping:
                mapping[link] = entry
        return mapping, ""
    finally:
        resp.close()


class Command(BaseCommand):
    help = (
        "Extract and validate missing news article images from RSS feeds and permitted "
        "article metadata (Open Graph, Twitter Card, Schema.org NewsArticle JSON-LD)."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Inspect and report image results without modifying the database.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Maximum number of articles to process (0 = all matching articles).",
        )
        parser.add_argument(
            "--article-id",
            type=str,
            default="",
            help="Process only a specific NewsArticle UUID.",
        )
        parser.add_argument(
            "--workspace-id",
            type=str,
            default="",
            help="Restrict processing to articles in a specific workspace UUID.",
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=10,
            help="HTTP timeout in seconds per request (default: 10).",
        )
        parser.add_argument(
            "--upload-cloudinary",
            action="store_true",
            help="Upload only explicitly authorized images to Cloudinary when configured.",
        )
        parser.add_argument(
            "--include-non-https",
            action="store_true",
            help="Also re-check articles whose existing image_url is not HTTPS.",
        )
        parser.add_argument(
            "--discover-wikimedia",
            action="store_true",
            help="Search Wikimedia Commons for verified CC0, public domain, or CC BY photos when missing.",
        )

    def handle(self, *args, **options) -> None:
        dry_run: bool = bool(options["dry_run"])
        limit: int = max(0, int(options["limit"] or 0))
        timeout: int = max(3, min(30, int(options["timeout"] or 10)))
        upload_cloudinary: bool = bool(options["upload_cloudinary"])
        include_non_https: bool = bool(options["include_non_https"])
        discover_wikimedia: bool = bool(options["discover_wikimedia"])
        raw_article_id: str = str(options["article_id"] or "").strip()
        raw_workspace_id: str = str(options["workspace_id"] or "").strip()

        qs = NewsArticle.objects.select_related("primary_source", "workspace").all().order_by("-published_at", "-created_at")

        if raw_article_id:
            try:
                article_uuid = uuid.UUID(raw_article_id)
            except (TypeError, ValueError) as exc:
                raise CommandError(f"Invalid --article-id UUID: {raw_article_id}") from exc
            qs = qs.filter(id=article_uuid)
        else:
            missing_filter = Q(image_url__isnull=True) | Q(image_url="")
            if include_non_https:
                missing_filter |= ~Q(image_url__startswith="https://")
            qs = qs.filter(missing_filter)

        if raw_workspace_id:
            try:
                ws_uuid = uuid.UUID(raw_workspace_id)
            except (TypeError, ValueError) as exc:
                raise CommandError(f"Invalid --workspace-id UUID: {raw_workspace_id}") from exc
            qs = qs.filter(workspace_id=ws_uuid)

        if limit > 0:
            qs = qs[:limit]

        articles = list(qs)
        if not articles:
            self.stdout.write("No matching NewsArticle records need image backfill.")
            return

        mode_label = "DRY RUN" if dry_run else "LIVE DB UPDATE"
        self.stdout.write(f"Starting backfill_news_images ({mode_label}) for {len(articles)} article(s)...")

        feed_cache: dict[str, tuple[dict[str, dict[str, Any]], str]] = {}
        counts = {
            "processed": 0,
            "resolved_urls": 0,
            "unresolved_urls": 0,
            "found": 0,
            "updated": 0,
            "would_update": 0,
            "missing": 0,
            "restricted": 0,
            "failed": 0,
            "skipped": 0,
        }

        for art in articles:
            counts["processed"] += 1
            existing_url = (art.image_url or "").strip()
            if existing_url.startswith("https://") and not raw_article_id:
                counts["skipped"] += 1
                self.stdout.write(f"  [skipped]    {art.id} already has HTTPS image_url")
                continue

            entry = None
            source = art.primary_source
            source_name = (art.publisher_name or (source.name if source else "")).strip()
            if source and getattr(source, "url", ""):
                feed_url = source.url.strip()
                if feed_url not in feed_cache:
                    feed_cache[feed_url] = _load_feed_entry_map(feed_url, timeout=max(timeout, 12))
                entry_map, _feed_err = feed_cache[feed_url]
                entry = entry_map.get(_normalize_entry_url(art.canonical_url)) or (
                    entry_map.get(_normalize_entry_url(art.aggregator_url)) if getattr(art, "aggregator_url", "") else None
                )

            target_url = art.canonical_url
            resolved_pub_url = ""
            pub_status = "direct"
            if is_aggregator_article_url(target_url):
                pub_res = resolve_publisher_url(target_url, entry=entry, timeout=timeout)
                pub_status = pub_res["status"]
                if pub_status == "resolved" and pub_res["publisher_url"]:
                    resolved_pub_url = pub_res["publisher_url"][:600]
                    target_url = resolved_pub_url
                    counts["resolved_urls"] += 1
                else:
                    counts["unresolved_urls"] += 1

            diag = resolve_article_image(
                article_url=target_url,
                source_name=source_name,
                entry=entry,
                timeout=timeout,
                validate_image=True,
                upload_to_cloudinary=(upload_cloudinary and not dry_run),
                public_id_hint=f"art_{art.id}",
                license_hint=(art.image_license or "").strip(),
                allow_publisher_resolve=False if is_aggregator_article_url(target_url) else True,
            )
            if not resolved_pub_url and diag.get("resolved_publisher_url"):
                resolved_pub_url = diag["resolved_publisher_url"][:600]
                pub_status = "resolved"
                counts["resolved_urls"] += 1

            st = diag["status"]
            eff_img_status = compute_article_image_status(
                article_url=resolved_pub_url or art.canonical_url,
                image_url=diag["image_url"] if (st == "found" and diag["image_url"]) else existing_url,
                image_license=diag["image_license"] if st == "found" else (art.image_license or ""),
                resolve_status=st,
                publisher_url_status=pub_status,
            )

            if st == "found" and diag["image_url"]:
                counts["found"] += 1
                dims = f" {diag['dimensions']}" if diag["dimensions"] else ""
                if dry_run:
                    counts["would_update"] += 1
                    pub_note = f" [resolved={resolved_pub_url[:80]}]" if resolved_pub_url else ""
                    self.stdout.write(
                        f"  [found]      {art.id} ({diag['origin']}{dims}) -> {diag['image_url'][:100]} "
                        f"[rights={diag['rights_status']}]{pub_note} (dry-run: not saved)"
                    )
                else:
                    update_fields = ["image_status", "image_error", "updated_at"]
                    # Never overwrite an existing verified HTTPS image unless explicitly empty or non-HTTPS
                    if not existing_url or (include_non_https and not existing_url.startswith("https://")):
                        art.image_url = diag["image_url"][:600]
                        art.image_license = diag["image_license"][:160]
                        update_fields.extend(["image_url", "image_license"])
                    if resolved_pub_url and resolved_pub_url != art.canonical_url:
                        conflict = NewsArticle.objects.filter(
                            workspace_id=art.workspace_id, canonical_url=resolved_pub_url
                        ).exclude(pk=art.pk).exists()
                        if not conflict:
                            if not art.aggregator_url and is_aggregator_article_url(art.canonical_url):
                                art.aggregator_url = art.canonical_url[:600]
                                update_fields.append("aggregator_url")
                            art.canonical_url = resolved_pub_url
                            update_fields.append("canonical_url")
                    art.image_status = eff_img_status
                    art.image_error = ""
                    art.save(update_fields=list(dict.fromkeys(update_fields)))
                    counts["updated"] += 1
                    self.stdout.write(
                        f"  [updated]    {art.id} ({diag['origin']}{dims}) -> {art.image_url[:100]} "
                        f"[rights={diag['rights_status']}]"
                    )
            else:
                if not dry_run:
                    update_fields = ["image_status", "image_error", "updated_at"]
                    if resolved_pub_url and resolved_pub_url != art.canonical_url:
                        conflict = NewsArticle.objects.filter(
                            workspace_id=art.workspace_id, canonical_url=resolved_pub_url
                        ).exclude(pk=art.pk).exists()
                        if not conflict:
                            if not art.aggregator_url and is_aggregator_article_url(art.canonical_url):
                                art.aggregator_url = art.canonical_url[:600]
                                update_fields.append("aggregator_url")
                            art.canonical_url = resolved_pub_url
                            update_fields.append("canonical_url")
                    art.image_status = eff_img_status
                    art.image_error = str(diag.get("reason") or "")[:300]
                    art.save(update_fields=list(dict.fromkeys(update_fields)))
                if discover_wikimedia and not dry_run and not art.text_only_approved:
                    from apps.news.wikimedia import discover_and_apply_licensed_image

                    disc = discover_and_apply_licensed_image(
                        art,
                        timeout=timeout,
                        validate_remote_bytes=True,
                    )
                    if disc.get("status") in {"auto_approved", "discovered_pending"}:
                        counts["found"] += 1
                        counts["updated"] += 1
                        self.stdout.write(
                            f"  [wikimedia]  {art.id} -> {disc['status']} [rights={disc['rights_status']}]"
                        )
                        continue
                if st == "restricted":
                    counts["restricted"] += 1
                    self.stdout.write(f"  [restricted] {art.id} | {art.title[:60]} | {diag['reason']}")
                elif st == "failed":
                    counts["failed"] += 1
                    self.stdout.write(f"  [failed]     {art.id} | {art.title[:60]} | {diag['reason']}")
                else:
                    counts["missing"] += 1
                    self.stdout.write(f"  [missing]    {art.id} | {art.title[:60]} | {diag['reason']}")

        update_key = "would_update" if dry_run else "updated"
        self.stdout.write(
            f"\nSummary ({mode_label}): processed={counts['processed']} "
            f"resolved_urls={counts['resolved_urls']} unresolved_urls={counts['unresolved_urls']} "
            f"extracted_images={counts['found']} {update_key}={counts[update_key]} "
            f"missing={counts['missing']} restricted={counts['restricted']} "
            f"failed_downloads={counts['failed']} skipped={counts['skipped']}"
        )
