"""
Premium Broadcast Vertical 9:16 (1080x1920) H.264/AAC news Reel rendering worker.
Complete pipeline:
  1. Verify FFmpeg & FFprobe availability
  2. Claim queued render_video job and fetch workspace/brand/template/design/content context
  3. Resolve 1 of 6 broadcast templates + safe-area layout & user design overrides
  4. Securely download licensed scene images, brand logo, and optional licensed BGM (SSRF-safe)
  5. Synthesize multilingual narration (EN/TA/HI) via Edge TTS / configured provider
  6. Measure real narration duration via FFprobe & generate pixel-exact ASS v4+ + SRT subtitles
  7. Render layered broadcast scenes:
       - Ken Burns zoom/pan background (real photo or branded motion backdrop)
       - Animated sliding category badge
       - Fading headline, supporting text & source attribution lower-third
       - Scene transitions (crossfade / slide / fade / cut)
       - Animated full-length progress bar
       - Branded closing CTA card ("Follow for daily news updates")
  8. Burn pixel-exact ASS subtitles using bundled Noto fonts inside lower-middle safe zone
  9. Normalize narration loudness, mix quiet licensed BGM, apply fade-in/out & limiter
 10. Validate final MP4 with FFprobe (H.264, AAC, 1080x1920, 30 FPS, duration > 0)
 11. Upload to Cloudinary, verify public URL reachability, register MediaAsset,
     create Reel draft (dry-run by default; never auto-publishes test videos).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

if __package__:
    from .renderer_utils import (
        render_closing_card_layers,
        render_media_stage_layer,
        render_scene_background,
        render_scene_badge_layer,
        render_scene_overlay_layer,
    )
    from .safe_media import (
        MAX_AUDIO_BYTES,
        MAX_IMAGE_BYTES,
        MAX_VIDEO_BYTES,
        UnsafeMediaError,
        download_secure_asset,
        fetch_og_image_candidates,
        inspect_and_normalize_image,
        is_rendered_output_url,
        render_temp_workspace,
    )
    from .tts_provider import (
        TTSProviderError,
        build_ass_subtitles,
        build_srt_subtitles,
        get_tts_provider,
    )
    from .video_templates import (
        CONTENT_WIDTH,
        SAFE_MARGIN_LEFT,
        TARGET_FPS,
        TARGET_HEIGHT,
        TARGET_WIDTH,
        ZONE_MEDIA_STAGE,
        ZONE_PROGRESS_BAR,
        hex_to_rgb,
        resolve_effective_design,
    )
    from .worker_client import WorkerClient
else:
    from renderer_utils import (
        render_closing_card_layers,
        render_media_stage_layer,
        render_scene_background,
        render_scene_badge_layer,
        render_scene_overlay_layer,
    )
    from safe_media import (
        MAX_AUDIO_BYTES,
        MAX_IMAGE_BYTES,
        MAX_VIDEO_BYTES,
        UnsafeMediaError,
        download_secure_asset,
        fetch_og_image_candidates,
        inspect_and_normalize_image,
        is_rendered_output_url,
        render_temp_workspace,
    )
    from tts_provider import (
        TTSProviderError,
        build_ass_subtitles,
        build_srt_subtitles,
        get_tts_provider,
    )
    from video_templates import (
        CONTENT_WIDTH,
        SAFE_MARGIN_LEFT,
        TARGET_FPS,
        TARGET_HEIGHT,
        TARGET_WIDTH,
        ZONE_MEDIA_STAGE,
        ZONE_PROGRESS_BAR,
        hex_to_rgb,
        resolve_effective_design,
    )
    from worker_client import WorkerClient

IMAGE_FORMATS = {"png", "jpg", "webp"}
AUDIO_FORMATS = {"mp3", "wav", "aac"}
CLOSING_CARD_SECONDS = 2.8

_URL_QUERY_RE = re.compile(r"(https?://[^\s'\"?]+)\?[^\s'\"]+")
_LEADING_LABELS_RE = re.compile(r"^(?:\[[^\[\]]+\])+")
_TRAILING_LABELS_RE = re.compile(r"(?:\[[^\[\]]+\])+$")


class VideoWorkerError(RuntimeError):
    """Raised when FFmpeg, TTS, Gemini script generation, validation, or upload fails."""


def check_media_tools() -> dict[str, bool]:
    return {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
    }


def _sanitize_debug_text(text: str, max_len: int = 1200) -> str:
    """Strip URL query strings/tokens and truncate debug logs safely."""
    cleaned = _URL_QUERY_RE.sub(r"\1?<redacted>", text or "")
    cleaned = re.sub(r"(Bearer\s+)[A-Za-z0-9._\-]+", r"\1<redacted>", cleaned, flags=re.IGNORECASE)
    if len(cleaned) > max_len:
        return cleaned[-max_len:]
    return cleaned


def _split_respecting_quotes(expr: str, sep: str) -> list[str]:
    """Split an FFmpeg filter expression on `sep` outside single-quoted segments and escapes."""
    parts: list[str] = []
    buf: list[str] = []
    in_single = False
    escaped = False
    for ch in expr:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\":
            buf.append(ch)
            escaped = True
            continue
        if ch == "'":
            in_single = not in_single
            buf.append(ch)
            continue
        if ch == sep and not in_single:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    parts.append("".join(buf))
    return parts


def _build_filter_chain(
    inputs: str | list[str],
    filters: list[str],
    outputs: str | list[str],
) -> str:
    """
    Construct a single validated FFmpeg filter chain from nonempty filter expressions.
    Prevents leading/trailing commas like `[tmp2],format=yuv420p[vout]` or `fade=...,`.
    """
    in_str = "".join(inputs) if isinstance(inputs, list) else inputs
    out_str = "".join(outputs) if isinstance(outputs, list) else outputs
    clean_filters: list[str] = []
    for raw in filters:
        item = (raw or "").strip()
        if not item:
            continue
        item = item.strip(",")
        if not item:
            continue
        clean_filters.append(item)
    if not clean_filters:
        raise VideoWorkerError(
            f"Cannot build FFmpeg filter chain with no filters (inputs={in_str!r}, outputs={out_str!r})."
        )
    return f"{in_str}{','.join(clean_filters)}{out_str}"


def _validate_filter_graph(filter_graph: str, label: str = "filter_graph") -> str:
    """
    Validate an FFmpeg `-filter_complex` string before invocation.
    Preserves quoted expressions, escaped Windows paths, and link labels while rejecting
    empty chains (`;;`), trailing/leading semicolons, or empty filters (`,`, `[lbl],fmt`).
    """
    graph = (filter_graph or "").strip()
    if not graph:
        raise VideoWorkerError(f"FFmpeg step '{label}' produced an empty filter_complex graph.")
    if graph.startswith(";") or graph.endswith(";"):
        raise VideoWorkerError(
            f"FFmpeg step '{label}' filter_complex has leading or trailing semicolon: {_sanitize_debug_text(graph, 500)}"
        )

    chains = _split_respecting_quotes(graph, ";")
    for c_idx, chain in enumerate(chains, start=1):
        c = chain.strip()
        if not c:
            raise VideoWorkerError(
                f"FFmpeg step '{label}' has empty filter chain #{c_idx}: {_sanitize_debug_text(graph, 500)}"
            )
        # Strip leading/trailing [label] pads to inspect individual filter nodes safely
        core = _LEADING_LABELS_RE.sub("", c).strip()
        core = _TRAILING_LABELS_RE.sub("", core).strip()
        if not core:
            raise VideoWorkerError(
                f"FFmpeg step '{label}' filter chain #{c_idx} contains labels without a filter: {c!r}"
            )
        if core.startswith(",") or core.endswith(","):
            raise VideoWorkerError(
                f"FFmpeg step '{label}' filter chain #{c_idx} has empty leading/trailing filter: {c!r}"
            )
        filters = _split_respecting_quotes(core, ",")
        for f_idx, flt in enumerate(filters, start=1):
            node = flt.strip()
            if not node:
                raise VideoWorkerError(
                    f"FFmpeg step '{label}' filter chain #{c_idx} node #{f_idx} is empty: {c!r}"
                )
    return graph


def _join_filter_graph(chains: list[str], label: str = "filter_graph") -> str:
    """Join nonempty filter chains with `;` and validate the resulting graph."""
    clean_chains = [c.strip() for c in chains if (c or "").strip()]
    return _validate_filter_graph(";".join(clean_chains), label=label)


def _extract_filter_graph_from_args(args: list[str]) -> str:
    for i, token in enumerate(args):
        if token == "-filter_complex" and i + 1 < len(args):
            return args[i + 1]
    return ""


def _run_ffmpeg(args: list[str], label: str) -> None:
    fg = _extract_filter_graph_from_args(args)
    if fg:
        _validate_filter_graph(fg, label=label)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    res = subprocess.run(cmd, capture_output=True, text=True, shell=False)
    if res.returncode != 0:
        err_tail = _sanitize_debug_text(res.stderr or res.stdout or "(no stderr)", max_len=900)
        fg_diag = f"\nFilter graph: {_sanitize_debug_text(fg, max_len=900)}" if fg else ""
        print(f"[FFMPEG_ERROR] stage={label} rc={res.returncode}{fg_diag}\nStderr: {err_tail}")
        raise VideoWorkerError(f"FFmpeg step '{label}' failed (rc={res.returncode}): {err_tail}{fg_diag}")


def validate_video_with_ffprobe(mp4_path: Path) -> dict[str, Any]:
    """Validate codec, dimensions, fps, pixel format, audio stream, and duration using FFprobe."""
    if not mp4_path.exists() or mp4_path.stat().st_size == 0:
        raise VideoWorkerError(f"Rendered MP4 is missing or empty: {mp4_path}")
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(mp4_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True, shell=False)
    report = json.loads(res.stdout)
    video_stream = next((s for s in report.get("streams", []) if s.get("codec_type") == "video"), {})
    audio_stream = next((s for s in report.get("streams", []) if s.get("codec_type") == "audio"), {})
    r_fps = str(video_stream.get("r_frame_rate") or "0/1")
    try:
        num, den = r_fps.split("/")
        fps_val = round(float(num) / max(1.0, float(den)), 2)
    except Exception:
        fps_val = 0.0

    info = {
        "video_codec": video_stream.get("codec_name"),
        "audio_codec": audio_stream.get("codec_name"),
        "pixel_format": video_stream.get("pix_fmt"),
        "width": int(video_stream.get("width") or 0),
        "height": int(video_stream.get("height") or 0),
        "fps": fps_val,
        "duration": round(float(report.get("format", {}).get("duration") or 0.0), 2),
        "file_size_bytes": mp4_path.stat().st_size,
    }
    if info["video_codec"] != "h264":
        raise VideoWorkerError(f"Invalid video codec '{info['video_codec']}' (expected h264).")
    if info["audio_codec"] != "aac":
        raise VideoWorkerError(f"Invalid audio codec '{info['audio_codec']}' (expected aac).")
    if info["width"] != TARGET_WIDTH or info["height"] != TARGET_HEIGHT:
        raise VideoWorkerError(
            f"Invalid dimensions {info['width']}x{info['height']} (expected {TARGET_WIDTH}x{TARGET_HEIGHT})."
        )
    if info["duration"] <= 0.5:
        raise VideoWorkerError(f"Invalid duration {info['duration']}s.")
    return info


def _require_cloudinary_config() -> dict[str, str]:
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    if not (cloud_name and api_key and api_secret):
        raise VideoWorkerError(
            "Missing Cloudinary credentials (CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET)."
        )
    return {"cloud_name": cloud_name, "api_key": api_key, "api_secret": api_secret}


def upload_to_cloudinary(mp4_path: Path, public_id: str) -> dict[str, Any]:
    import cloudinary
    import cloudinary.uploader

    cfg = _require_cloudinary_config()
    cloudinary.config(**cfg, secure=True)
    result = cloudinary.uploader.upload(
        str(mp4_path),
        resource_type="video",
        folder="newspilot_ai/reels",
        public_id=public_id,
        overwrite=True,
    )
    if not result.get("secure_url"):
        raise VideoWorkerError("Cloudinary video upload returned no secure_url.")
    return result


def _verify_public_video_url(url: str) -> None:
    resp = requests.head(url, timeout=20, allow_redirects=True)
    if resp.status_code >= 400:
        raise VideoWorkerError(f"Uploaded video URL returned HTTP {resp.status_code}: {url}")
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if ctype and not ctype.startswith("video/"):
        raise VideoWorkerError(f"Uploaded video URL has unexpected Content-Type '{ctype}'.")


_TAMIL_UNICODE_RE = re.compile(r"[\u0B80-\u0BFF]")


def _has_meaningful_tamil_script(text: str, min_chars: int = 4) -> bool:
    cleaned = str(text or "")
    tamil_count = len(_TAMIL_UNICODE_RE.findall(cleaned))
    if tamil_count < min_chars:
        return False
    latin_count = len(re.findall(r"[A-Za-z]", cleaned))
    return tamil_count >= max(min_chars, int(latin_count * 0.25))


def _generate_scenes_with_gemini(articles: list[dict[str, Any]], language: str) -> tuple[str, list[dict[str, Any]]]:
    """
    Generate structured narration script and scene instructions using Google Gemini API.
    Strictly preserves exact NewsArticle IDs, enforces Tamil Unicode script when language='ta',
    and NEVER allows Gemini to invent, generate, or select image URLs.
    """
    lang = (language or "en").strip().lower()
    article_by_id = {str(a.get("id") or ""): a for a in articles if a.get("id")}
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        scenes = []
        script_parts = []
        for idx, art in enumerate(articles[:10], start=1):
            headline = (art.get("headline") or art.get("title") or "").strip()
            summary = (art.get("summary") or art.get("excerpt") or "").strip()
            narration = f"{headline}. {summary}".strip() if summary else headline
            if not narration:
                continue
            art_to = bool(art.get("text_only_approved", False))
            scenes.append(
                {
                    "order_index": idx,
                    "source_article_id": str(art.get("id") or ""),
                    "headline": headline[:180],
                    "on_screen_text": summary[:220],
                    "narration_text": narration,
                    "source_credit": art.get("publisher_name") or "Verified Source",
                    "image_url": "" if art_to else (art.get("image_url") or ""),
                    "image_source": "text_only_graphic" if art_to else (art.get("image_source") or ""),
                    "image_source_page_url": "" if art_to else (art.get("image_source_page_url") or ""),
                    "image_credit": "" if art_to else (art.get("image_credit") or ""),
                    "image_license": "" if art_to else (art.get("image_license") or ""),
                    "image_license_type": "" if art_to else (art.get("image_license_type") or ""),
                    "image_license_url": "" if art_to else (art.get("image_license_url") or ""),
                    "image_auto_approved": False if art_to else bool(art.get("image_auto_approved", False)),
                    "image_rights_status": "text_only_approved" if art_to else (art.get("image_rights_status") or ""),
                    "text_only_approved": art_to,
                    "article_url": "" if art_to else (art.get("canonical_url") or ""),
                    "article_publisher": art.get("publisher_name") or "",
                    "category": art.get("category") or "News",
                }
            )
            script_parts.append(narration)
        if not scenes:
            raise VideoWorkerError("No scenes available and GEMINI_API_KEY is missing.")
        full_fallback = " ".join(script_parts)
        if lang == "ta" and not _has_meaningful_tamil_script(full_fallback, min_chars=12):
            raise VideoWorkerError(
                "Tamil translation failed: GEMINI_API_KEY is not configured and the source article "
                "does not have a saved Tamil summary. Refusing to silently render English narration/subtitles."
            )
        return full_fallback, scenes

    from google import genai
    from google.genai import types

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    client = genai.Client(api_key=api_key)
    source_digest = [
        {
            "article_id": str(a.get("id") or ""),
            "headline": a.get("headline") or a.get("title"),
            "summary": a.get("summary") or a.get("excerpt"),
            "publisher": a.get("publisher_name"),
            "category": a.get("category"),
        }
        for a in articles[:8]
    ]
    tamil_instruction = (
        "CRITICAL LANGUAGE REQUIREMENT: Write full_script and every scene's headline, "
        "on_screen_text, and narration_text in natural broadcast Tamil Unicode script (தமிழ்). "
        "Do NOT output English sentences (keep only unavoidable proper nouns/source credits).\n"
        if lang == "ta"
        else ""
    )
    prompt = (
        f"You are an editorial news producer. Produce a factual, concise Instagram Reel recap script "
        f"in language code '{lang}' strictly from these verified stories (do not invent facts).\n"
        f"{tamil_instruction}"
        f"CRITICAL: Associate every scene with its exact article_id from the input list. "
        f"NEVER invent, generate, or return any image URLs.\n"
        f"Return JSON with keys: full_script (string), scenes (array of objects with order_index, article_id, "
        f"headline, on_screen_text, narration_text, source_credit, category).\n"
        f"Stories: {json.dumps(source_digest, ensure_ascii=False)}"
    )

    def _call_and_parse(prompt_text: str) -> tuple[str, list[dict[str, Any]]]:
        response = client.models.generate_content(
            model=model,
            contents=prompt_text,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        parsed = json.loads(response.text)
        raw_scenes = parsed.get("scenes") or []
        built_scenes: list[dict[str, Any]] = []
        for s_idx, raw_s in enumerate(raw_scenes, start=1):
            # Ignore any image_url Gemini might emit; resolve strictly from the matched DB article record.
            raw_aid = str(raw_s.get("article_id") or "").strip()
            matched = article_by_id.get(raw_aid)
            if matched is None:
                if len(articles) == 1:
                    matched = articles[0]
                elif s_idx - 1 < len(articles):
                    matched = articles[s_idx - 1]
            matched_to = bool(matched and matched.get("text_only_approved", False))
            built_scenes.append(
                {
                    "order_index": int(raw_s.get("order_index") or s_idx),
                    "source_article_id": str(matched.get("id") or "") if matched else "",
                    "headline": str(raw_s.get("headline") or (matched.get("title") if matched else "") or "")[:180],
                    "on_screen_text": str(raw_s.get("on_screen_text") or "")[:220],
                    "narration_text": str(raw_s.get("narration_text") or ""),
                    "source_credit": str(raw_s.get("source_credit") or (matched.get("publisher_name") if matched else "") or "Verified Source"),
                    "category": str((matched.get("category") if matched else "") or raw_s.get("category") or "News"),
                    "image_url": "" if matched_to else (str(matched.get("image_url") or "") if matched else ""),
                    "image_source": "text_only_graphic" if matched_to else (str(matched.get("image_source") or "") if matched else ""),
                    "image_source_page_url": "" if matched_to else (str(matched.get("image_source_page_url") or "") if matched else ""),
                    "image_credit": "" if matched_to else (str(matched.get("image_credit") or "") if matched else ""),
                    "image_license": "" if matched_to else (str(matched.get("image_license") or "") if matched else ""),
                    "image_license_type": "" if matched_to else (str(matched.get("image_license_type") or "") if matched else ""),
                    "image_license_url": "" if matched_to else (str(matched.get("image_license_url") or "") if matched else ""),
                    "image_auto_approved": False if matched_to else bool(matched.get("image_auto_approved", False) if matched else False),
                    "image_rights_status": "text_only_approved" if matched_to else (str(matched.get("image_rights_status") or "") if matched else "missing"),
                    "text_only_approved": matched_to,
                    "article_url": "" if matched_to else (str(matched.get("canonical_url") or "") if matched else ""),
                    "article_publisher": str(matched.get("publisher_name") or "") if matched else "",
                }
            )
        built_full = (parsed.get("full_script") or " ".join(s.get("narration_text", "") for s in built_scenes)).strip()
        return built_full, built_scenes

    full_script, scenes = _call_and_parse(prompt)
    if not scenes or not full_script:
        raise VideoWorkerError("Gemini returned empty video scene instructions.")
    if lang == "ta":
        valid_ta = _has_meaningful_tamil_script(full_script, min_chars=12) and all(
            _has_meaningful_tamil_script(s.get("narration_text", ""), min_chars=6)
            and _has_meaningful_tamil_script(s.get("headline", ""), min_chars=4)
            for s in scenes
        )
        if not valid_ta:
            retry_prompt = (
                "IMPORTANT: Translate ALL headlines, on_screen_text, narration_text, and full_script "
                "into natural spoken Tamil Unicode script (தமிழ்). Do NOT leave English sentences.\n\n"
                + prompt
            )
            full_script, scenes = _call_and_parse(retry_prompt)
            valid_ta = bool(scenes and full_script) and _has_meaningful_tamil_script(full_script, min_chars=12) and all(
                _has_meaningful_tamil_script(s.get("narration_text", ""), min_chars=6)
                and _has_meaningful_tamil_script(s.get("headline", ""), min_chars=4)
                for s in scenes
            )
            if not valid_ta:
                raise VideoWorkerError(
                    "Tamil translation failed: Gemini did not return Tamil Unicode script for narration and subtitles."
                )
    return full_script, scenes


def _is_image_url_allowed(url: str) -> bool:
    """Reject placeholder/watermarked stock preview URLs that shouldn't appear in news Reels."""
    lower = (url or "").strip().lower()
    if not lower.startswith("https://"):
        return False
    blocked_fragments = (
        "watermark",
        "shutterstock.com/preview",
        "gettyimages.com/detail",
        "1x1",
        "pixel.gif",
        "doubleclick.net",
        "googlesyndication.com",
    )
    return not any(frag in lower for frag in blocked_fragments)


