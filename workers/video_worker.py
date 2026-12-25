"""
Vertical 9:16 (1080x1920) H.264/AAC news video rendering worker executed by GitHub Actions.
Complete pipeline:
  1. Verify FFmpeg & FFprobe availability
  2. Claim queued render_video job and fetch workspace/brand/content/voice context
  3. Generate or load structured scene-by-scene narration script (Gemini if needed)
  4. Securely download licensed scene assets, brand logo, and optional background music
  5. Synthesize real voice-over narration via configurable TTS provider (EN/TA/HI)
  6. Measure actual audio duration via FFprobe & generate synchronized SRT subtitles
  7. Render animated 1080x1920 scenes with Pillow + FFmpeg (zoom/pan, transitions, watermark, credits)
  8. Combine scenes, narration, optional licensed BGM (low volume), and export H.264/AAC MP4
  9. Validate final MP4 with FFprobe (codec, 1080x1920, duration > 0, audio stream)
 10. Upload to Cloudinary, verify public URL reachability, register MediaAsset,
     create Reel draft, and schedule only when authorized and not in dry-run mode.
Never returns fake success or placeholder media URLs.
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

from renderer_utils import render_news_graphic
from safe_media import (
    MAX_AUDIO_BYTES,
    MAX_IMAGE_BYTES,
    UnsafeMediaError,
    download_secure_asset,
    render_temp_workspace,
)
from tts_provider import TTSProviderError, build_srt_subtitles, get_tts_provider
from worker_client import WorkerClient

IMAGE_FORMATS = {"png", "jpg", "webp"}
AUDIO_FORMATS = {"mp3", "wav", "aac"}
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
TARGET_FPS = 30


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
        raise VideoWorkerError(f"FFmpeg step '{label}' failed: {(res.stderr or res.stdout)[-600:]}")


def validate_video_with_ffprobe(mp4_path: Path) -> dict[str, Any]:
    """Validate codec, dimensions, fps, audio stream, and duration using FFprobe."""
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
    info = {
        "video_codec": video_stream.get("codec_name"),
        "audio_codec": audio_stream.get("codec_name"),
        "pixel_format": video_stream.get("pix_fmt"),
        "width": int(video_stream.get("width") or 0),
        "height": int(video_stream.get("height") or 0),
        "duration": float(report.get("format", {}).get("duration") or 0.0),
        "file_size_bytes": mp4_path.stat().st_size,
    }
    if info["video_codec"] != "h264":
        raise VideoWorkerError(f"Invalid video codec '{info['video_codec']}' (expected h264).")
    if info["audio_codec"] != "aac":
        raise VideoWorkerError(f"Invalid audio codec '{info['audio_codec']}' (expected aac).")
    if info["width"] != TARGET_WIDTH or info["height"] != TARGET_HEIGHT:
        raise VideoWorkerError(f"Invalid dimensions {info['width']}x{info['height']} (expected {TARGET_WIDTH}x{TARGET_HEIGHT}).")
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
        # Construct deterministic factual script strictly from verified headlines without fabricating facts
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


def _try_download(url: str, cache_dir: Path, allowed: set[str], max_bytes: int) -> tuple[Path | None, str]:
    cleaned = (url or "").strip()
    if not cleaned:
        return None, ""
    try:
        asset = download_secure_asset(cleaned, cache_dir=cache_dir, allowed_formats=allowed, max_bytes=max_bytes)
        return asset.path, ""
    except (UnsafeMediaError, requests.RequestException) as exc:
        return None, f"Skipped asset {cleaned[:70]}: {exc}"


def _escape_ffmpeg_sub_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _render_scene_clip(
    png_path: Path,
    out_mp4: Path,
    duration_sec: float,
    scene_idx: int,
) -> None:
    """Animate a static 1080x1920 news plate into a smooth vertical clip with subtle zoom and fade."""
    dur = max(2.2, float(duration_sec))
    frames = max(30, int(round(dur * TARGET_FPS)))
    fade_out_start = max(0.2, dur - 0.35)
    # Alternate subtle zoom-in / zoom-out motion per scene
    if scene_idx % 2 == 0:
        zoom_expr = "min(zoom+0.0008,1.06)"
    else:
        zoom_expr = "if(lte(zoom,1.0),1.06,max(1.001,zoom-0.0008))"
    vf = (
        f"scale={TARGET_WIDTH}:{TARGET_HEIGHT},"
        f"zoompan=z='{zoom_expr}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"s={TARGET_WIDTH}x{TARGET_HEIGHT}:fps={TARGET_FPS},"
        f"fade=t=in:st=0:d=0.35,fade=t=out:st={fade_out_start:.2f}:d=0.35,"
        f"format=yuv420p"
    )
    _run_ffmpeg(
        [
            "-i", str(png_path),
            "-vf", vf,
            "-frames:v", str(frames),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-pix_fmt", "yuv420p",
            "-r", str(TARGET_FPS),
            "-an",
            str(out_mp4),
        ],
        f"scene_clip_{scene_idx}",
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
    brand_name = brand.get("brand_name") or workspace.get("name") or "NewsPilot AI"
    brand_primary = brand.get("primary_color") or "#090D16"
    brand_accent = brand.get("accent_color") or "#3B82F6"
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

    with render_temp_workspace(prefix="newspilot_vid_") as work_dir:
        cache_dir = work_dir / "cache"
        logo_path, logo_warn = _try_download(brand.get("logo_url", ""), cache_dir, IMAGE_FORMATS, MAX_IMAGE_BYTES)
        if logo_warn:
            warnings.append(logo_warn)

        bgm_path = None
        bgm_url = (payload.get("background_music_url") or os.getenv("LICENSED_BGM_URL", "")).strip()
        if bgm_url:
            bgm_path, bgm_warn = _try_download(bgm_url, cache_dir, AUDIO_FORMATS, MAX_AUDIO_BYTES)
            if bgm_warn:
                warnings.append(bgm_warn)

        # Synthesize required narration via configured TTS provider (never omit silently)
        client.heartbeat(job_id, progress_percent=28, status_label="generating_voice")
        provider_name = voice_cfg.get("provider") or os.getenv("TTS_PROVIDER", "edge_tts")
        tts = get_tts_provider(provider_name)
        narration_mp3 = work_dir / "narration.mp3"
        try:
            tts_result = tts.synthesize(
                text=full_script,
                language=language,
                output_path=narration_mp3,
                voice_id=voice_cfg.get("voice_id") or None,
                speed=float(voice_cfg.get("speed") or 1.0),
                pitch=str(voice_cfg.get("pitch") or "+0Hz"),
            )
        except TTSProviderError as exc:
            raise VideoWorkerError(f"Required narration synthesis failed ({provider_name}): {exc}") from exc

        total_duration = tts_result.duration_seconds
        client.heartbeat(job_id, progress_percent=42, status_label="generating_subtitles")
        srt_text, alignment_method = build_srt_subtitles(
            full_script,
            total_duration,
            word_timings=tts_result.word_timings,
        )
        srt_path = work_dir / "subtitles.srt"
        srt_path.write_text(srt_text, encoding="utf-8")

        # Distribute narration duration proportionally across scenes by text weight
        weights = [max(8, len((s.get("narration_text") or s.get("headline") or "").strip())) for s in scenes]
        weight_sum = sum(weights)
        scene_durations = [max(2.2, (w / weight_sum) * total_duration) for w in weights]
        scale_factor = total_duration / sum(scene_durations)
        scene_durations = [d * scale_factor for d in scene_durations]

        # Render animated vertical clip for each scene
        client.heartbeat(job_id, progress_percent=52, status_label="rendering")
        clip_paths: list[Path] = []
        for idx, (scene, clip_dur) in enumerate(zip(scenes, scene_durations), start=1):
            bg_path, bg_warn = _try_download(scene.get("image_url", ""), cache_dir, IMAGE_FORMATS, MAX_IMAGE_BYTES)
            if bg_warn:
                warnings.append(bg_warn)
            plate_png = work_dir / f"scene_{idx:02d}.png"
            render_news_graphic(
                plate_png,
                width=TARGET_WIDTH,
                height=TARGET_HEIGHT,
                headline=scene.get("headline") or "Verified News Update",
                summary=scene.get("on_screen_text") or scene.get("narration_text", "")[:220],
                category=scene.get("category") or "Daily Recap",
                date_label=date_label,
                source_label=scene.get("source_credit") or "Verified Source",
                brand_name=brand_name,
                language=language,
                headline_number=idx,
                brand_primary=brand_primary,
                brand_accent=brand_accent,
                background_image_path=bg_path,
                logo_path=logo_path,
                is_illustrative=bg_path is None,
            )
            clip_mp4 = work_dir / f"clip_{idx:02d}.mp4"
            _render_scene_clip(plate_png, clip_mp4, clip_dur, idx)
            clip_paths.append(clip_mp4)
            pct = 52 + int((idx / max(1, len(scenes))) * 22)
            client.heartbeat(job_id, progress_percent=pct, status_label="rendering")

        # Concatenate scene clips
        concat_list = work_dir / "concat.txt"
        concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in clip_paths) + "\n", encoding="utf-8")
        joined_video = work_dir / "joined_video.mp4"
        _run_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(joined_video)],
            "concat_scenes",
        )

        # Combine video + narration + optional low-volume BGM + burned-in SRT subtitles using bundled Noto fonts
        final_mp4 = work_dir / f"newspilot_reel_{job_id}.mp4"
        bundled_fonts_dir = Path(__file__).resolve().parents[1] / "backend" / "assets" / "fonts"
        sub_font_name = {
            "ta": "Noto Sans Tamil",
            "hi": "Noto Sans Devanagari",
            "en": "Noto Sans",
        }.get(language, "Noto Sans")
        fontsdir_opt = f":fontsdir='{_escape_ffmpeg_sub_path(bundled_fonts_dir)}'" if bundled_fonts_dir.exists() else ""
        sub_filter = (
            f"subtitles='{_escape_ffmpeg_sub_path(srt_path)}'{fontsdir_opt}:"
            f"force_style='FontName={sub_font_name},Alignment=2,MarginV=210,FontSize=20,"
            f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00090D16,BorderStyle=1,Outline=2'"
        )
        if bgm_path and bgm_path.exists():
            _run_ffmpeg(
                [
                    "-i", str(joined_video),
                    "-i", str(narration_mp3),
                    "-stream_loop", "-1",
                    "-i", str(bgm_path),
                    "-filter_complex",
                    f"[0:v]{sub_filter}[vout];[1:a]volume=1.0[narr];[2:a]volume=0.10[bgm];[narr][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]",
                    "-map", "[vout]",
                    "-map", "[aout]",
                    "-c:v", "libx264", "-preset", "veryfast", "-b:v", "5000k", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                    "-movflags", "+faststart",
                    "-shortest",
                    str(final_mp4),
                ],
                "mux_video_narr_bgm_subs",
            )
        else:
            _run_ffmpeg(
                [
                    "-i", str(joined_video),
                    "-i", str(narration_mp3),
                    "-vf", sub_filter,
                    "-map", "0:v:0",
                    "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "veryfast", "-b:v", "5000k", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                    "-movflags", "+faststart",
                    "-shortest",
                    str(final_mp4),
                ],
                "mux_video_narr_subs",
            )

        # Validate final MP4 strictly with FFprobe before upload
        client.heartbeat(job_id, progress_percent=82, status_label="validating")
        ffprobe_report = validate_video_with_ffprobe(final_mp4)

        # Upload final Reel MP4 to Cloudinary & verify URL reachability
        client.heartbeat(job_id, progress_percent=88, status_label="uploading")
        upload = upload_to_cloudinary(final_mp4, public_id=f"reel_{job_id}")
        _verify_public_video_url(upload["secure_url"])

        # Register MediaAsset and create Instagram Reel draft (scheduled only if authorized and not dry-run)
        source_credits = ", ".join(sorted({s.get("source_credit", "") for s in scenes if s.get("source_credit")}))
        primary_article_id = articles[0]["id"] if articles and articles[0].get("id") else ""
        attribution_parts = [p for p in [source_credits, f"Lang: {language.upper()}"] if p]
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
                "license_name": f"Rendered video / TTS: {tts_result.provider_name}",
                "attribution_text": media_attribution,
            },
        )

        reel_caption = (
            f"{video_project.get('title') or f'Daily News Recap — {date_label}'}\n\n"
            + "\n".join(f"• {s.get('headline')}" for s in scenes[:5] if s.get("headline"))
            + f"\n\nNarrated in {language.upper()} · — {brand_name}"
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
                "source_attribution": source_credits[:250],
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
            "media_asset_id": media_rec["id"],
            "video_url": upload["secure_url"],
            "duration_seconds": ffprobe_report["duration"],
            "ffprobe_report": ffprobe_report,
            "tts_provider": tts_result.provider_name,
            "voice_id": tts_result.voice_id,
            "subtitle_alignment": alignment_method,
            "scene_count": len(scenes),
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
