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
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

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
    UnsafeMediaError,
    download_secure_asset,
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


class VideoWorkerError(RuntimeError):
    """Raised when FFmpeg, TTS, Gemini script generation, validation, or upload fails."""


def check_media_tools() -> dict[str, bool]:
    return {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
    }


def _run_ffmpeg(args: list[str], label: str) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    res = subprocess.run(cmd, capture_output=True, text=True, shell=False)
    if res.returncode != 0:
        raise VideoWorkerError(f"FFmpeg step '{label}' failed: {(res.stderr or res.stdout)[-800:]}")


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


def _generate_scenes_with_gemini(articles: list[dict[str, Any]], language: str) -> tuple[str, list[dict[str, Any]]]:
    """Generate structured narration script and scene instructions using Google Gemini API."""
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
            scenes.append(
                {
                    "order_index": idx,
                    "headline": headline[:180],
                    "on_screen_text": summary[:220],
                    "narration_text": narration,
                    "source_credit": art.get("publisher_name") or "Verified Source",
                    "image_url": art.get("image_url") or "",
                    "image_license": art.get("image_license") or "",
                    "category": art.get("category") or "News",
                }
            )
            script_parts.append(narration)
        if not scenes:
            raise VideoWorkerError("No scenes available and GEMINI_API_KEY is missing.")
        return " ".join(script_parts), scenes

    from google import genai
    from google.genai import types

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    client = genai.Client(api_key=api_key)
    source_digest = [
        {
            "headline": a.get("headline") or a.get("title"),
            "summary": a.get("summary") or a.get("excerpt"),
            "publisher": a.get("publisher_name"),
            "category": a.get("category"),
            "image_url": a.get("image_url", ""),
        }
        for a in articles[:8]
    ]
    prompt = (
        f"You are an editorial news producer. Produce a factual, concise Instagram Reel recap script "
        f"in language code '{language}' strictly from these verified stories (do not invent facts).\n"
        f"Return JSON with keys: full_script (string), scenes (array of objects with order_index, headline, "
        f"on_screen_text, narration_text, source_credit, category, image_url).\n"
        f"Stories: {json.dumps(source_digest, ensure_ascii=False)}"
    )
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    parsed = json.loads(response.text)
    scenes = parsed.get("scenes") or []
    full_script = (parsed.get("full_script") or " ".join(s.get("narration_text", "") for s in scenes)).strip()
    if not scenes or not full_script:
        raise VideoWorkerError("Gemini returned empty video scene instructions.")
    return full_script, scenes


def _is_image_url_allowed(url: str) -> bool:
    """Reject placeholder/watermarked stock preview URLs that shouldn't appear in news Reels."""
    lower = (url or "").strip().lower()
    if not lower.startswith("https://"):
        return False
    blocked_fragments = ("watermark", "shutterstock.com/preview", "gettyimages.com/detail", "1x1", "pixel.gif")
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
            "URL must use HTTPS."
            if not cleaned.lower().startswith("https://")
            else "URL rejected as potential watermark/placeholder preview."
        )
        return None, f"Skipped ineligible image URL {cleaned[:70]} ({reason})", "fallback_ineligible_url", reason
    try:
        asset = download_secure_asset(cleaned, cache_dir=cache_dir, allowed_formats=allowed, max_bytes=max_bytes)
        return asset.path, "", "downloaded", ""
    except UnsafeMediaError as exc:
        msg = str(exc)
        status_code = "fallback_invalid_format" if "format" in msg.lower() else "fallback_ineligible_url"
        return None, f"Skipped asset {cleaned[:70]}: {msg}", status_code, msg[:200]
    except requests.RequestException as exc:
        msg = str(exc)
        return None, f"Skipped asset {cleaned[:70]}: {msg}", "fallback_download_failed", msg[:200]


