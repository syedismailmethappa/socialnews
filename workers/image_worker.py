"""
Branded Pillow image & carousel rendering worker executed by GitHub Actions.
Claims render_image / render_carousel jobs, fetches approved news headlines,
brand settings, and template metadata from Django, renders 1080x1350 Unicode PNGs
(English, Tamil, Hindi) with automatic font sizing and wrapping, uploads to
Cloudinary, registers real MediaAsset records, creates drafts, and schedules
only when authorized and not in dry-run mode.
Never returns fake success or placeholder URLs.
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

if __package__:
    from .renderer_utils import render_news_graphic
    from .safe_media import (
        MAX_IMAGE_BYTES,
        UnsafeMediaError,
        download_secure_asset,
        is_rendered_output_url,
        render_temp_workspace,
    )
    from .tamil_narration import (
        detect_foreign_scripts,
        format_foreign_script_error,
        validate_tamil_visual_text,
    )
    from .worker_client import WorkerClient
else:
    from renderer_utils import render_news_graphic
    from safe_media import (
        MAX_IMAGE_BYTES,
        UnsafeMediaError,
        download_secure_asset,
        is_rendered_output_url,
        render_temp_workspace,
    )
    from tamil_narration import (
        detect_foreign_scripts,
        format_foreign_script_error,
        validate_tamil_visual_text,
    )
    from worker_client import WorkerClient

IMAGE_ALLOWED_FORMATS = {"png", "jpg", "webp"}


class ImageWorkerError(RuntimeError):
    """Raised when required credentials, approved content, or uploads fail."""


def _require_cloudinary_config() -> dict[str, str]:
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    if not (cloud_name and api_key and api_secret):
        raise ImageWorkerError(
            "Missing Cloudinary credentials (CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET)."
        )
    return {"cloud_name": cloud_name, "api_key": api_key, "api_secret": api_secret}


def _upload_image_to_cloudinary(png_path: Path, folder: str, public_id: str) -> dict[str, Any]:
    import cloudinary
    import cloudinary.uploader

    cfg = _require_cloudinary_config()
    cloudinary.config(**cfg, secure=True)
    result = cloudinary.uploader.upload(
        str(png_path),
        resource_type="image",
        folder=folder,
        public_id=public_id,
        overwrite=True,
    )
    secure_url = result.get("secure_url")
    if not secure_url:
        raise ImageWorkerError(f"Cloudinary upload returned no secure_url for {png_path.name}.")
    return result


def _verify_public_url(url: str, expected_prefix: str = "image/") -> None:
    resp = requests.head(url, timeout=15, allow_redirects=True)
    if resp.status_code >= 400:
        raise ImageWorkerError(f"Uploaded asset URL returned HTTP {resp.status_code}: {url}")
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if ctype and not ctype.startswith(expected_prefix):
        raise ImageWorkerError(f"Uploaded asset URL has unexpected Content-Type '{ctype}' (expected {expected_prefix}*).")


def _parse_dimensions(template_format: str | None) -> tuple[int, int]:
    if template_format == "1080x1080":
        return 1080, 1080
    if template_format == "1080x1920":
        return 1080, 1920
    return 1080, 1350


def _try_download_optional_image(url: str, cache_dir: Path, license_name: str = "") -> tuple[Path | None, str]:
    cleaned = (url or "").strip()
    if not cleaned:
        return None, ""
    if is_rendered_output_url(cleaned):
        return None, f"Blocked previously rendered graphic URL from background reuse ({cleaned[:80]})."
    try:
        asset = download_secure_asset(
            cleaned,
            cache_dir=cache_dir,
            allowed_formats=IMAGE_ALLOWED_FORMATS,
            max_bytes=MAX_IMAGE_BYTES,
            license_name=license_name or "Source feed / verify license",
        )
        return asset.path, ""
    except (UnsafeMediaError, requests.RequestException) as exc:
        return None, f"Skipped unsafe/unavailable asset ({cleaned[:80]}): {exc}"


def _build_caption(article: dict[str, Any], brand_name: str, default_hashtags: list[str]) -> tuple[str, list[str]]:
    caption = (article.get("caption") or "").strip()
    source_line = f"Source: {article.get('publisher_name', 'Verified news desk')}"
    credit = (article.get("image_credit") or "").strip()
    lic_type = (article.get("image_license_type") or "").strip()
    visual_label_ta = (article.get("visual_label_ta") or "").strip()
    attr_line = ""
    if not article.get("text_only_approved") and credit:
        attr_prefix = "" if credit.lower().startswith(("photo", "video", "image", "ai ")) else "Photo: "
        attr_line = f"{attr_prefix}{credit}" + (f" ({lic_type})" if lic_type else "")
        if visual_label_ta:
            attr_line = f"{visual_label_ta} • {attr_line}"
    if not caption:
        parts = [
            article.get("headline", "").strip(),
            article.get("summary", "").strip(),
            source_line + (f"\n{attr_line}" if attr_line else ""),
            f"— {brand_name}",
        ]
        caption = "\n\n".join(p for p in parts if p)
    elif attr_line and credit not in caption:
        caption = f"{caption}\n\n{attr_line}"
    tags = [t if str(t).startswith("#") else f"#{t}" for t in (article.get("hashtags") or default_hashtags) if str(t).strip()]
    return caption, tags[:15]


def _process_job(client: WorkerClient, job: dict[str, Any]) -> None:
    job_id = job["id"]
    job_type = job.get("job_type", "render_image")
    payload = job.get("payload") or {}
    raw_dry_run = payload.get("dry_run", True)
    dry_run = False if raw_dry_run is False else True

    client.heartbeat(job_id, progress_percent=5, status_label="fetching_context")
    _require_cloudinary_config()
    context = client.fetch_job_context(job_id)

    workspace = context.get("workspace") or {}
    brand = context.get("brand_kit") or {}
    template = context.get("template") or {}
    articles: list[dict[str, Any]] = (context.get("articles") or [])[:10]

    is_rolling_24_7 = bool(
        workspace.get("rolling_24_7")
        or (
            workspace.get("auto_24_7_enabled")
            and workspace.get("schedule_mode") != "fixed_batches"
        )
    )
    slot_id_top = str(payload.get("daily_reel_slot_id") or "").strip()
    language = str(
        payload.get("language")
        or ("ta" if is_rolling_24_7 else (workspace.get("preferred_languages") or ["en"])[0])
        or ("ta" if is_rolling_24_7 else "en")
    ).lower()

    if is_rolling_24_7:
        skip_reason = ""
        if job_type == "render_carousel":
            skip_reason = "Legacy carousel rendering is disabled for rolling 24/7 workspaces."
        elif not slot_id_top:
            skip_reason = "Legacy non-slot bulk image rendering is disabled for rolling 24/7 workspaces."
        elif language != "ta":
            skip_reason = f"Non-Tamil automatic image rendering ('{language}') is disabled for rolling 24/7 workspaces."
        if skip_reason:
            client.heartbeat(job_id, progress_percent=100, status_label="skipped_rolling_legacy")
            client.complete(
                job_id,
                succeeded=True,
                result={
                    "job_type": job_type,
                    "dry_run": dry_run,
                    "skipped": True,
                    "reason": skip_reason,
                    "rendered_count": 0,
                    "media_assets": [],
                    "drafts": [],
                    "chained_jobs": [],
                    "warnings": [],
                },
            )
            return

    if not articles:
        raise ImageWorkerError("No eligible approved/selected news articles found for image rendering.")

    brand_name = brand.get("brand_name") or workspace.get("name") or "NewsPilot AI"
    brand_primary = brand.get("primary_color") or "#090D16"
    brand_accent = brand.get("accent_color") or "#3B82F6"
    default_hashtags = list(brand.get("default_hashtags") or [])
    width, height = _parse_dimensions(template.get("format") or payload.get("format") or "1080x1350")
    date_label = payload.get("date_label") or datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y")
    warnings: list[str] = []
    uploaded_assets: list[dict[str, Any]] = []
    created_drafts: list[dict[str, Any]] = []

    with render_temp_workspace(prefix="newspilot_img_") as work_dir:
        cache_dir = work_dir / "cache"
        logo_path, logo_warn = _try_download_optional_image(brand.get("logo_url", ""), cache_dir, "Workspace brand logo")
        if logo_warn:
            warnings.append(logo_warn)

        if job_type == "render_carousel":
            client.heartbeat(job_id, progress_percent=15, status_label="rendering_carousel")
            slide_asset_ids: list[str] = []
            article_ids: list[str] = []
            source_names: list[str] = []
            total = len(articles)

            for idx, art in enumerate(articles, start=1):
                bg_path, bg_warn = _try_download_optional_image(
                    art.get("image_url", ""), cache_dir, art.get("image_license", "")
                )
                if bg_warn:
                    warnings.append(bg_warn)

                out_png = work_dir / f"carousel_slide_{idx:02d}.png"
                slide_headline = art.get("headline") or art.get("title") or "Verified News Update"
                slide_summary = art.get("summary") or art.get("excerpt") or ""
                slide_caption = art.get("caption") or ""
                slide_lang = (art.get("language") or language).lower()
                if slide_lang == "ta":
                    ok_sh, errs_sh, _ = validate_tamil_visual_text(
                        slide_headline, field_name=f"slide[{idx}].headline", min_tamil_chars=2, allow_empty=False
                    )
                    ok_ss, errs_ss, _ = validate_tamil_visual_text(
                        slide_summary, field_name=f"slide[{idx}].summary", min_tamil_chars=4, allow_empty=True
                    )
                    ok_sc, errs_sc, _ = validate_tamil_visual_text(
                        slide_caption, field_name=f"slide[{idx}].caption", min_tamil_chars=2, allow_empty=True, allow_hashtags=True
                    )
                    foreign_hits = detect_foreign_scripts(
                        f"{slide_headline}\n{slide_summary}\n{slide_caption}",
                        expected_lang="ta",
                    )
                    ta_errs = list(dict.fromkeys([*errs_sh, *errs_ss, *errs_sc]))
                    if foreign_hits:
                        ta_errs.append(format_foreign_script_error(foreign_hits))
                    if not (ok_sh and ok_ss and ok_sc) or ta_errs:
                        raise ImageWorkerError(
                            f"Tamil carousel slide {idx} text validation failed: {'; '.join(ta_errs)[:320]}"
                        )
                is_ill = (bg_path is None) or (str(art.get("image_visual_type") or "actual").lower() not in {"actual", ""})
                render_news_graphic(
                    out_png,
                    width=width,
                    height=height,
                    headline=slide_headline,
                    summary=slide_summary,
                    category=art.get("category") or "News",
                    date_label=date_label,
                    source_label=art.get("publisher_name") or "Verified Source",
                    brand_name=brand_name,
                    language=slide_lang,
                    headline_number=idx,
                    brand_primary=brand_primary,
                    brand_accent=brand_accent,
                    background_image_path=bg_path,
                    logo_path=logo_path,
                    is_illustrative=is_ill,
                    visual_label_ta="" if bg_path is None else str(art.get("visual_label_ta") or ""),
                    image_credit="" if bg_path is None else str(art.get("image_credit") or ""),
                )

                pub_id = f"{job_id}_slide_{idx:02d}"
                upload = _upload_image_to_cloudinary(out_png, "newspilot_ai/carousels", pub_id)
                _verify_public_url(upload["secure_url"], "image/")

                is_ai_ill = (
                    str(art.get("image_visual_type") or art.get("image_source") or "").strip().lower() == "ai_illustration"
                )
                media_rec = client.register_media_asset(
                    job_id,
                    {
                        "title": f"Carousel Slide {idx:02d} — {date_label}",
                        "asset_type": "carousel_slide",
                        "asset_role": "carousel_slide",
                        "is_generated_output": True,
                        "is_rights_verified": False,
                        "source_provider": "image_worker",
                        "url": upload["secure_url"],
                        "storage_provider": "cloudinary",
                        "storage_public_id": upload.get("public_id", ""),
                        "mime_type": "image/png",
                        "file_size_bytes": out_png.stat().st_size,
                        "width": width,
                        "height": height,
                        "is_ai_generated": is_ai_ill,
                        "license_name": "Rendered IsmaNEWS Carousel Graphic",
                        "attribution_text": (
                            f"Rendered carousel slide | Source: {art.get('publisher_name') or 'Verified Source'}"
                        )[:255],
                    },
                )
                slide_asset_ids.append(media_rec["id"])
                if art.get("id"):
                    article_ids.append(art["id"])
                if art.get("publisher_name") and art["publisher_name"] not in source_names:
                    source_names.append(art["publisher_name"])
                uploaded_assets.append({"slide": idx, "url": upload["secure_url"], "media_id": media_rec["id"]})
                pct = 15 + int((idx / max(1, total)) * 75)
                client.heartbeat(job_id, progress_percent=pct, status_label=f"uploaded_slide_{idx}_of_{total}")

            bullet_lines = [f"{i}. {a.get('headline') or a.get('title')}" for i, a in enumerate(articles, start=1)]
            carousel_caption = f"Top {len(articles)} Verified Headlines — {date_label}\n\n" + "\n".join(bullet_lines)
            carousel_caption += f"\n\nSources: {', '.join(source_names[:5])}\n— {brand_name}"
            draft_res = client.create_draft_and_schedule(
                job_id,
                {
                    "title": f"Daily News Carousel — {date_label}",
                    "post_type": "carousel",
                    "language": language,
                    "caption": carousel_caption,
                    "hashtags": [t if str(t).startswith("#") else f"#{t}" for t in default_hashtags][:15],
                    "source_attribution": ", ".join(source_names[:5]),
                    "article_ids": article_ids,
                    "media_asset_ids": slide_asset_ids,
                    "dry_run": dry_run,
                    "schedule": bool(payload.get("schedule", not dry_run)),
                },
            )
            created_drafts.append(draft_res)

        else:
            # Render individual branded news image posts (1080x1350 default)
            total = len(articles)
            slot_id = str(payload.get("daily_reel_slot_id") or "").strip()
            for idx, art in enumerate(articles, start=1):
                is_text_only = bool(art.get("text_only_approved"))
                if is_text_only:
                    bg_path, bg_warn = None, ""
                else:
                    bg_path, bg_warn = _try_download_optional_image(
                        art.get("image_url", ""), cache_dir, art.get("image_license", "")
                    )
                if bg_warn:
                    warnings.append(bg_warn)

                out_png = work_dir / f"news_card_{idx:02d}.png"
                headline = art.get("headline") or art.get("title") or "Verified News Update"
                summary = art.get("summary") or art.get("excerpt") or ""
                art_caption = art.get("caption") or ""
                art_lang = ("ta" if (is_rolling_24_7 or language == "ta") else (art.get("language") or language)).lower()
                if art_lang == "ta":
                    ok_h, errs_h, _ = validate_tamil_visual_text(
                        headline, field_name="headline", min_tamil_chars=2, allow_empty=False
                    )
                    ok_s, errs_s, _ = validate_tamil_visual_text(
                        summary, field_name="summary", min_tamil_chars=4, allow_empty=True
                    )
                    ok_c, errs_c, _ = validate_tamil_visual_text(
                        art_caption, field_name="caption", min_tamil_chars=2, allow_empty=True, allow_hashtags=True
                    )
                    foreign_hits = detect_foreign_scripts(
                        f"{headline}\n{summary}\n{art_caption}",
                        expected_lang="ta",
                    )
                    ta_errs = list(dict.fromkeys([*errs_h, *errs_s, *errs_c]))
                    if foreign_hits:
                        ta_errs.append(format_foreign_script_error(foreign_hits))
                    if not (ok_h and ok_s and ok_c) or ta_errs:
                        raise ImageWorkerError(
                            f"Tamil image text validation failed: {'; '.join(ta_errs)[:320]}"
                        )
                photo_credit = "" if (is_text_only or bg_path is None) else (art.get("image_credit") or "").strip()
                src_label = art.get("publisher_name") or "Verified Source"
                visual_label_ta = "" if (is_text_only or bg_path is None) else str(art.get("visual_label_ta") or "").strip()
                is_ill = (bg_path is None) or (str(art.get("image_visual_type") or "actual").lower() not in {"actual", ""})

                render_news_graphic(
                    out_png,
                    width=width,
                    height=height,
                    headline=headline,
                    summary=summary,
                    category=art.get("category") or "News",
                    date_label=date_label,
                    source_label=src_label,
                    brand_name=brand_name,
                    language=art_lang,
                    headline_number=idx,
                    brand_primary=brand_primary,
                    brand_accent=brand_accent,
                    background_image_path=bg_path,
                    logo_path=logo_path,
                    is_illustrative=is_ill,
                    visual_label_ta=visual_label_ta,
                    image_credit=photo_credit,
                )

                pub_id = f"{job_id}_img_{idx:02d}"
                upload = _upload_image_to_cloudinary(out_png, "newspilot_ai/images", pub_id)
                _verify_public_url(upload["secure_url"], "image/")

                attribution_text = art.get("publisher_name") or ""
                if photo_credit:
                    lic_short = (art.get("image_license_type") or "").strip()
                    attribution_text = f"{attribution_text}; Photo: {photo_credit}" + (f" ({lic_short})" if lic_short else "")
                is_ai_ill = (
                    str(art.get("image_visual_type") or art.get("image_source") or "").strip().lower() == "ai_illustration"
                )
                media_rec = client.register_media_asset(
                    job_id,
                    {
                        "title": f"Rendered News Card: {headline[:120]}",
                        "asset_type": "image",
                        "asset_role": "rendered_image",
                        "is_generated_output": True,
                        "is_rights_verified": False,
                        "source_provider": "image_worker",
                        "url": upload["secure_url"],
                        "storage_provider": "cloudinary",
                        "storage_public_id": upload.get("public_id", ""),
                        "mime_type": "image/png",
                        "file_size_bytes": out_png.stat().st_size,
                        "width": width,
                        "height": height,
                        "is_ai_generated": is_ai_ill,
                        "license_name": "Rendered IsmaNEWS Graphic",
                        "attribution_text": f"Rendered graphic | {attribution_text}"[:255],
                    },
                )
                caption, tags = _build_caption(art, brand_name, default_hashtags)
                if art_lang == "ta":
                    cap_foreign = detect_foreign_scripts(caption, expected_lang="ta")
                    if cap_foreign:
                        raise ImageWorkerError(
                            f"Tamil image caption validation failed: {format_foreign_script_error(cap_foreign)}"
                        )
                draft_payload: dict[str, Any] = {
                    "title": headline[:190],
                    "post_type": "image",
                    "language": art_lang,
                    "caption": caption,
                    "hashtags": tags,
                    "source_attribution": attribution_text[:255],
                    "article_ids": [art["id"]] if art.get("id") else [],
                    "media_asset_ids": [media_rec["id"]],
                    "dry_run": dry_run,
                    "schedule": bool(payload.get("schedule", not dry_run)),
                }
                if slot_id and total == 1:
                    draft_payload["daily_reel_slot_id"] = slot_id
                draft_res = client.create_draft_and_schedule(job_id, draft_payload)
                uploaded_assets.append({"index": idx, "url": upload["secure_url"], "media_id": media_rec["id"]})
                created_drafts.append(draft_res)
                pct = 10 + int((idx / max(1, total)) * 80)
                client.heartbeat(job_id, progress_percent=pct, status_label=f"rendered_{idx}_of_{total}")

    chained_jobs: list[str] = []
    if not is_rolling_24_7:
        if payload.get("chain_carousel") and job_type == "render_image":
            nxt = client.enqueue_downstream_job(
                job_id,
                "render_carousel",
                {
                    "language": language,
                    "date_label": date_label,
                    "dry_run": dry_run,
                    "chain_video": bool(payload.get("chain_video", False)),
                    "schedule": bool(payload.get("schedule", not dry_run)),
                },
                dry_run=dry_run,
            )
            if nxt.get("job_id"):
                chained_jobs.append(nxt["job_id"])
        elif payload.get("chain_video"):
            nxt = client.enqueue_downstream_job(
                job_id,
                "render_video",
                {
                    "language": language,
                    "date_label": date_label,
                    "dry_run": dry_run,
                    "schedule": bool(payload.get("schedule", not dry_run)),
                },
                dry_run=dry_run,
            )
            if nxt.get("job_id"):
                chained_jobs.append(nxt["job_id"])

    client.heartbeat(job_id, progress_percent=100, status_label="completed")
    client.complete(
        job_id,
        succeeded=True,
        result={
            "job_type": job_type,
            "dry_run": dry_run,
            "rendered_count": len(uploaded_assets),
            "media_assets": uploaded_assets,
            "drafts": created_drafts,
            "chained_jobs": chained_jobs,
            "warnings": warnings,
        },
    )


def main() -> None:
    client = WorkerClient()
    client.wake_backend()
    while True:
        job = client.claim_job(["render_image", "render_carousel"])
        if not job:
            print("No pending image/carousel jobs.")
            break
        job_id = job["id"]
        try:
            _process_job(client, job)
            print(f"Completed image job {job_id}.")
        except Exception as exc:
            print(f"Image job {job_id} failed: {exc}")
            client.complete(job_id, succeeded=False, error=str(exc)[:1000])


if __name__ == "__main__":
    main()