def _try_download(url: str, cache_dir: Path, allowed: set[str], max_bytes: int) -> tuple[Path | None, str]:
    path, warn, _status, _reason = _try_download_diag(url, cache_dir, allowed, max_bytes)
    return path, warn


def _try_download_diag(
    url: str,
    cache_dir: Path,
    allowed: set[str],
    max_bytes: int,
) -> tuple[Path | None, str, str, str]:
    """Download an asset securely and return (path, warning_msg, diag_status, diag_reason)."""
    cleaned = (url or "").strip()
    if not cleaned:
        return None, "", "fallback_no_url", "No licensed image URL configured on article or scene."
    if allowed == IMAGE_FORMATS and not _is_image_url_allowed(cleaned):
        reason = (
            "Image URL uses HTTP instead of HTTPS and was blocked for security."
            if cleaned.lower().startswith("http://")
            else ("Image URL must use HTTPS." if not cleaned.lower().startswith("https://") else "URL rejected as potential watermark/tracker/placeholder preview.")
        )
        return None, f"Skipped ineligible image URL {cleaned[:70]} ({reason})", "fallback_ineligible_url", reason
    try:
        asset = download_secure_asset(cleaned, cache_dir=cache_dir, allowed_formats=allowed, max_bytes=max_bytes)
        return asset.path, "", "downloaded", ""
    except UnsafeMediaError as exc:
        msg = str(exc)
        status_code = "fallback_invalid_format" if "format" in msg.lower() else "fallback_ineligible_url"
        return None, f"Skipped asset {cleaned[:70]}: {msg}", status_code, msg[:220]
    except requests.Timeout:
        msg = "Image download timed out before the remote server finished responding."
        return None, f"Skipped asset {cleaned[:70]}: {msg}", "fallback_timeout", msg
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else 0
        status_code = f"fallback_http_{code}" if code else "fallback_download_failed"
        msg = f"Remote server returned HTTP {code}." if code else str(exc)[:220]
        return None, f"Skipped asset {cleaned[:70]}: {msg}", status_code, msg
    except requests.RequestException as exc:
        msg = str(exc)
        return None, f"Skipped asset {cleaned[:70]}: {msg}", "fallback_download_failed", msg[:220]