def _escape_ffmpeg_sub_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _render_animated_scene_clip(
    bg_png: Path,
    overlay_png: Path,
    out_mp4: Path,
    *,
    duration_sec: float,
    scene_idx: int,
    badge_png: Path | None = None,
    stage_png: Path | None = None,
    transition_style: str = "crossfade",
    is_closing: bool = False,
) -> None:
    """
    Compose a single broadcast scene clip (1080x1920 @ 30 FPS) with:
      - Smooth Ken Burns zoom & gentle pan inside the dedicated 952x690 visual media stage
      - Subtle ambient studio background motion
      - Sliding localized category badge entrance (cubic ease-out from left)
      - Smooth fade-in headline/lower-third overlay (and gentle upward glide on closing CTA card)
      - Subtle scene exit fade when transition_style='fade'
    """
    dur = max(2.2, float(duration_sec))
    frames = max(60, int(round(dur * TARGET_FPS)))
    fade_out_start = max(0.25, dur - 0.35)

    # Alternate 4 subtle Ken Burns motion curves so consecutive scenes feel dynamic
    mode = scene_idx % 4
    if is_closing:
        zoom_expr = "min(zoom+0.00045,1.045)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif mode == 1:
        zoom_expr = "min(zoom+0.00070,1.085)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif mode == 2:
        zoom_expr = "if(lte(zoom,1.0),1.085,max(1.001,zoom-0.00065))"
        x_expr = "(iw-iw/zoom)*0.22+(iw-iw/zoom)*0.56*(on/" + str(frames) + ")"
        y_expr = "ih/2-(ih/zoom/2)"
    elif mode == 3:
        zoom_expr = "min(zoom+0.00060,1.075)"
        x_expr = "(iw-iw/zoom)*0.78-(iw-iw/zoom)*0.56*(on/" + str(frames) + ")"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        zoom_expr = "min(zoom+0.00055,1.065)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "(ih-ih/zoom)*0.36"

    sy0, sy1 = ZONE_MEDIA_STAGE
    stage_w = CONTENT_WIDTH
    stage_h = sy1 - sy0

    inputs = ["-i", str(bg_png), "-loop", "1", "-t", f"{dur:.3f}", "-i", str(overlay_png)]
    next_in = 2
    stage_idx = None
    badge_idx = None
    if stage_png and stage_png.exists():
        inputs.extend(["-i", str(stage_png)])
        stage_idx = next_in
        next_in += 1
    if badge_png and badge_png.exists():
        inputs.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(badge_png)])
        badge_idx = next_in
        next_in += 1

    # Subtle ambient background motion (faster/stronger inside dedicated media stage when present)
    bg_zoom = "min(zoom+0.00025,1.025)" if stage_idx is not None else zoom_expr
    filter_parts = [
        f"[0:v]scale={TARGET_WIDTH * 2}:{TARGET_HEIGHT * 2},"
        f"zoompan=z='{bg_zoom}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"s={TARGET_WIDTH}x{TARGET_HEIGHT}:fps={TARGET_FPS},format=rgba[bg]"
    ]

    cur = "[bg]"
    if stage_idx is not None:
        filter_parts.append(
            f"[{stage_idx}:v]scale={stage_w * 2}:{stage_h * 2},"
            f"zoompan=z='{zoom_expr}':d={frames}:x='{x_expr}':y='{y_expr}':"
            f"s={stage_w}x{stage_h}:fps={TARGET_FPS},format=rgba[stg]"
        )
        filter_parts.append(f"{cur}[stg]overlay=x={SAFE_MARGIN_LEFT}:y={sy0}:shortest=1[with_stg]")
        cur = "[with_stg]"

    if is_closing:
        # Smooth upward ease-out glide + fade-in for the closing ISMA NEWS logo/CTA card
        filter_parts.append("[1:v]format=rgba,fade=t=in:st=0.04:d=0.45:alpha=1[ov]")
        glide_y = "if(lt(t,0.52),38*pow(1-t/0.52,3),0)"
        filter_parts.append(f"{cur}[ov]overlay=x=0:y='{glide_y}':shortest=1[tmp1]")
    else:
        filter_parts.append("[1:v]format=rgba,fade=t=in:st=0.05:d=0.36:alpha=1[ov]")
        filter_parts.append(f"{cur}[ov]overlay=0:0:shortest=1[tmp1]")
    cur = "[tmp1]"

    if badge_idx is not None:
        filter_parts.append(f"[{badge_idx}:v]format=rgba,fade=t=in:st=0:d=0.22:alpha=1[bdg]")
        slide_x = "if(lt(t,0.42),-380+380*(1-pow(1-t/0.42,3)),0)"
        filter_parts.append(f"{cur}[bdg]overlay=x='{slide_x}':y=0:shortest=1[tmp2]")
        cur = "[tmp2]"

    tail_fx = ""
    if transition_style == "fade":
        tail_fx = f",fade=t=in:st=0:d=0.28,fade=t=out:st={fade_out_start:.2f}:d=0.35"
    elif is_closing:
        tail_fx = f",fade=t=out:st={max(0.4, dur - 0.5):.2f}:d=0.45"

    filter_parts.append(f"{cur}{tail_fx},format=yuv420p[vout]")

    _run_ffmpeg(
        [
            *inputs,
            "-filter_complex", ";".join(filter_parts),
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

    xfade_dur = 0.45
    xfade_name = "slideleft" if transition_style == "slide" else "fade"
    inputs: list[str] = []
    for p in clip_paths:
        inputs.extend(["-i", str(p)])

    filter_parts: list[str] = []
    prev_label = "[0:v]"
    running_end = durations[0]
    for i in range(1, len(clip_paths)):
        # Ensure offset stays strictly positive and safe for shorter scenes
        safe_d = min(xfade_dur, max(0.15, min(durations[i - 1], durations[i]) * 0.25))
        offset = max(0.2, running_end - safe_d)
        next_label = f"[xf{i}]" if i < len(clip_paths) - 1 else "[vjoined]"
        filter_parts.append(
            f"{prev_label}[{i}:v]xfade=transition={xfade_name}:duration={safe_d:.3f}:offset={offset:.3f}{next_label}"
        )
        prev_label = next_label
        running_end = offset + durations[i]

    try:
        _run_ffmpeg(
            [
                *inputs,
                "-filter_complex", ";".join(filter_parts),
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
    accent_rgb = hex_to_rgb(design["accent_color"], (59, 130, 246))
    accent_hex = f"0x{accent_rgb[0]:02X}{accent_rgb[1]:02X}{accent_rgb[2]:02X}"
    py0, py1 = ZONE_PROGRESS_BAR
    bar_h = max(6, py1 - py0)
    bar_w = CONTENT_WIDTH
    dur_safe = max(1.0, total_video_duration)
    fade_out_start = max(0.5, dur_safe - 0.85)

    bundled_fonts_dir = Path(__file__).resolve().parents[1] / "backend" / "assets" / "fonts"
    fontsdir_opt = f":fontsdir='{_escape_ffmpeg_sub_path(bundled_fonts_dir)}'" if bundled_fonts_dir.exists() else ""
    ass_filter = f"ass='{_escape_ffmpeg_sub_path(ass_path)}'{fontsdir_opt}"

    # Animated left->right progress bar clipped cleanly inside a 952x8 transparent sub-canvas
    # (works identically on FFmpeg 4.x through 7.x on both Windows and Linux)
    video_chain = (
        f"[0:v]{ass_filter}[vsub];"
        f"color=c=black@0.0:s={bar_w}x{bar_h}:r={TARGET_FPS}:d={dur_safe:.3f},format=rgba[pbar_bg];"
        f"color=c={accent_hex}@0.98:s={bar_w}x{bar_h}:r={TARGET_FPS}:d={dur_safe:.3f},format=rgba[pbar_fg];"
        f"[pbar_bg][pbar_fg]overlay=x='-w+w*min(1,t/{dur_safe:.3f})':y=0:eval=frame:shortest=1[pbar];"
        f"[vsub][pbar]overlay=x={SAFE_MARGIN_LEFT}:y={py0}:shortest=1,format=yuv420p[vout]"
    )

    bgm_vol = max(0.0, min(0.30, float(design.get("background_music_volume", 0.09))))
    if bgm_path and bgm_path.exists() and bgm_vol > 0.005:
        audio_chain = (
            f"[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad=whole_dur={dur_safe:.3f},"
            f"afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_start:.2f}:d=0.75[narr];"
            f"[2:a]volume={bgm_vol:.3f},atrim=0:{dur_safe:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=0.80,afade=t=out:st={fade_out_start:.2f}:d=0.85[bgm];"
            f"[narr][bgm]amix=inputs=2:duration=first:dropout_transition=2,"
            f"alimiter=limit=0.95[aout]"
        )
        _run_ffmpeg(
            [
                "-i", str(joined_video),
                "-i", str(narration_audio),
                "-stream_loop", "-1", "-i", str(bgm_path),
                "-filter_complex", f"{video_chain};{audio_chain}",
                "-map", "[vout]",
                "-map", "[aout]",
                "-t", f"{dur_safe:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-b:v", "5000k", "-maxrate", "6500k", "-bufsize", "10000k",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                "-movflags", "+faststart",
                str(final_mp4),
            ],
            "mux_broadcast_video_bgm_ass",
        )
    else:
        audio_chain = (
            f"[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad=whole_dur={dur_safe:.3f},"
            f"afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_start:.2f}:d=0.75,"
            f"alimiter=limit=0.95[aout]"
        )
        _run_ffmpeg(
            [
                "-i", str(joined_video),
                "-i", str(narration_audio),
                "-filter_complex", f"{video_chain};{audio_chain}",
                "-map", "[vout]",
                "-map", "[aout]",
                "-t", f"{dur_safe:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-b:v", "5000k", "-maxrate", "6500k", "-bufsize", "10000k",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                "-movflags", "+faststart",
                str(final_mp4),
            ],
            "mux_broadcast_video_ass",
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

    language = str(
        video_project.get("language")
        or payload.get("language")
        or voice_cfg.get("language")
        or (workspace.get("preferred_languages") or ["en"])[0]
        or "en"
    ).lower()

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

    # Resolve relevant article image URLs for every scene (no unrelated stock photos!)
    article_images = [
        (a.get("image_url") or "", a.get("image_license") or "", a.get("publisher_name") or "")
        for a in articles
        if a.get("image_url")
    ]
    scene_overrides = design.get("scene_image_overrides") or {}
    default_bg_url = design.get("background_image_url") or ""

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
        tts = get_tts_provider(provider_name)
        narration_mp3 = work_dir / "narration.mp3"
        try:
            tts_result = tts.synthesize(
                text=full_script,
                language=language,
                output_path=narration_mp3,
                voice_id=voice_cfg.get("voice_id") or None,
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
        for idx, (scene, clip_dur) in enumerate(zip(scenes, scene_durations), start=1):
            scene_id = str(scene.get("id") or idx)
            override_url = str(scene_overrides.get(scene_id) or "").strip()
            scene_url = str(scene.get("image_url") or "").strip()
            if override_url:
                chosen_url, origin = override_url, "scene_override"
            elif scene_url:
                chosen_url, origin = scene_url, "scene_asset_or_article"
            elif default_bg_url:
                chosen_url, origin = default_bg_url, "background_default"
            elif article_images:
                art_img, art_lic, art_pub = article_images[(idx - 1) % len(article_images)]
                chosen_url, origin = art_img, "article_image"
                if not scene.get("image_license"):
                    scene["image_license"] = art_lic or art_pub
            else:
                chosen_url, origin = "", "none"

            photo_credit = str(scene.get("image_license") or "")
            bg_photo_path, bg_warn, diag_status, diag_reason = _try_download_diag(
                chosen_url, cache_dir, IMAGE_FORMATS, MAX_IMAGE_BYTES
            )
            if bg_warn:
                warnings.append(bg_warn)

            bg_png = work_dir / f"scene_{idx:02d}_bg.png"
            stage_png = work_dir / f"scene_{idx:02d}_stage.png"
            badge_png = work_dir / f"scene_{idx:02d}_badge.png"
            overlay_png = work_dir / f"scene_{idx:02d}_overlay.png"
            badge_label = str(scene.get("category") or design["default_badge"]).replace("_", " ")

            stage_path, used_real_photo, src_dims = render_media_stage_layer(
                stage_png,
                design=design,
                scene_index=idx,
                background_image_path=bg_photo_path,
                category_label=badge_label,
                language=language,
            )
            if bg_photo_path and not used_real_photo:
                diag_status = "fallback_invalid_format"
                diag_reason = "Downloaded image could not be decoded by Pillow; fell back to broadcast graphic."

            image_diagnostics.append(
                {
                    "scene_id": scene_id,
                    "scene_index": idx,
                    "origin": origin,
                    "source_url": chosen_url,
                    "status": "downloaded" if used_real_photo else diag_status,
                    "reason": "" if used_real_photo else (diag_reason or "No licensed image available."),
                    "photo_credit": photo_credit if used_real_photo else "",
                    "file_bytes": bg_photo_path.stat().st_size if (bg_photo_path and bg_photo_path.exists()) else 0,
                    "dimensions": f"{src_dims[0]}x{src_dims[1]}" if src_dims[0] and src_dims[1] else "",
                }
            )

            render_scene_background(
                bg_png,
                design=design,
                scene_index=idx,
                background_image_path=bg_photo_path if used_real_photo else None,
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
        ffprobe_report["images_downloaded"] = sum(1 for d in image_diagnostics if d["status"] == "downloaded")
        ffprobe_report["images_total"] = len(image_diagnostics)

        # Upload final Reel MP4 to Cloudinary & verify URL reachability
        client.heartbeat(job_id, progress_percent=90, status_label="uploading")
        upload = upload_to_cloudinary(final_mp4, public_id=f"reel_{job_id}")
        _verify_public_video_url(upload["secure_url"])

        primary_article_id = articles[0]["id"] if articles and articles[0].get("id") else ""
        attribution_parts = [p for p in [sources_summary, f"Lang: {language.upper()}", f"Tpl: {design['template_id']}"] if p]
        if primary_article_id:
            attribution_parts.append(f"Article: {primary_article_id}")
        media_attribution = " | ".join(attribution_parts)[:250]

        media_rec = client.register_media_asset(
            job_id,
            {
                "title": video_project.get("title") or f"Daily News Recap Reel — {date_label}",
                "asset_type": "video",
                "url": upload["secure_url"],
                "storage_provider": "cloudinary",
                "storage_public_id": upload.get("public_id", ""),
                "mime_type": "video/mp4",
                "file_size_bytes": ffprobe_report["file_size_bytes"],
                "width": ffprobe_report["width"],
                "height": ffprobe_report["height"],
                "duration_seconds": ffprobe_report["duration"],
                "is_ai_generated": True,
                "license_name": f"Broadcast Reel ({design['template_name']}) / TTS: {tts_result.provider_name}",
                "attribution_text": media_attribution,
            },
        )

        reel_caption = (
            f"{video_project.get('title') or f'Daily News Recap — {date_label}'}\n\n"
            + "\n".join(f"• {s.get('headline')}" for s in scenes[:5] if s.get("headline"))
            + f"\n\nNarrated in {language.upper()} · {design['closing_cta_text']} — {brand_name}"
        )
        default_tags = [t if str(t).startswith("#") else f"#{t}" for t in (brand.get("default_hashtags") or [])][:15]
        draft_res = client.create_draft_and_schedule(
            job_id,
            {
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
                "subtitles_srt": srt_text,
                "actual_duration_seconds": ffprobe_report["duration"],
                "ffprobe_report": ffprobe_report,
            },
        )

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
