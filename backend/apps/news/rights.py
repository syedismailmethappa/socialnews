"""Image rights classification, invalidation, video sync, and audit helpers."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from django.utils import timezone

from apps.ai_agents.services import classify_image_rights

IMAGE_LICENSE_TYPES: dict[str, str] = {
    "owned": "Owned / Original photograph",
    "licensed_agency": "Licensed agency / stock",
    "publisher_permission": "Written publisher permission",
    "cc_by": "Creative Commons CC-BY",
    "cc_by_sa": "Creative Commons CC-BY-SA",
    "cc0": "CC0 / Public domain dedication",
    "public_domain": "Public domain",
    "editorial_handout": "Official press / handout",
    "pexels_license": "Pexels License (attribution required)",
    "unsplash_license": "Unsplash License (hotlink & attribution required)",
    "ai_generated_original": "Original AI-generated illustration",
}

VISUAL_LABELS_TA: dict[str, str] = {
    "actual": "",
    "illustrative": "விளக்கப் படம்",
    "stock_video": "விளக்கக் காட்சி",
    "ai_illustration": "AI விளக்கப் படம்",
    "text_only": "",
}


def get_visual_label_ta(visual_type: str | None) -> str:
    """Return the clear Tamil disclosure label for non-actual news visuals."""
    key = str(visual_type or "actual").strip().lower()
    return VISUAL_LABELS_TA.get(key, "விளக்கப் படம்" if key and key != "actual" else "")

IMAGE_RIGHTS_STATUS_LABELS: dict[str, str] = {
    "missing": "Missing photo",
    "rights_pending": "Rights pending approval",
    "approved": "Rights approved",
    "text_only_approved": "Text-only approved",
    "rejected": "Rights rejected",
}

_DISALLOWED_EVIDENCE_SCHEMES = ("javascript:", "data:", "vbscript:", "file:")


def validate_permission_evidence(raw_evidence: object) -> tuple[bool, str, str]:
    """
    Validate permission evidence (plain text reference or safe HTTP/HTTPS URL).
    Returns (is_valid, cleaned_value, error_message).
    """
    value = str(raw_evidence or "").strip()
    if not value:
        return False, "", "Permission evidence (document reference, email ID, or license URL) is required."
    if len(value) > 1000:
        return False, "", "Permission evidence must be 1000 characters or fewer."
    lowered = value.lower()
    if any(lowered.startswith(scheme) for scheme in _DISALLOWED_EVIDENCE_SCHEMES):
        return False, "", "Permission evidence URL scheme is not allowed."
    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
            return False, "", "Permission evidence URL must be a valid HTTP or HTTPS link."
    return True, value, ""


def get_article_effective_rights_status(article: Any) -> str:
    """
    Return canonical rights status for a NewsArticle without auto-approving RSS/OG images:
    one of 'authorized', 'rights_pending', 'text_only_approved', 'rejected', or 'missing'.
    """
    stored_rights = str(getattr(article, "image_rights_status", "") or "").strip().lower()
    img_url = str(getattr(article, "image_url", "") or "").strip()
    text_only = bool(getattr(article, "text_only_approved", False))

    if stored_rights == "rejected":
        return "rejected"

    if stored_rights == "text_only_approved" and text_only:
        return "text_only_approved"

    if stored_rights == "rights_pending" and not text_only:
        return "rights_pending"

    if not img_url:
        return "text_only_approved" if text_only else "missing"

    if not img_url.startswith("https://"):
        return "rights_pending"

    if stored_rights == "approved":
        has_common_audit = bool(
            getattr(article, "image_rights_approved_at", None)
            and str(getattr(article, "image_license_type", "") or "").strip()
            and str(getattr(article, "image_credit", "") or "").strip()
            and str(getattr(article, "image_permission_evidence", "") or "").strip()
        )
        if not has_common_audit:
            return "rights_pending"
        # Human editorial approval
        if getattr(article, "image_rights_approved_by_id", None):
            return "authorized"
        # Strictly verified automated open-license / configured provider approval ONLY
        if bool(getattr(article, "image_auto_approved", False)):
            from apps.news.media_providers import is_generated_or_rendered_asset_url

            src = str(getattr(article, "image_source", "") or "").strip().lower()
            lic_type = str(getattr(article, "image_license_type", "") or "").strip().lower()
            src_page = str(getattr(article, "image_source_page_url", "") or "").strip()
            lic_url = str(getattr(article, "image_license_url", "") or "").strip()
            ev = getattr(article, "image_verification_evidence", None)
            ev_dict = ev if isinstance(ev, dict) else {}

            # Never auto-approve rendered news graphics, carousels, reels, thumbnails, or templates.
            lower_img = img_url.lower()
            if src == "ai_illustration":
                if any(
                    tok in lower_img
                    for tok in (
                        "newspilot_ai/images/",
                        "newspilot_ai/carousels/",
                        "newspilot_ai/reels/",
                        "newspilot_ai/thumbnails/",
                        "/graphics/",
                        "news_card_",
                        "carousel_slide_",
                        "reel_",
                        "thumb_",
                        "template_",
                    )
                ):
                    return "rights_pending"
            elif is_generated_or_rendered_asset_url(img_url):
                return "rights_pending"

            flags_ok = (
                ev_dict.get("provider") == src
                and ev_dict.get("license_verified") is True
                and ev_dict.get("relevance_verified") is True
                and ev_dict.get("attribution_verified") is True
            )
            if not flags_ok:
                return "rights_pending"

            if src == "wikimedia_commons":
                if (
                    lic_type in {"cc0", "public_domain", "cc_by"}
                    and src_page.startswith("https://commons.wikimedia.org/")
                    and lic_url.startswith("https://")
                    and ev_dict.get("current_event_safe") is True
                ):
                    if lic_type == "cc_by":
                        lic_url_low = lic_url.lower()
                        if (
                            not lic_url_low.startswith("https://creativecommons.org/licenses/by/")
                            or any(seg in lic_url_low for seg in ("-nc", "-nd", "-sa"))
                        ):
                            return "rights_pending"
                    return "authorized"
                return "rights_pending"

            if src == "nasa_media":
                src_host = (urlparse(src_page).hostname or "").lower()
                img_host = (urlparse(img_url).hostname or "").lower()
                nasa_page_ok = src_host in {"images.nasa.gov", "images-assets.nasa.gov", "www.nasa.gov", "nasa.gov"}
                nasa_img_ok = img_host.endswith("nasa.gov")
                if (
                    lic_type == "public_domain"
                    and nasa_page_ok
                    and nasa_img_ok
                    and ev_dict.get("third_party_copyright_free") is True
                    and ev_dict.get("logo_free") is True
                ):
                    return "authorized"
                return "rights_pending"

            if src == "pexels":
                src_host = (urlparse(src_page).hostname or "").lower()
                img_host = (urlparse(img_url).hostname or "").lower()
                visual_type = str(getattr(article, "image_visual_type", "") or "").strip().lower()
                if (
                    lic_type == "pexels_license"
                    and (src_host == "pexels.com" or src_host.endswith(".pexels.com"))
                    and (img_host == "images.pexels.com" or img_host.endswith(".pexels.com"))
                    and visual_type in {"illustrative", "stock_video"}
                    and bool(ev_dict.get("illustrative_labeled"))
                ):
                    return "authorized"
                return "rights_pending"

            if src == "unsplash":
                src_host = (urlparse(src_page).hostname or "").lower()
                img_host = (urlparse(img_url).hostname or "").lower()
                track_url = str(getattr(article, "image_download_tracking_url", "") or "").strip()
                attr_url = str(getattr(article, "image_attribution_url", "") or "").strip()
                visual_type = str(getattr(article, "image_visual_type", "") or "").strip().lower()
                if (
                    lic_type == "unsplash_license"
                    and (src_host == "unsplash.com" or src_host.endswith(".unsplash.com"))
                    and (img_host == "images.unsplash.com" or img_host.endswith(".unsplash.com"))
                    and track_url.startswith("https://api.unsplash.com/")
                    and "utm_source=" in attr_url
                    and visual_type == "illustrative"
                    and bool(ev_dict.get("hotlink_preserved"))
                    and bool(ev_dict.get("illustrative_labeled"))
                ):
                    return "authorized"
                return "rights_pending"

            if src == "workspace_library":
                orig_source_url = str(ev_dict.get("original_source_url") or "").strip()
                if (
                    lic_type in {"owned", "licensed_agency", "publisher_permission", "cc0", "public_domain", "cc_by"}
                    and bool(ev_dict.get("workspace_id"))
                    and str(ev_dict.get("workspace_id")) == str(getattr(article, "workspace_id", ""))
                    and bool(ev_dict.get("media_asset_id"))
                    and ev_dict.get("asset_role") == "source_photo"
                    and ev_dict.get("is_generated_output") is False
                    and orig_source_url.startswith("https://")
                    and not is_generated_or_rendered_asset_url(orig_source_url)
                ):
                    return "authorized"
                return "rights_pending"

            if src == "ai_illustration":
                visual_type = str(getattr(article, "image_visual_type", "") or "").strip().lower()
                if (
                    lic_type == "ai_generated_original"
                    and visual_type == "ai_illustration"
                    and bool(ev_dict.get("illustrative_labeled"))
                ):
                    return "authorized"
                return "rights_pending"

        return "rights_pending"

    if stored_rights == "rights_pending":
        return "rights_pending"

    # Backwards compatibility for pre-existing records migrated with blank image_rights_status
    return classify_image_rights(str(getattr(article, "image_license", "") or ""))


def get_article_rights_label(article: Any) -> str:
    eff = get_article_effective_rights_status(article)
    if eff == "authorized":
        if bool(getattr(article, "image_auto_approved", False)) and not getattr(article, "image_rights_approved_by_id", None):
            lic_type = str(getattr(article, "image_license_type", "") or "").upper().replace("_", " ")
            return f"Auto-approved ({lic_type})" if lic_type else "Auto-approved (open license)"
        return IMAGE_RIGHTS_STATUS_LABELS["approved"]
    return IMAGE_RIGHTS_STATUS_LABELS.get(eff, "Rights pending approval")


def check_article_rights_for_publishing(article: Any) -> tuple[bool, str]:
    """Check whether an article satisfies image rights requirements for publishing."""
    eff = get_article_effective_rights_status(article)
    title = str(getattr(article, "title", "") or "")[:60]
    if eff == "authorized":
        return True, ""
    if eff == "text_only_approved":
        return True, ""
    if eff == "rejected":
        return False, f"Image rights were rejected for article '{title}'. Replace the photo or approve text-only coverage."
    if eff == "missing":
        return False, f"Required news image is missing for article '{title}'; upload a licensed photo or approve text-only coverage."
    return False, f"Image rights are unresolved for article '{title}'; record permission and approve image rights before publishing."


def get_request_ip(request: Any) -> str | None:
    if request is None:
        return None
    forwarded = str(request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    remote = str(request.META.get("REMOTE_ADDR") or "").strip()
    return remote or None


def record_image_audit(
    *,
    workspace: Any,
    actor: Any,
    action: str,
    article: Any,
    details: dict[str, Any] | None = None,
    request: Any = None,
) -> None:
    """Persist an image rights audit record using the existing AuditLog model."""
    from apps.analytics.models import AuditLog

    safe_details = dict(details or {})
    safe_details.setdefault("article_title", str(getattr(article, "title", "") or "")[:140])
    AuditLog.objects.create(
        workspace=workspace,
        actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        action=action[:120],
        target_type="news_article",
        target_id=str(article.id),
        ip_address=get_request_ip(request),
        details=safe_details,
    )


def apply_image_change_invalidation(
    article: Any,
    *,
    new_image_url: str,
    new_source: str = "",
    credit: str = "",
    license_label: str = "",
) -> list[str]:
    """
    Invalidate any previous image rights approval whenever an article's image URL changes.
    Never auto-approves the new image — always sets rights_pending (or missing if cleared).
    """
    now = timezone.now()
    cleaned_url = (new_image_url or "").strip()[:600]
    article.image_url = cleaned_url
    article.image_source = (new_source or article.image_source or "manual_url").strip()[:64]
    article.image_credit = (credit or "").strip()[:180]
    article.image_license_type = ""
    article.image_license_url = ""
    article.image_source_page_url = ""
    article.image_permission_evidence = ""
    article.image_verification_evidence = {}
    article.image_auto_approved = False
    article.image_visual_type = "actual"
    article.image_media_type = "image"
    article.image_download_tracking_url = ""
    article.image_attribution_url = ""
    article.image_rights_note = ""
    article.image_rights_approved_by = None
    article.image_rights_approved_at = None
    article.image_updated_at = now
    article.image_error = ""

    if cleaned_url:
        article.image_rights_status = "rights_pending"
        article.image_status = "rights_pending"
        article.image_license = (
            (license_label or "").strip()[:160]
            or f"Unverified ({article.image_source}) — verify editorial rights"[:160]
        )
        # Replacing with a photo supersedes prior text-only coverage approval
        article.text_only_approved = False
        article.text_only_approved_by = None
        article.text_only_approved_at = None
        article.text_only_reason = ""
    else:
        article.image_rights_status = "missing"
        article.image_status = "manual_required"
        article.image_license = ""

    return [
        "image_url",
        "image_source",
        "image_source_page_url",
        "image_credit",
        "image_license_type",
        "image_license_url",
        "image_license",
        "image_permission_evidence",
        "image_verification_evidence",
        "image_auto_approved",
        "image_visual_type",
        "image_media_type",
        "image_download_tracking_url",
        "image_attribution_url",
        "image_rights_note",
        "image_rights_status",
        "image_status",
        "image_error",
        "image_rights_approved_by",
        "image_rights_approved_at",
        "image_updated_at",
        "text_only_approved",
        "text_only_approved_by",
        "text_only_approved_at",
        "text_only_reason",
    ]


def record_invalidated_media_asset(ds: dict[str, Any], media_id: object) -> None:
    """Record an outdated rendered MediaAsset ID inside design_settings without deleting DB history."""
    mid = str(media_id or "").strip()
    if not mid:
        return
    existing = ds.get("invalidated_media_asset_ids")
    items = [str(x).strip() for x in existing if str(x).strip()] if isinstance(existing, list) else []
    if mid not in items:
        items.append(mid)
    ds["invalidated_media_asset_ids"] = items[-50:]


def sync_article_to_video_projects(
    article: Any,
    *,
    image_changed: bool = False,
    clear_scene_overrides: bool = False,
    reason: str = "",
) -> int:
    """
    Synchronize an article's latest photo and licensing metadata into exact matching
    VideoScenes and linked VideoProjects in the same workspace.
    Flags rendered projects as requiring re-render and invalidates outdated MP4 IDs
    when source images or text-only approval change.
    """
    from apps.videos.models import VideoProject, VideoScene

    now_iso = timezone.now().isoformat()
    rights_status = get_article_effective_rights_status(article)
    approved_credit = (article.image_credit or article.publisher_name or "").strip()[:180]
    art_id_str = str(article.id)
    is_text_only = bool(getattr(article, "text_only_approved", False)) or rights_status == "text_only_approved"
    should_clear_overrides = bool(clear_scene_overrides or is_text_only)

    matched_scenes = list(
        VideoScene.objects.select_related("project")
        .filter(source_article_id=article.id, project__workspace_id=article.workspace_id)
    )
    project_ids: set[Any] = {sc.project_id for sc in matched_scenes}
    for pid in VideoProject.objects.filter(
        workspace_id=article.workspace_id,
        source_articles=article,
    ).values_list("id", flat=True):
        project_ids.add(pid)

    if not project_ids:
        return 0

    for sc in matched_scenes:
        update_fields: list[str] = []
        if is_text_only:
            # Ensure cached publisher/uploaded photos cannot leak into text-only re-renders
            if sc.media_asset_id is not None:
                sc.media_asset = None
                update_fields.append("media_asset")
        else:
            if approved_credit and (image_changed or rights_status == "authorized" or not sc.source_credit):
                sc.source_credit = approved_credit
                update_fields.append("source_credit")
            if should_clear_overrides and sc.media_asset_id is not None:
                sc.media_asset = None
                update_fields.append("media_asset")
        if update_fields:
            update_fields.append("updated_at")
            sc.save(update_fields=update_fields)

    projects = list(VideoProject.objects.filter(id__in=project_ids, workspace_id=article.workspace_id))
    for proj in projects:
        ds = dict(proj.design_settings) if isinstance(proj.design_settings, dict) else {}
        synced_map = dict(ds.get("synced_article_images")) if isinstance(ds.get("synced_article_images"), dict) else {}
        synced_map[art_id_str] = {
            "article_id": art_id_str,
            "image_url": (article.image_url or "").strip(),
            "image_source": (article.image_source or "").strip(),
            "image_source_page_url": (getattr(article, "image_source_page_url", "") or "").strip(),
            "image_credit": approved_credit,
            "image_license": (article.image_license or "").strip(),
            "image_license_type": (article.image_license_type or "").strip(),
            "image_license_url": (getattr(article, "image_license_url", "") or "").strip(),
            "image_auto_approved": bool(getattr(article, "image_auto_approved", False)),
            "image_visual_type": str(getattr(article, "image_visual_type", "actual") or "actual"),
            "image_media_type": str(getattr(article, "image_media_type", "image") or "image"),
            "image_attribution_url": str(getattr(article, "image_attribution_url", "") or "").strip(),
            "image_download_tracking_url": str(getattr(article, "image_download_tracking_url", "") or "").strip(),
            "visual_label_ta": get_visual_label_ta(getattr(article, "image_visual_type", "actual")),
            "rights_status": rights_status,
            "text_only_approved": bool(article.text_only_approved),
            "synced_at": now_iso,
        }
        ds["synced_article_images"] = synced_map

        if should_clear_overrides and isinstance(ds.get("scene_image_overrides"), dict):
            overrides = dict(ds["scene_image_overrides"])
            for sc in matched_scenes:
                if sc.project_id == proj.id:
                    overrides.pop(str(sc.id), None)
            ds["scene_image_overrides"] = overrides

        has_render = bool(
            proj.output_media_id
            or proj.status == VideoProject.Status.COMPLETED
            or (isinstance(proj.ffprobe_report, dict) and proj.ffprobe_report.get("image_diagnostics"))
        )
        if image_changed and has_render:
            ds["requires_rerender"] = True
            ds["rerender_reason"] = (
                reason or f"Source image changed for '{article.title[:80]}'. Re-render required."
            )[:240]
            ds["image_changed_at"] = now_iso
            if proj.output_media_id:
                record_invalidated_media_asset(ds, proj.output_media_id)
        elif is_text_only and has_render:
            ds["requires_rerender"] = True
            ds["rerender_reason"] = (
                reason or f"Text-only coverage approved for '{article.title[:80]}'. Re-render required to remove publisher photos."
            )[:240]
            ds["image_changed_at"] = now_iso
            if proj.output_media_id:
                record_invalidated_media_asset(ds, proj.output_media_id)

        # Mirror project-level text_only_approved cleanly based on linked articles
        linked_arts = list(proj.source_articles.all())
        if linked_arts and all(bool(a.text_only_approved) for a in linked_arts):
            ds["text_only_approved"] = True
        elif not is_text_only and ds.get("text_only_approved") and len(linked_arts) <= 1:
            ds["text_only_approved"] = False
            if has_render:
                report = proj.ffprobe_report if isinstance(proj.ffprobe_report, dict) else {}
                if report.get("text_only_mode"):
                    ds["requires_rerender"] = True
                    ds["rerender_reason"] = (
                        reason or f"Text-only approval cleared for '{article.title[:80]}'. Re-render required."
                    )[:240]
                    ds["image_changed_at"] = now_iso
                    if proj.output_media_id:
                        record_invalidated_media_asset(ds, proj.output_media_id)

        proj.design_settings = ds
        proj.save(update_fields=["design_settings", "updated_at"])

    return len(projects)


def clear_video_rerender_flag(project: Any) -> None:
    """Clear requires_rerender marker after a fresh render completes."""
    ds = dict(project.design_settings) if isinstance(project.design_settings, dict) else {}
    changed = False
    for key in ("requires_rerender", "rerender_reason", "image_changed_at"):
        if key in ds:
            ds.pop(key, None)
            changed = True
    if changed:
        project.design_settings = ds
        project.save(update_fields=["design_settings", "updated_at"])