def _escape_ffmpeg_sub_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _build_scene_clip_filter_graph(
    *,
    duration_sec: float,
    scene_idx: int,
    stage_idx: int | None = None,
    badge_idx: int | None = None,
    stage_is_video: bool = False,
    transition_style: str = "crossfade",
    is_closing: bool = False,
) -> tuple[str, float, int]:
    """
    Build and validate the `-filter_complex` graph for a single broadcast scene clip.
    Returns (filter_graph, clamped_duration, frame_count).
    """
    dur = max(2.2, float(duration_sec))
    frames = max(60, int(round(dur * TARGET_FPS)))
    fade_out_start = max(0.25, dur - 0.35)

    # Alternate 4 subtle Ken Burns zoom/pan/parallax motion curves for dynamic visuals
    mode = scene_idx % 4
    if is_closing:
        zoom_expr = "min(zoom+0.00045,1.045)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif mode == 1:
        # Smooth zoom-in with slight upward drift
        zoom_expr = "min(zoom+0.00072,1.09)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*(0.52-0.18*(on/{frames}))"
    elif mode == 2:
        # Smooth zoom-out with horizontal pan left->right
        zoom_expr = "if(lte(zoom,1.0),1.09,max(1.001,zoom-0.00068))"
        x_expr = f"(iw-iw/zoom)*0.20+(iw-iw/zoom)*0.60*(on/{frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif mode == 3:
        # Smooth zoom-in with horizontal pan right->left
        zoom_expr = "min(zoom+0.00062,1.08)"
        x_expr = f"(iw-iw/zoom)*0.80-(iw-iw/zoom)*0.60*(on/{frames})"
        y_expr = f"(ih-ih/zoom)*(0.38+0.14*(on/{frames}))"
    else:
        # Gentle parallax zoom-out from upper third
        zoom_expr = "if(lte(zoom,1.0),1.075,max(1.001,zoom-0.00050))"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*(0.32+0.20*(on/{frames}))"

    sy0, sy1 = ZONE_MEDIA_STAGE
    stage_w = CONTENT_WIDTH
    stage_h = sy1 - sy0

    # Subtle ambient background motion (stronger Ken Burns runs inside the 952x690 media stage)
    bg_zoom = "min(zoom+0.00025,1.025)" if stage_idx is not None else zoom_expr
    chains: list[str] = [
        _build_filter_chain(
            "[0:v]",
            [
                f"scale={TARGET_WIDTH * 2}:{TARGET_HEIGHT * 2}",
                f"zoompan=z='{bg_zoom}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"s={TARGET_WIDTH}x{TARGET_HEIGHT}:fps={TARGET_FPS}",
                "format=rgba",
            ],
            "[bg]",
        )
    ]

    cur = "[bg]"
    if stage_idx is not None:
        if stage_is_video:
            chains.append(
                _build_filter_chain(
                    f"[{stage_idx}:v]",
                    [
                        f"scale={stage_w}:{stage_h}:force_original_aspect_ratio=increase",
                        f"crop={stage_w}:{stage_h}",
                        f"fps={TARGET_FPS}",
                        "setpts=PTS-STARTPTS",
                        "format=rgba",
                    ],
                    "[stg]",
                )
            )
        else:
            chains.append(
                _build_filter_chain(
                    f"[{stage_idx}:v]",
                    [
                        f"scale={stage_w * 2}:{stage_h * 2}",
                        f"zoompan=z='{zoom_expr}':d={frames}:x='{x_expr}':y='{y_expr}':"
                        f"s={stage_w}x{stage_h}:fps={TARGET_FPS}",
                        "format=rgba",
                    ],
                    "[stg]",
                )
            )
        chains.append(
            _build_filter_chain(
                [cur, "[stg]"],
                [f"overlay=x={SAFE_MARGIN_LEFT}:y={sy0}:shortest=1"],
                "[with_stg]",
            )
        )
        cur = "[with_stg]"

    if is_closing:
        # Smooth upward ease-out glide + fade-in for the closing ISMA NEWS logo/CTA card
        chains.append(
            _build_filter_chain(
                "[1:v]",
                ["format=rgba", "fade=t=in:st=0.04:d=0.45:alpha=1"],
                "[ov]",
            )
        )
        glide_y = "if(lt(t,0.52),38*pow(1-t/0.52,3),0)"
        chains.append(
            _build_filter_chain(
                [cur, "[ov]"],
                [f"overlay=x=0:y='{glide_y}':eval=frame:shortest=1"],
                "[tmp1]",
            )
        )
    else:
        chains.append(
            _build_filter_chain(
                "[1:v]",
                ["format=rgba", "fade=t=in:st=0.05:d=0.36:alpha=1"],
                "[ov]",
            )
        )
        chains.append(
            _build_filter_chain(
                [cur, "[ov]"],
                ["overlay=0:0:shortest=1"],
                "[tmp1]",
            )
        )
    cur = "[tmp1]"

    if badge_idx is not None:
        chains.append(
            _build_filter_chain(
                f"[{badge_idx}:v]",
                ["format=rgba", "fade=t=in:st=0:d=0.22:alpha=1"],
                "[bdg]",
            )
        )
        slide_x = "if(lt(t,0.42),-380+380*(1-pow(1-t/0.42,3)),0)"
        chains.append(
            _build_filter_chain(
                [cur, "[bdg]"],
                [f"overlay=x='{slide_x}':y=0:eval=frame:shortest=1"],
                "[tmp2]",
            )
        )
        cur = "[tmp2]"

    tail_filters: list[str] = []
    if transition_style == "fade":
        tail_filters.append("fade=t=in:st=0:d=0.28")
        tail_filters.append(f"fade=t=out:st={fade_out_start:.2f}:d=0.35")
    elif is_closing:
        tail_filters.append(f"fade=t=out:st={max(0.4, dur - 0.5):.2f}:d=0.45")
    tail_filters.append("format=yuv420p")
    chains.append(_build_filter_chain(cur, tail_filters, "[vout]"))

    graph = _join_filter_graph(chains, label=f"scene_clip_{scene_idx}")
    return graph, dur, frames


def _render_animated_scene_clip(
    bg_png: Path,
    overlay_png: Path,
    out_mp4: Path,
    *,
    duration_sec: float,
    scene_idx: int,
    badge_png: Path | None = None,
    stage_png: Path | None = None,
    stage_is_video: bool = False,
    transition_style: str = "crossfade",
    is_closing: bool = False,
) -> None:
    """
    Compose a single broadcast scene clip (1080x1920 @ 30 FPS) with:
      - Smooth Ken Burns zoom/pan/parallax OR looped portrait stock footage (-an) inside 952x690 stage
      - Subtle ambient studio background motion
      - Sliding localized category badge entrance (cubic ease-out from left)
      - Smooth fade-in headline/lower-third overlay (and gentle upward glide on closing CTA card)
      - Subtle scene exit fade when transition_style='fade'
    """
    dur = max(2.2, float(duration_sec))
    inputs = ["-i", str(bg_png), "-loop", "1", "-t", f"{dur:.3f}", "-i", str(overlay_png)]
    next_in = 2
    stage_idx = None
    badge_idx = None
    if stage_png and stage_png.exists():
        if stage_is_video:
            inputs.extend(["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", str(stage_png)])
        else:
            inputs.extend(["-i", str(stage_png)])
        stage_idx = next_in
        next_in += 1
    if badge_png and badge_png.exists():
        inputs.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(badge_png)])
        badge_idx = next_in
        next_in += 1

    filter_graph, dur, _frames = _build_scene_clip_filter_graph(
        duration_sec=dur,
        scene_idx=scene_idx,
        stage_idx=stage_idx,
        badge_idx=badge_idx,
        stage_is_video=stage_is_video,
        transition_style=transition_style,
        is_closing=is_closing,
    )

    _run_ffmpeg(
        [
            *inputs,
            "-filter_complex", filter_graph,
            "-map", "[vout]",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-r", str(TARGET_FPS),
            "-an",
            str(out_mp4),
        ],
        f"scene_clip_{scene_idx}",
    )


def _build_xfade_filter_graph(durations: list[float], transition_style: str) -> tuple[str, float]:
    """Build and validate the scene-joining xfade `-filter_complex` graph."""
    xfade_dur = 0.45
    xfade_name = "slideleft" if transition_style == "slide" else "fade"
    chains: list[str] = []
    prev_label = "[0:v]"
    running_end = durations[0]
    for i in range(1, len(durations)):
        # Ensure offset stays strictly positive and safe for shorter scenes
        safe_d = min(xfade_dur, max(0.15, min(durations[i - 1], durations[i]) * 0.25))
        offset = max(0.2, running_end - safe_d)
        next_label = f"[xf{i}]" if i < len(durations) - 1 else "[vjoined]"
        chains.append(
            _build_filter_chain(
                [prev_label, f"[{i}:v]"],
                [f"xfade=transition={xfade_name}:duration={safe_d:.3f}:offset={offset:.3f}"],
                next_label,
            )
        )
        prev_label = next_label
        running_end = offset + durations[i]
    return _join_filter_graph(chains, label=f"xfade_{xfade_name}"), running_end


def _join_scene_clips(
    clip_paths: list[Path],
    durations: list[float],
    out_mp4: Path,
    transition_style: str,
) -> float:
    """
    Combine animated scene clips using smooth FFmpeg xfade transitions when supported
    (crossfade / slide), or clean concat for fade / cut. Returns final video duration.
    """
    if len(clip_paths) == 1:
        shutil.copy2(clip_paths[0], out_mp4)
        return durations[0]

    use_xfade = transition_style in ("crossfade", "slide")
    if not use_xfade:
        concat_list = out_mp4.parent / "concat.txt"
        concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in clip_paths) + "\n", encoding="utf-8")
        _run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(out_mp4)],
            "concat_scenes",
        )
        return sum(durations)

    xfade_name = "slideleft" if transition_style == "slide" else "fade"
    inputs: list[str] = []
    for p in clip_paths:
        inputs.extend(["-i", str(p)])

    filter_graph, running_end = _build_xfade_filter_graph(durations, transition_style)

    try:
        _run_ffmpeg(
            [
                *inputs,
                "-filter_complex", filter_graph,
                "-map", "[vjoined]",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "20",
                "-pix_fmt", "yuv420p",
                "-r", str(TARGET_FPS),
                "-an",
                str(out_mp4),
            ],
            f"xfade_{xfade_name}",
        )
        return running_end
    except VideoWorkerError:
        # Clean fallback if an older FFmpeg build lacks xfade support
        concat_list = out_mp4.parent / "concat.txt"
        concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in clip_paths) + "\n", encoding="utf-8")
        _run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(out_mp4)],
            "concat_scenes_fallback",
        )
        return sum(durations)


def _build_final_mux_filter_graph(
    *,
    ass_path: Path,
    total_video_duration: float,
    design: dict[str, Any],
    include_bgm: bool = False,
    fonts_dir: Path | None = None,
) -> tuple[str, float]:
    """Build and validate the final video+ASS+progress-bar+audio `-filter_complex` graph."""
    accent_rgb = hex_to_rgb(design["accent_color"], (59, 130, 246))
    accent_hex = f"0x{accent_rgb[0]:02X}{accent_rgb[1]:02X}{accent_rgb[2]:02X}"
    py0, py1 = ZONE_PROGRESS_BAR
    bar_h = max(6, py1 - py0)
    bar_w = CONTENT_WIDTH
    dur_safe = max(1.0, total_video_duration)
    fade_out_start = max(0.5, dur_safe - 0.85)

    bundled_fonts_dir = fonts_dir or (Path(__file__).resolve().parents[1] / "backend" / "assets" / "fonts")
    fontsdir_opt = f":fontsdir='{_escape_ffmpeg_sub_path(bundled_fonts_dir)}'" if bundled_fonts_dir.exists() else ""
    ass_filter = f"ass='{_escape_ffmpeg_sub_path(ass_path)}'{fontsdir_opt}"

    # Animated left->right progress bar clipped cleanly inside a 952x10 transparent sub-canvas
    # (works identically on FFmpeg 4.x through 9.1 on both Windows and Linux)
    chains: list[str] = [
        _build_filter_chain("[0:v]", [ass_filter], "[vsub]"),
        _build_filter_chain(
            "",
            [f"color=c=black@0.0:s={bar_w}x{bar_h}:r={TARGET_FPS}:d={dur_safe:.3f}", "format=rgba"],
            "[pbar_bg]",
        ),
        _build_filter_chain(
            "",
            [f"color=c={accent_hex}@0.98:s={bar_w}x{bar_h}:r={TARGET_FPS}:d={dur_safe:.3f}", "format=rgba"],
            "[pbar_fg]",
        ),
        _build_filter_chain(
            ["[pbar_bg]", "[pbar_fg]"],
            [f"overlay=x='-w+w*min(1,t/{dur_safe:.3f})':y=0:eval=frame:shortest=1"],
            "[pbar]",
        ),
        _build_filter_chain(
            ["[vsub]", "[pbar]"],
            [f"overlay=x={SAFE_MARGIN_LEFT}:y={py0}:shortest=1", "format=yuv420p"],
            "[vout]",
        ),
    ]

    bgm_vol = max(0.0, min(0.30, float(design.get("background_music_volume", 0.09))))
    if include_bgm and bgm_vol > 0.005:
        chains.append(
            _build_filter_chain(
                "[1:a]",
                [
                    "loudnorm=I=-16:TP=-1.5:LRA=11",
                    f"apad=whole_dur={dur_safe:.3f}",
                    "afade=t=in:st=0:d=0.35",
                    f"afade=t=out:st={fade_out_start:.2f}:d=0.75",
                ],
                "[narr]",
            )
        )
        chains.append(
            _build_filter_chain(
                "[2:a]",
                [
                    f"volume={bgm_vol:.3f}",
                    f"atrim=0:{dur_safe:.3f}",
                    "asetpts=PTS-STARTPTS",
                    "afade=t=in:st=0:d=0.80",
                    f"afade=t=out:st={fade_out_start:.2f}:d=0.85",
                ],
                "[bgm]",
            )
        )
        chains.append(
            _build_filter_chain(
                ["[narr]", "[bgm]"],
                ["amix=inputs=2:duration=first:dropout_transition=2", "alimiter=limit=0.95"],
                "[aout]",
            )
        )
    else:
        chains.append(
            _build_filter_chain(
                "[1:a]",
                [
                    "loudnorm=I=-16:TP=-1.5:LRA=11",
                    f"apad=whole_dur={dur_safe:.3f}",
                    "afade=t=in:st=0:d=0.35",
                    f"afade=t=out:st={fade_out_start:.2f}:d=0.75",
                    "alimiter=limit=0.95",
                ],
                "[aout]",
            )
        )

    label = "mux_broadcast_video_bgm_ass" if (include_bgm and bgm_vol > 0.005) else "mux_broadcast_video_ass"
    return _join_filter_graph(chains, label=label), dur_safe


def _mux_final_broadcast_mp4(
    *,
    joined_video: Path,
    narration_audio: Path,
    ass_path: Path,
    final_mp4: Path,
    total_video_duration: float,
    design: dict[str, Any],
    bgm_path: Path | None = None,
) -> None:
    """
    Mux joined scenes + animated progress bar + pixel-exact ASS subtitles + mastered audio:
      - Narration loudness normalized (loudnorm I=-16 LUFS, TP=-1.5 dBTP)
      - Quiet background music mixed below narration (user volume 0..0.30, default 0.09)
      - Smooth fade-in/fade-out and final peak limiter to prevent clipping
      - Video padded cleanly to hold closing card while subtitles end strictly after narration
    """
    bgm_vol = max(0.0, min(0.30, float(design.get("background_music_volume", 0.09))))
    use_bgm = bool(bgm_path and bgm_path.exists() and bgm_vol > 0.005)
    filter_graph, dur_safe = _build_final_mux_filter_graph(
        ass_path=ass_path,
        total_video_duration=total_video_duration,
        design=design,
        include_bgm=use_bgm,
    )

    inputs = ["-i", str(joined_video), "-i", str(narration_audio)]
    if use_bgm and bgm_path is not None:
        inputs.extend(["-stream_loop", "-1", "-i", str(bgm_path)])

    _run_ffmpeg(
        [
            *inputs,
            "-filter_complex", filter_graph,
            "-map", "[vout]",
            "-map", "[aout]",
            "-t", f"{dur_safe:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-b:v", "5000k", "-maxrate", "6500k", "-bufsize", "10000k",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
            "-movflags", "+faststart",
            str(final_mp4),
        ],
        "mux_broadcast_video_bgm_ass" if use_bgm else "mux_broadcast_video_ass",
    )


def _process_video_job(client: WorkerClient, job: dict[str, Any]) -> None:
    job_id = job["id"]
    payload = job.get("payload") or {}
    dry_run = bool(payload.get("dry_run", True))

    client.heartbeat(job_id, progress_percent=5, status_label="preparing_assets")
    _require_cloudinary_config()
    context = client.fetch_job_context(job_id)

    workspace = context.get("workspace") or {}
    brand = context.get("brand_kit") or {}
    voice_cfg = context.get("voice_config") or {}
    video_project = context.get("video_project") or {}
    existing_scenes = context.get("scenes") or []
    articles = context.get("articles") or []

    is_rolling_24_7 = bool(
        workspace.get("rolling_24_7")
        or (
            workspace.get("auto_24_7_enabled")
            and workspace.get("schedule_mode") != "fixed_batches"
        )
    )
    language = str(
        video_project.get("language")
        or payload.get("language")
        or voice_cfg.get("language")
        or ("ta" if is_rolling_24_7 else (workspace.get("preferred_languages") or ["en"])[0])
        or ("ta" if is_rolling_24_7 else "en")
    ).lower()
    if is_rolling_24_7:
        has_slot = bool(str(payload.get("daily_reel_slot_id") or "").strip())
        has_manual_target = bool(str(payload.get("target_draft_id") or "").strip())
        if not has_slot and not has_manual_target:
            skip_reason = "Legacy non-slot automatic video rendering is disabled for rolling 24/7 workspaces."
            client.heartbeat(job_id, progress_percent=100, status_label="skipped_rolling_legacy")
            client.complete(
                job_id,
                succeeded=True,
                result={
                    "job_type": "render_video",
                    "dry_run": dry_run,
                    "skipped": True,
                    "reason": skip_reason,
                },
            )
            return
        if has_slot and not has_manual_target and language != "ta":
            skip_reason = f"Non-Tamil automatic Reel rendering ('{language}') is disabled for rolling 24/7 workspaces."
            client.heartbeat(job_id, progress_percent=100, status_label="skipped_rolling_legacy")
            client.complete(
                job_id,
                succeeded=True,
                result={
                    "job_type": "render_video",
                    "dry_run": dry_run,
                    "skipped": True,
                    "reason": skip_reason,
                },
            )
            return

    broadcast_tpl = context.get("broadcast_template") or video_project.get("broadcast_template") or {}
    design = resolve_effective_design(
        template_id=video_project.get("template_id") or broadcast_tpl.get("id") or payload.get("template_id"),
        design_settings=video_project.get("design_settings"),
        brand_kit=brand,
        language=language,
    )
    brand_name = design["brand_name"]
    date_label = payload.get("date_label") or datetime.now(timezone.utc).strftime("%d %b %Y")
    warnings: list[str] = []

    if existing_scenes:
        scenes = existing_scenes
        full_script = (
            video_project.get("narration_script")
            or " ".join(s.get("narration_text", "") for s in scenes)
        ).strip()
    else:
        if not articles:
            raise VideoWorkerError("No approved/selected articles or scenes available for video generation.")
        client.heartbeat(job_id, progress_percent=12, status_label="preparing_assets")
        full_script, scenes = _generate_scenes_with_gemini(articles, language)

    if not full_script or not scenes:
        raise VideoWorkerError("Narration script or scenes list is empty.")

    # Index articles strictly by ID for exact per-scene lookup (never rotate unrelated photos!)
    article_by_id = {str(a.get("id") or ""): a for a in articles if a.get("id")}
    all_articles_text_only = bool(articles) and all(bool(a.get("text_only_approved", False)) for a in articles)
    project_text_only = bool(
        payload.get("text_only_approved", False)
        or video_project.get("text_only_approved", False)
        or design.get("text_only_approved", False)
        or all_articles_text_only
    )
    scene_overrides = {} if project_text_only else (design.get("scene_image_overrides") or {})
    default_bg_url = "" if project_text_only else (design.get("background_image_url") or "")

    with render_temp_workspace(prefix="newspilot_vid_") as work_dir:
        cache_dir = work_dir / "cache"
        logo_path, logo_warn = _try_download(design.get("brand_logo_url", ""), cache_dir, IMAGE_FORMATS, MAX_IMAGE_BYTES)
        if logo_warn:
            warnings.append(logo_warn)

        bgm_path = None
        bgm_url = (design.get("background_music_url") or payload.get("background_music_url") or os.getenv("LICENSED_BGM_URL", "")).strip()
        if bgm_url:
            bgm_path, bgm_warn = _try_download(bgm_url, cache_dir, AUDIO_FORMATS, MAX_AUDIO_BYTES)
            if bgm_warn:
                warnings.append(bgm_warn)

        # Synthesize required narration via configured TTS provider
        client.heartbeat(job_id, progress_percent=24, status_label="generating_voice")
        provider_name = voice_cfg.get("provider") or os.getenv("TTS_PROVIDER", "edge_tts")
        ctx_voice_id = str(voice_cfg.get("voice_id") or "").strip()
        payload_voice_id = str(payload.get("voice_id") or "").strip()
        ws_default_voice_id = str(workspace.get("default_automation_voice_id") or "").strip()
        ws_voice_for_lang = (
            ws_default_voice_id
            if ws_default_voice_id and ws_default_voice_id.lower().startswith(f"{language}-")
            else ""
        )
        effective_voice_id = ctx_voice_id or payload_voice_id or ws_voice_for_lang or None
        tts = get_tts_provider(provider_name)
        narration_mp3 = work_dir / "narration.mp3"
        try:
            tts_result = tts.synthesize(
                text=full_script,
                language=language,
                output_path=narration_mp3,
                voice_id=effective_voice_id,
                speed=float(design.get("narration_speed") or voice_cfg.get("speed") or 1.0),
                pitch=str(voice_cfg.get("pitch") or "+0Hz"),
            )
        except TTSProviderError as exc:
            raise VideoWorkerError(f"Required narration synthesis failed ({provider_name}): {exc}") from exc

        narration_duration = tts_result.duration_seconds
        include_closing = bool(design.get("include_closing_card", True))
        closing_duration = CLOSING_CARD_SECONDS if include_closing else 0.0

        # Build both SRT (for download/storage) and pixel-exact ASS (for burned-in rendering)
        client.heartbeat(job_id, progress_percent=38, status_label="generating_subtitles")
        srt_text, srt_method = build_srt_subtitles(
            full_script,
            narration_duration,
            word_timings=tts_result.word_timings,
        )
        # Convert Pillow background alpha (0..255 opaque) -> ASS transparency (0x00 opaque..0xFF transparent)
        ass_alpha = max(35, min(145, 255 - int(design.get("subtitle_bg_alpha", 200))))
        ass_text, ass_method = build_ass_subtitles(
            full_script,
            narration_duration,
            language=language,
            word_timings=tts_result.word_timings,
            font_size=int(design.get("subtitle_font_size", 46)),
            margin_v=int(design.get("subtitle_margin_v", 430)),
            accent_color=design["accent_color"],
            bg_color=design["subtitle_bg_color"],
            bg_alpha_byte=ass_alpha,
            highlight_active_word=bool(design.get("subtitle_highlight_enabled", True)),
            max_end_seconds=narration_duration,
        )
        ass_path = work_dir / "subtitles.ass"
        ass_path.write_text(ass_text, encoding="utf-8")

        # Distribute real narration duration across story scenes by text weight
        # respecting user-configured relative scene durations when provided
        weights = []
        for s in scenes:
            user_dur = float(s.get("duration_seconds") or 0.0)
            text_w = max(12, len((s.get("narration_text") or s.get("headline") or "").strip()))
            weights.append(user_dur * 18.0 if user_dur >= 2.0 else float(text_w))
        weight_sum = max(1.0, sum(weights))
        scene_durations = [max(2.4, (w / weight_sum) * narration_duration) for w in weights]
        scale_factor = narration_duration / sum(scene_durations)
        scene_durations = [d * scale_factor for d in scene_durations]

        # Compensate for xfade overlap so audio and visual timeline match closely
        transition_style = design.get("transition_style", "crossfade")
        xfade_overlap = 0.45 if transition_style in ("crossfade", "slide") else 0.0
        total_visual_scenes = len(scenes) + (1 if include_closing else 0)
        if xfade_overlap > 0 and total_visual_scenes > 1:
            scene_durations = [d + xfade_overlap * 0.65 for d in scene_durations]

        # Render layered broadcast clips
        client.heartbeat(job_id, progress_percent=48, status_label="rendering")
        clip_paths: list[Path] = []
        final_durations: list[float] = []
        all_sources = sorted({str(s.get("source_credit") or "").strip() for s in scenes if s.get("source_credit")})
        sources_summary = ", ".join(all_sources[:4]) or "Verified Source"

        image_diagnostics: list[dict[str, Any]] = []
        og_cache: dict[str, tuple[list[tuple[int, str, str]], str]] = {}
        for idx, (scene, clip_dur) in enumerate(zip(scenes, scene_durations), start=1):
            scene_id = str(scene.get("id") or idx)
            sc_article_id = str(scene.get("source_article_id") or "").strip()
            linked_art = article_by_id.get(sc_article_id) if sc_article_id else (articles[0] if len(articles) == 1 else {})
            if linked_art and not sc_article_id:
                sc_article_id = str(linked_art.get("id") or "")
            article_page_url = str(scene.get("article_url") or (linked_art.get("canonical_url") if linked_art else "") or "").strip()
            article_pub = str(scene.get("article_publisher") or (linked_art.get("publisher_name") if linked_art else "") or "").strip()

            scene_text_only = bool(
                project_text_only
                or scene.get("text_only_approved", False)
                or (linked_art and linked_art.get("text_only_approved", False))
            )

            chosen_url = ""
            origin = "text_only_graphic" if scene_text_only else "none"
            photo_credit = ""
            bg_photo_path = None
            render_photo_path = None
            downloaded_ok = False
            diag_status = "text_only_approved" if scene_text_only else "fallback_no_url"
            diag_reason = (
                "Text-only coverage approved; original category graphic rendered without external photos."
                if scene_text_only
                else ""
            )
            norm_dims = (0, 0)
            norm_dir = cache_dir / "norm"

            if not scene_text_only:
                override_url = str(scene_overrides.get(scene_id) or "").strip()
                exact_art_url = str((linked_art.get("image_url") if linked_art else "") or scene.get("article_image_url") or "").strip()
                scene_url = str(scene.get("image_url") or "").strip()

                # Strict exact-article priority:
                # 1) Explicit manual upload/override for THIS scene
                # 2) Exact linked NewsArticle image (from DB or scene payload tied to that article)
                # 3) Explicit default background ONLY when no NewsArticle is attached to this scene
                if override_url:
                    chosen_url, origin = override_url, "scene_override"
                elif scene_url and scene.get("image_origin") in ("media_asset", "scene_override"):
                    chosen_url, origin = scene_url, str(scene.get("image_origin"))
                elif exact_art_url:
                    chosen_url, origin = exact_art_url, "article_image"
                    if not scene.get("image_license") and linked_art:
                        scene["image_license"] = linked_art.get("image_license") or ""
                elif scene_url and sc_article_id:
                    chosen_url, origin = scene_url, str(scene.get("image_origin") or "article_image")
                elif not linked_art and default_bg_url:
                    chosen_url, origin = default_bg_url, "background_default"
                else:
                    chosen_url, origin = "", "unmapped_scene" if not linked_art else "none"

                verified_credit = str(
                    scene.get("image_credit")
                    or (linked_art.get("image_credit") if linked_art else "")
                    or ""
                ).strip()
                raw_lic = str(scene.get("image_license") or (linked_art.get("image_license") if linked_art else "") or "").strip()
                photo_credit = verified_credit or raw_lic
                is_stock_video_scene = (
                    str(scene.get("image_media_type") or (linked_art.get("image_media_type") if linked_art else "") or "image").lower() == "video"
                    and chosen_url.startswith("https://")
                    and str(scene.get("image_rights_status") or "").lower() == "authorized"
                )
                if chosen_url and is_rendered_output_url(chosen_url):
                    warnings.append(f"Blocked rendered graphic URL for scene {idx}: {chosen_url[:80]}")
                    chosen_url = ""
                    photo_credit = ""
                    bg_photo_path, bg_warn, diag_status, diag_reason = (
                        None,
                        "",
                        "rendered_output_blocked",
                        "Previously rendered news graphic URL cannot be reused as raw scene media.",
                    )
                elif is_stock_video_scene:
                    bg_photo_path, bg_warn, diag_status, diag_reason = None, "", "video_pending", ""
                else:
                    bg_photo_path, bg_warn, diag_status, diag_reason = _try_download_diag(
                        chosen_url, cache_dir, IMAGE_FORMATS, MAX_IMAGE_BYTES
                    )
                if bg_warn:
                    warnings.append(bg_warn)

                downloaded_ok = bool(bg_photo_path and bg_photo_path.exists())
                if downloaded_ok and bg_photo_path is not None:
                    norm_path, norm_dims, norm_err = inspect_and_normalize_image(bg_photo_path, norm_dir)
                    if norm_path:
                        render_photo_path = norm_path
                    else:
                        downloaded_ok = False
                        diag_status = "download_failed"
                        diag_reason = norm_err or "Downloaded image failed dimension or decode validation."
                        warnings.append(f"Rejected scene {idx} photo: {diag_reason}")

                # Same-article fallback: fetch Open Graph / Twitter / Schema.org candidates ONLY from THIS scene's article URL
                if not render_photo_path and article_page_url and origin != "scene_override":
                    if article_page_url in og_cache:
                        og_candidates, og_err = og_cache[article_page_url]
                    else:
                        og_candidates, og_err = fetch_og_image_candidates(article_page_url, timeout=10)
                        og_cache[article_page_url] = (og_candidates, og_err)

                    best_og: tuple[int, Path, Path, tuple[int, int], str, str] | None = None
                    last_og_err = og_err
                    for _w_hint, og_url, og_origin in og_candidates[:5]:
                        if not og_url or og_url == chosen_url:
                            continue
                        og_path, og_warn, _og_status, og_dl_reason = _try_download_diag(
                            og_url, cache_dir, IMAGE_FORMATS, MAX_IMAGE_BYTES
                        )
                        if not og_path:
                            if og_warn:
                                warnings.append(og_warn)
                            last_og_err = og_dl_reason
                            continue
                        norm_path, o_dims, o_err = inspect_and_normalize_image(og_path, norm_dir)
                        if not norm_path:
                            last_og_err = o_err
                            continue
                        area = o_dims[0] * o_dims[1]
                        if best_og is None or area > best_og[0]:
                            best_og = (area, og_path, norm_path, o_dims, og_url, og_origin)
                        if o_dims[0] >= 1000 and o_dims[1] >= 560:
                            break

                    if best_og is not None:
                        _area, bg_photo_path, render_photo_path, norm_dims, chosen_url, og_origin = best_og
                        downloaded_ok = True
                        origin = f"article_{og_origin}"
                        diag_status = "downloaded"
                        diag_reason = ""
                        if not photo_credit:
                            label_map = {
                                "og_image": "Open Graph",
                                "twitter_image": "Twitter Card",
                                "schema_news_article": "Schema.org",
                                "link_image_src": "Publisher meta",
                            }
                            src_tag = label_map.get(og_origin, "Publisher")
                            photo_credit = f"{src_tag} ({article_pub}) — verify editorial rights" if article_pub else f"{src_tag} — verify editorial rights"
                    elif last_og_err:
                        diag_reason = f"{diag_reason} Same-article metadata lookup: {last_og_err}".strip()
                        if diag_status == "fallback_no_url":
                            diag_status = "fallback_og_failed"

            bg_png = work_dir / f"scene_{idx:02d}_bg.png"
            stage_png = work_dir / f"scene_{idx:02d}_stage.png"
            badge_png = work_dir / f"scene_{idx:02d}_badge.png"
            overlay_png = work_dir / f"scene_{idx:02d}_overlay.png"
            raw_badge_cat = str(scene.get("category") or "").strip().lower()
            if raw_badge_cat in {"", "news", "general", "world", "india", "daily_recap"}:
                scene_title_blob = f"{scene.get('headline') or ''} {linked_art.get('title') if linked_art else ''}".lower()
                if re.search(r"\b(cricket|odi|odis|t20|t20i|ipl|bcci|icc|selectors?|opener|innings|wicket|wickets|jaiswal|srikkanth|football|tennis)\b", scene_title_blob):
                    raw_badge_cat = "sports"
            badge_label = str(raw_badge_cat or design["default_badge"]).replace("_", " ")

            sc_media_type = str(scene.get("image_media_type") or (linked_art.get("image_media_type") if linked_art else "") or "image").lower()
            sc_visual_label_ta = "" if scene_text_only else str(scene.get("visual_label_ta") or (linked_art.get("visual_label_ta") if linked_art else "") or "").strip()
            stage_is_video = False
            stock_video_path: Path | None = None
            if (
                not scene_text_only
                and sc_media_type == "video"
                and chosen_url.startswith("https://")
                and str(scene.get("image_rights_status") or "").lower() == "authorized"
            ):
                stock_vid, sv_warn, _sv_status, sv_reason = _try_download_diag(
                    chosen_url, cache_dir, {"mp4"}, MAX_VIDEO_BYTES
                )
                if stock_vid and stock_vid.exists():
                    stock_video_path = stock_vid
                    stage_path = stock_vid
                    stage_is_video = True
                    used_real_photo = True
                    downloaded_ok = True
                    diag_status = "rendered"
                    diag_reason = ""
                elif sv_warn:
                    warnings.append(sv_warn)
                    diag_reason = sv_reason

            if not stage_is_video:
                stage_path, used_real_photo, src_dims = render_media_stage_layer(
                    stage_png,
                    design=design,
                    scene_index=idx,
                    background_image_path=None if scene_text_only else render_photo_path,
                    category_label=badge_label,
                    language=language,
                )
            else:
                src_dims = (1080, 1920)
            if not scene_text_only and not stage_is_video and render_photo_path and not used_real_photo:
                diag_status = "download_failed"
                diag_reason = "Downloaded image could not be rendered onto the media stage; fell back to broadcast graphic."

            final_dims = norm_dims if (norm_dims[0] and norm_dims[1]) else src_dims
            # Normalize status cleanly while keeping reason clear for Video Studio & auto-publish checks
            if scene_text_only:
                used_real_photo = False
                final_diag_status = "text_only_approved"
                eff_rights = "text_only_approved"
            elif used_real_photo:
                final_diag_status = "rendered"
                raw_rights = str(scene.get("image_rights_status") or "").strip().lower()
                if raw_rights in ("authorized", "rights_pending", "rejected"):
                    eff_rights = raw_rights
                else:
                    # Never auto-authorize unverified photos inside the worker from free-text labels.
                    eff_rights = "rights_pending"
            elif diag_status == "fallback_no_url":
                final_diag_status = "restricted" if ("aggregator" in diag_reason.lower() or "restricted" in diag_reason.lower()) else "missing"
                eff_rights = "missing"
            elif diag_status in ("fallback_ineligible_url",) and ("aggregator" in diag_reason.lower() or "http instead of https" in diag_reason.lower()):
                final_diag_status = "restricted"
                eff_rights = "missing"
            elif diag_status in ("fallback_og_failed",):
                final_diag_status = "restricted" if "aggregator" in diag_reason.lower() else "missing"
                eff_rights = "missing"
            else:
                final_diag_status = "download_failed"
                eff_rights = "missing"

            sc_source_page = "" if scene_text_only else str(scene.get("image_source_page_url") or (linked_art.get("image_source_page_url") if linked_art else "") or "")
            sc_license_url = "" if scene_text_only else str(scene.get("image_license_url") or (linked_art.get("image_license_url") if linked_art else "") or "")
            sc_auto_approved = False if scene_text_only else bool(scene.get("image_auto_approved") or (linked_art.get("image_auto_approved") if linked_art else False))
            sc_image_source = "text_only_graphic" if scene_text_only else str(scene.get("image_source") or (linked_art.get("image_source") if linked_art else "") or "")

            image_diagnostics.append(
                {
                    "scene_id": scene_id,
                    "scene_index": idx,
                    "source_article_id": sc_article_id,
                    "origin": origin,
                    "image_source": sc_image_source,
                    "media_type": "video" if stage_is_video else "image",
                    "visual_label_ta": sc_visual_label_ta if used_real_photo else "",
                    "source_url": "" if scene_text_only else chosen_url,
                    "source_page_url": sc_source_page if used_real_photo else "",
                    "license_url": sc_license_url if used_real_photo else "",
                    "auto_approved": sc_auto_approved if used_real_photo else False,
                    "status": final_diag_status,
                    "downloaded": False if scene_text_only else downloaded_ok,
                    "rendered": False if scene_text_only else used_real_photo,
                    "text_only_approved": scene_text_only,
                    "rights_status": eff_rights,
                    "reason": (
                        diag_reason
                        if scene_text_only
                        else ("" if used_real_photo else (diag_reason or "No licensed image available."))
                    ),
                    "photo_credit": "" if scene_text_only else (photo_credit if used_real_photo else ""),
                    "file_bytes": 0 if scene_text_only else (
                        stock_video_path.stat().st_size
                        if (stage_is_video and stock_video_path and stock_video_path.exists())
                        else (bg_photo_path.stat().st_size if (bg_photo_path and bg_photo_path.exists()) else 0)
                    ),
                    "dimensions": "" if scene_text_only else (f"{final_dims[0]}x{final_dims[1]}" if final_dims[0] and final_dims[1] else ""),
                }
            )

            render_scene_background(
                bg_png,
                design=design,
                scene_index=idx,
                background_image_path=(render_photo_path if (used_real_photo and not stage_is_video) else None),
            )
            render_scene_badge_layer(
                badge_png,
                badge_text=badge_label,
                date_label=date_label,
                language=language,
                design=design,
            )
            supporting = str(scene.get("on_screen_text") or "").strip()
            headline = str(scene.get("headline") or video_project.get("title") or "Verified News Update").strip()
            if supporting == headline:
                supporting = ""
            render_scene_overlay_layer(
                overlay_png,
                headline=headline,
                supporting_text=supporting,
                source_label=str(scene.get("source_credit") or sources_summary),
                language=language,
                design=design,
                scene_index=idx,
                total_scenes=len(scenes),
                is_hook=(idx == 1),
                logo_path=logo_path,
                photo_credit=photo_credit if used_real_photo else "",
                visual_label_ta=sc_visual_label_ta if used_real_photo else "",
                has_media_stage_cutout=True,
            )

            clip_mp4 = work_dir / f"clip_{idx:02d}.mp4"
            _render_animated_scene_clip(
                bg_png,
                overlay_png,
                clip_mp4,
                duration_sec=clip_dur,
                scene_idx=idx,
                badge_png=badge_png,
                stage_png=stage_path,
                stage_is_video=stage_is_video,
                transition_style=transition_style,
                is_closing=False,
            )
            clip_paths.append(clip_mp4)
            final_durations.append(clip_dur)
            pct = 48 + int((idx / max(1, total_visual_scenes)) * 28)
            client.heartbeat(job_id, progress_percent=pct, status_label="rendering")

        if include_closing:
            c_bg = work_dir / "closing_bg.png"
            c_ov = work_dir / "closing_overlay.png"
            render_closing_card_layers(
                c_bg,
                c_ov,
                language=language,
                design=design,
                sources_text=sources_summary,
                logo_path=logo_path,
            )
            c_mp4 = work_dir / "clip_closing.mp4"
            _render_animated_scene_clip(
                c_bg,
                c_ov,
                c_mp4,
                duration_sec=closing_duration,
                scene_idx=total_visual_scenes,
                badge_png=None,
                transition_style=transition_style,
                is_closing=True,
            )
            clip_paths.append(c_mp4)
            final_durations.append(closing_duration)

        joined_video = work_dir / "joined_video.mp4"
        total_video_duration = _join_scene_clips(clip_paths, final_durations, joined_video, transition_style)

        final_mp4 = work_dir / f"newspilot_reel_{job_id}.mp4"
        _mux_final_broadcast_mp4(
            joined_video=joined_video,
            narration_audio=narration_mp3,
            ass_path=ass_path,
            final_mp4=final_mp4,
            total_video_duration=total_video_duration,
            design=design,
            bgm_path=bgm_path,
        )

        # Validate final MP4 strictly with FFprobe before upload
        client.heartbeat(job_id, progress_percent=84, status_label="validating")
        ffprobe_report = validate_video_with_ffprobe(final_mp4)
        ffprobe_report["template_id"] = design["template_id"]
        ffprobe_report["brand_name"] = brand_name
        ffprobe_report["subtitle_format"] = "ass_v4plus"
        ffprobe_report["subtitle_alignment"] = ass_method
        ffprobe_report["image_diagnostics"] = image_diagnostics
        text_only_scenes_count = sum(1 for d in image_diagnostics if d.get("text_only_approved"))
        pure_text_only_render = bool(
            (image_diagnostics and text_only_scenes_count == len(image_diagnostics))
            or (not image_diagnostics and project_text_only)
        )
        ffprobe_report["text_only_mode"] = pure_text_only_render
        ffprobe_report["text_only_scenes"] = text_only_scenes_count
        ffprobe_report["images_downloaded"] = sum(
            1 for d in image_diagnostics if d.get("downloaded") or d["status"] in ("downloaded", "rendered")
        )
        ffprobe_report["images_rendered"] = sum(
            1 for d in image_diagnostics if d.get("rendered") or d["status"] == "rendered"
        )
        ffprobe_report["rights_pending_count"] = sum(
            1 for d in image_diagnostics if d.get("rights_status") == "rights_pending"
        )
        ffprobe_report["images_total"] = len(image_diagnostics)

        # Upload final Reel MP4 to Cloudinary & verify URL reachability
        client.heartbeat(job_id, progress_percent=90, status_label="uploading")
        upload = upload_to_cloudinary(final_mp4, public_id=f"reel_{job_id}")
        _verify_public_video_url(upload["secure_url"])

        primary_article_id = articles[0]["id"] if articles and articles[0].get("id") else ""
        attribution_parts = [p for p in [sources_summary, f"Lang: {language.upper()}", f"Tpl: {design['template_id']}"] if p]
        if pure_text_only_render:
            attribution_parts.append("Mode: text_only_graphic")
        if primary_article_id:
            attribution_parts.append(f"Article: {primary_article_id}")
        media_attribution = " | ".join(attribution_parts)[:250]
        media_license = (
            f"Text-Only Graphic Reel ({design['template_name']}) / TTS: {tts_result.provider_name}"
            if pure_text_only_render
            else f"Broadcast Reel ({design['template_name']}) / TTS: {tts_result.provider_name}"
        )

        media_rec = client.register_media_asset(
            job_id,
            {
                "title": video_project.get("title") or f"Daily News Recap Reel — {date_label}",
                "asset_type": "video",
                "asset_role": "rendered_video",
                "is_generated_output": True,
                "is_rights_verified": False,
                "source_provider": "video_worker",
                "url": upload["secure_url"],
                "storage_provider": "cloudinary",
                "storage_public_id": upload.get("public_id", ""),
                "mime_type": "video/mp4",
                "file_size_bytes": ffprobe_report["file_size_bytes"],
                "width": ffprobe_report["width"],
                "height": ffprobe_report["height"],
                "duration_seconds": ffprobe_report["duration"],
                "is_ai_generated": True,
                "license_name": media_license[:120],
                "attribution_text": media_attribution,
            },
        )

        reel_caption = (
            f"{video_project.get('title') or f'Daily News Recap — {date_label}'}\n\n"
            + "\n".join(f"• {s.get('headline')}" for s in scenes[:5] if s.get("headline"))
            + f"\n\nNarrated in {language.upper()} · {design['closing_cta_text']} — {brand_name}"
        )
        default_tags = [t if str(t).startswith("#") else f"#{t}" for t in (brand.get("default_hashtags") or [])][:15]
        draft_payload: dict[str, Any] = {
            "title": video_project.get("title") or f"Daily News Recap Reel — {date_label}",
            "post_type": "reel",
            "language": language,
            "caption": reel_caption,
            "hashtags": default_tags,
            "source_attribution": sources_summary[:250],
            "article_ids": [a["id"] for a in articles if a.get("id")],
            "media_asset_ids": [media_rec["id"]],
            "dry_run": dry_run,
            "schedule": bool(payload.get("schedule", False)) and not dry_run,
            "target_draft_id": str(payload.get("target_draft_id") or "") or None,
            "subtitles_srt": srt_text,
            "actual_duration_seconds": ffprobe_report["duration"],
            "ffprobe_report": ffprobe_report,
        }
        slot_id_val = str(payload.get("daily_reel_slot_id") or "").strip()
        if slot_id_val:
            draft_payload["daily_reel_slot_id"] = slot_id_val
        draft_res = client.create_draft_and_schedule(job_id, draft_payload)

    client.heartbeat(job_id, progress_percent=100, status_label="completed")
    client.complete(
        job_id,
        succeeded=True,
        result={
            "dry_run": dry_run,
            "template_id": design["template_id"],
            "media_asset_id": media_rec["id"],
            "video_url": upload["secure_url"],
            "duration_seconds": ffprobe_report["duration"],
            "ffprobe_report": ffprobe_report,
            "tts_provider": tts_result.provider_name,
            "voice_id": tts_result.voice_id,
            "subtitle_alignment": ass_method,
            "srt_alignment": srt_method,
            "scene_count": len(scenes),
            "closing_card": include_closing,
            "image_diagnostics": image_diagnostics,
            "draft": draft_res,
            "warnings": warnings,
        },
    )


def main() -> None:
    tools = check_media_tools()
    if not tools["ffmpeg"] or not tools["ffprobe"]:
        raise RuntimeError(f"FFmpeg/FFprobe missing on worker runner: {tools}")

    client = WorkerClient()
    client.wake_backend()
    while True:
        job = client.claim_job(["render_video"])
        if not job:
            print("No pending video rendering jobs.")
            break
        job_id = job["id"]
        try:
            _process_video_job(client, job)
            print(f"Completed video job {job_id}.")
        except Exception as exc:
            print(f"Video job {job_id} failed: {exc}")
            client.complete(job_id, succeeded=False, error=str(exc)[:1000])


if __name__ == "__main__":
    main()
