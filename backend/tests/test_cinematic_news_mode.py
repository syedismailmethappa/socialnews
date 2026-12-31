"""
Regression tests for Full-Screen Cinematic News Mode video rendering.

Validates:
  - Default layout_mode='cinematic_fullscreen' with zero text-only intro/headline/outro scenes
  - Backward-compatible layout_mode='classic_boxed' rollback option
  - Design-settings sanitizer allow-listing of cinematic layout flags
  - Spoken narration sanitization (strips URLs, image credits, and source/publisher readouts
    while preserving factual reporting attribution and internal source_credit)
  - Deterministic scene builder no longer creates spoken publisher-attribution closing scenes
  - Mandatory copyright/licensing credit gating (shows CC-BY/©/agency credits, hides plain publisher bars)
  - Full-screen photo composition aspect preservation & blurred background extension (when Pillow installed)
  - Filter graph structure across Ken Burns motion modes, transitions, stock video & CTA overlay
  - REAL end-to-end FFmpeg + FFprobe 1080x1920 @ 30 FPS H.264/AAC MP4 render verification:
      * Exact codec, resolution, frame rate, pixel format, audio stream & duration
      * Proves Ken Burns produces real motion between early and late frames
      * Proves follow CTA overlay fades in over the live photo (no text-only outro cut)
      * Burns real Tamil ASS subtitles with bundled NotoSansTamil fonts
"""
from __future__ import annotations

import hashlib
import importlib.util
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "workers") not in sys.path:
    sys.path.insert(0, str(ROOT / "workers"))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

HAS_PIL = importlib.util.find_spec("PIL") is not None
HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


video_templates = _load_module("vt_cine_test", ROOT / "workers" / "video_templates.py")
broadcast_templates = _load_module("bt_cine_test", ROOT / "backend" / "apps" / "videos" / "broadcast_templates.py")
tamil_narration = _load_module("tn_cine_test", ROOT / "workers" / "tamil_narration.py")
tamil_narration_backend = _load_module("tn_be_cine_test", ROOT / "backend" / "apps" / "videos" / "tamil_narration.py")
tts_provider = _load_module("tts_cine_test", ROOT / "workers" / "tts_provider.py")


def _load_video_worker_isolated():
    """Import workers/video_worker.py without polluting sys.modules with stubs."""
    saved: dict[str, types.ModuleType | None] = {}
    stub_names = ("PIL", "PIL.ImageFont", "requests", "renderer_utils", "safe_media", "worker_client")
    for name in stub_names:
        saved[name] = sys.modules.get(name)
    try:
        if "requests" not in sys.modules:
            req_stub = types.ModuleType("requests")
            req_stub.RequestException = Exception  # type: ignore[attr-defined]
            sys.modules["requests"] = req_stub
        if not HAS_PIL:
            ru_stub = types.ModuleType("renderer_utils")
            for fn in (
                "has_mandatory_license_attribution",
                "render_cinematic_cta_overlay_layer",
                "render_cinematic_overlay_layer",
                "render_cinematic_photo_layer",
                "render_closing_card_layers",
                "render_headline_scene_layers",
                "render_media_stage_layer",
                "render_opening_scene_layers",
                "render_scene_background",
                "render_scene_badge_layer",
                "render_scene_overlay_layer",
            ):
                setattr(ru_stub, fn, lambda *a, **k: None)
            ru_stub.has_mandatory_license_attribution = lambda **k: bool(  # type: ignore[attr-defined]
                k.get("requires_attribution")
                or any(
                    tok in f"{k.get('image_license', '')} {k.get('license_url', '')} {k.get('image_credit', '')}".lower()
                    for tok in ("cc-by", "cc by", "creative commons", "©", "copyright", "reuters", "ap photo", "afp", "wikimedia", "getty")
                )
            )
            sys.modules["renderer_utils"] = ru_stub
        if "safe_media" not in sys.modules:
            sm_stub = types.ModuleType("safe_media")
            sm_stub.MAX_AUDIO_BYTES = 25 * 1024 * 1024  # type: ignore[attr-defined]
            sm_stub.MAX_IMAGE_BYTES = 12 * 1024 * 1024  # type: ignore[attr-defined]
            sm_stub.MAX_VIDEO_BYTES = 45 * 1024 * 1024  # type: ignore[attr-defined]
            sm_stub.UnsafeMediaError = RuntimeError  # type: ignore[attr-defined]
            for fn in (
                "download_secure_asset",
                "fetch_og_image_candidates",
                "inspect_and_normalize_image",
                "is_rendered_output_url",
                "render_temp_workspace",
            ):
                setattr(sm_stub, fn, lambda *a, **k: None)
            sys.modules["safe_media"] = sm_stub
        if "worker_client" not in sys.modules:
            wc_stub = types.ModuleType("worker_client")
            wc_stub.WorkerClient = object  # type: ignore[attr-defined]
            sys.modules["worker_client"] = wc_stub
        # Remove any cached video_worker alias so it loads cleanly with current dependencies
        return _load_module("vw_cine_test", ROOT / "workers" / "video_worker.py")
    finally:
        for name, old_mod in saved.items():
            if old_mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old_mod


video_worker = _load_video_worker_isolated()


def _run_ffmpeg_helper(args: list[str]) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
        capture_output=True,
        text=True,
        timeout=90,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg helper failed: {proc.stderr.strip()}")


def _write_test_wav(path: Path, duration_sec: float = 5.4, sample_rate: int = 44100) -> None:
    n_samples = int(duration_sec * sample_rate)
    frames = bytearray()
    for i in range(n_samples):
        t = i / sample_rate
        # Gentle pleasant tone simulating speech envelope
        env = 0.25 + 0.15 * math.sin(2 * math.pi * 2.5 * t)
        val = int(max(-32000, min(32000, 12000 * env * math.sin(2 * math.pi * 240.0 * t))))
        frames.extend(struct.pack("<hh", val, val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))


def _frame_md5(video_path: Path, timestamp_sec: float) -> str:
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", f"{timestamp_sec:.2f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-",
        ],
        capture_output=True,
        timeout=30,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"Failed extracting frame at {timestamp_sec}s: {proc.stderr.decode(errors='ignore')}")
    return hashlib.md5(proc.stdout).hexdigest()


def _crop_region_md5(video_path: Path, timestamp_sec: float, w: int, h: int, x: int, y: int) -> str:
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", f"{timestamp_sec:.2f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", f"crop={w}:{h}:{x}:{y}",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-",
        ],
        capture_output=True,
        timeout=30,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"Failed extracting crop at {timestamp_sec}s: {proc.stderr.decode(errors='ignore')}")
    return hashlib.md5(proc.stdout).hexdigest()


class CinematicNewsModeTests(unittest.TestCase):
    def test_cinematic_fullscreen_is_default_without_intro_or_outro_cards(self):
        for tpl_id in ("modern_news", "tamil_news", "ismanews_tamil_nadu", "ismanews_breaking"):
            eff = video_templates.resolve_effective_design(tpl_id, {}, {}, language="ta")
            self.assertEqual(eff["layout_mode"], "cinematic_fullscreen")
            self.assertTrue(eff["cinematic_fullscreen"])
            self.assertFalse(eff["intro_enabled"])
            self.assertFalse(eff["broadcast_sequence_enabled"])
            self.assertFalse(eff["outro_enabled"])
            self.assertFalse(eff["outro_card_enabled"])
            self.assertTrue(eff["follow_cta_overlay_enabled"])
            self.assertFalse(eff["show_source_label"])
            self.assertTrue(eff["preserve_mandatory_credit"])
            self.assertTrue(eff["ken_burns_enabled"])
            self.assertEqual(eff["instagram_handle"], "@news.isma")

        # Classic boxed layout remains available if explicitly requested
        legacy = video_templates.resolve_effective_design(
            "ismanews_tamil_nadu", {"layout_mode": "classic_boxed"}, {}, language="ta"
        )
        self.assertEqual(legacy["layout_mode"], "classic_boxed")
        self.assertFalse(legacy["cinematic_fullscreen"])
        self.assertTrue(legacy["broadcast_sequence_enabled"])
        self.assertTrue(legacy["outro_enabled"])

    def test_sanitize_design_settings_allows_cinematic_flags_and_rejects_invalid_mode(self):
        clean = broadcast_templates.sanitize_design_settings(
            {
                "layout_mode": "cinematic_fullscreen",
                "cinematic_fullscreen": True,
                "follow_cta_overlay_enabled": True,
                "show_source_label": False,
                "ken_burns_enabled": True,
                "subtitle_style": "minimal_shadow",
                "intro_outro_style": "broadcast_sting",
            }
        )
        self.assertEqual(clean["layout_mode"], "cinematic_fullscreen")
        self.assertTrue(clean["cinematic_fullscreen"])
        self.assertTrue(clean["follow_cta_overlay_enabled"])
        self.assertFalse(clean["show_source_label"])
        self.assertTrue(clean["ken_burns_enabled"])
        self.assertEqual(clean["subtitle_style"], "minimal_shadow")
        self.assertEqual(clean["intro_outro_style"], "broadcast_sting")

        classic = broadcast_templates.sanitize_design_settings(
            {
                "layout_mode": "classic_boxed",
                "subtitle_style": "high_contrast",
                "intro_outro_style": "minimal_fade",
            }
        )
        self.assertEqual(classic["layout_mode"], "classic_boxed")
        self.assertEqual(classic["subtitle_style"], "high_contrast")
        self.assertEqual(classic["intro_outro_style"], "minimal_fade")

        invalid = broadcast_templates.sanitize_design_settings(
            {
                "layout_mode": "tiny_box_hack",
                "subtitle_style": "neon_glow",
                "intro_outro_style": "autoplay_music",
            }
        )
        self.assertNotIn("layout_mode", invalid)
        self.assertNotIn("subtitle_style", invalid)
        self.assertNotIn("intro_outro_style", invalid)

    def test_narration_strips_sources_credits_urls_but_keeps_factual_reporting_attribution(self):
        raw = (
            "சென்னையில் இன்று புதிய மெட்ரோ ரயில் சேவை தொடங்கப்பட்டுள்ளது. "
            "ஐ.நா. அறிக்கையின்படி பொது போக்குவரத்து பயன்பாடு உயர்ந்துள்ளது. "
            "ஆதாரம்: பி.பி.சி. தமிழ். "
            "Photo credit: Getty Images. "
            "https://example.com/news/metro "
            "Source: Reuters."
        )
        for mod in (tamil_narration, tamil_narration_backend):
            stripped = mod.strip_spoken_source_credits(raw, publisher_names=["BBC", "பி.பி.சி. தமிழ்"])
            self.assertIn("சென்னையில் இன்று புதிய மெட்ரோ ரயில் சேவை", stripped)
            self.assertIn("ஐ.நா. அறிக்கையின்படி", stripped)
            self.assertNotIn("ஆதாரம்:", stripped)
            self.assertNotIn("பி.பி.சி. தமிழ்", stripped)
            self.assertNotIn("Getty Images", stripped)
            self.assertNotIn("Reuters", stripped)
            self.assertNotIn("https://", stripped)

        prepared = tamil_narration.prepare_tamil_reel_narration(
            "சென்னையில் இன்று கனமழை பெய்துள்ளது. வானிலை ஆய்வு மையம் அறிவிப்பின்படி நாளை மழை தொடரும். ஆதாரம்: தி இந்து.",
            publisher_names=["தி இந்து"],
            include_intro=False,
            include_outro=True,
        )
        self.assertTrue(prepared["is_valid"], f"Expected valid Tamil narration, got: {prepared['reasons']}")
        self.assertIn("வானிலை ஆய்வு மையம் அறிவிப்பின்படி", prepared["script"])
        self.assertNotIn("ஆதாரம்:", prepared["script"])
        self.assertNotIn("தி இந்து", prepared["script"])

    def test_deterministic_scene_builder_omits_spoken_source_scene(self):
        urls_src = (ROOT / "backend" / "apps" / "videos" / "urls.py").read_text(encoding="utf-8")
        self.assertNotIn('Branded attribution closing card with source credit', urls_src)
        self.assertNotIn('closing_credit_spoken', urls_src)
        self.assertIn('"source_credit": credit', urls_src)

    def test_mandatory_credit_resolver_keeps_license_notices_and_hides_plain_publishers(self):
        self.assertEqual(
            video_worker._resolve_mandatory_credit(
                {"image_license": "Pixabay License", "image_credit": "Open Graph (BBC)"},
                {"publisher_name": "BBC"},
                "Open Graph (BBC)",
            ),
            "",
        )
        self.assertEqual(
            video_worker._resolve_mandatory_credit(
                {"image_license": "CC BY 4.0", "image_credit": "John Doe"},
                {},
                "John Doe",
            ),
            "Photo: John Doe (CC BY 4.0)",
        )
        self.assertEqual(
            video_worker._resolve_mandatory_credit(
                {"image_license": "", "image_credit": "© Reuters"},
                {},
                "© Reuters",
            ),
            "Photo: © Reuters",
        )
        self.assertEqual(
            video_worker._resolve_mandatory_credit(
                {"image_license": "Editorial", "requires_attribution": True, "image_credit": "ISRO"},
                {},
                "ISRO",
            ),
            "Photo: ISRO (Editorial)",
        )

    def test_cinematic_filter_graphs_across_motion_modes_and_transitions(self):
        for scene_idx in (1, 2, 3):
            fg, dur, frames = video_worker._build_cinematic_scene_clip_filter_graph(
                duration_sec=4.0,
                scene_idx=scene_idx,
                stage_is_video=False,
                cta_idx=2 if scene_idx == 2 else None,
                cta_start_sec=2.0,
                ken_burns_enabled=True,
                transition_style="crossfade",
            )
            self.assertEqual(dur, 4.0)
            self.assertEqual(frames, 120)
            self.assertIn("zoompan=", fg)
            self.assertIn("s=1080x1920:fps=30", fg)
            self.assertIn("format=yuv420p", fg)
            if scene_idx == 2:
                self.assertIn("[cta]", fg)
                self.assertIn("fade=t=in:st=2.00:d=0.45:alpha=1", fg)
            else:
                self.assertNotIn("[cta]", fg)

        vid_fg, _, _ = video_worker._build_cinematic_scene_clip_filter_graph(
            duration_sec=5.0, scene_idx=1, stage_is_video=True, transition_style="fade"
        )
        self.assertIn("force_original_aspect_ratio=increase", vid_fg)
        self.assertIn("fade=t=out:", vid_fg)

        # Progress bar in final mux aligns with cinematic progress bar zone
        design = video_templates.resolve_effective_design("ismanews_tamil_nadu", {}, {}, language="ta")
        mux_fg, _ = video_worker._build_final_mux_filter_graph(
            ass_path=Path("/tmp/subtitles.ass"),
            total_video_duration=10.0,
            design=design,
            include_bgm=False,
        )
        py0, _py1 = video_templates.CINEMATIC_PROGRESS_BAR
        self.assertIn(f"overlay=x=64:y={py0}:shortest=1", mux_fg)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed in this environment")
    def test_pillow_cinematic_photo_fit_and_overlays(self):
        from PIL import Image

        ru = _load_module("ru_cine_pil", ROOT / "workers" / "renderer_utils.py")
        # Landscape 16:9 news photo -> blurred background extension preserving full subject width
        wide_img = Image.new("RGB", (1600, 900), (24, 96, 168))
        composed_wide, fit_wide = ru.fit_photo_fullscreen_cinematic(wide_img, 1080, 1920)
        self.assertEqual(composed_wide.size, (1080, 1920))
        self.assertEqual(fit_wide, "blurred_extension")

        # Portrait 9:16 photo -> clean full-bleed cover crop
        tall_img = Image.new("RGB", (1080, 1920), (120, 48, 32))
        composed_tall, fit_tall = ru.fit_photo_fullscreen_cinematic(tall_img, 1080, 1920)
        self.assertEqual(composed_tall.size, (1080, 1920))
        self.assertEqual(fit_tall, "cover_crop")

        design = video_templates.resolve_effective_design("ismanews_tamil_nadu", {}, {}, language="ta")
        with tempfile.TemporaryDirectory(prefix="cine_pil_") as tmp:
            td = Path(tmp)
            ov = ru.render_cinematic_overlay_layer(
                td / "ov.png",
                headline="சென்னையில் இன்று புதிய மெட்ரோ ரயில் சேவை தொடக்கம்",
                language="ta",
                design=design,
                category_label="tamil_nadu",
                mandatory_credit="Photo: CC BY 4.0",
            )
            cta = ru.render_cinematic_cta_overlay_layer(td / "cta.png", language="ta", design=design)
            self.assertTrue(ov.exists() and ov.stat().st_size > 1000)
            self.assertTrue(cta.exists() and cta.stat().st_size > 1000)
            with Image.open(ov) as ov_img:
                self.assertEqual(ov_img.size, (1080, 1920))
                self.assertEqual(ov_img.mode, "RGBA")

    @unittest.skipUnless(HAS_FFMPEG, "FFmpeg/FFprobe not installed in this environment")
    def test_real_ffmpeg_cinematic_1080x1920_30fps_h264_aac_render(self):
        design = video_templates.resolve_effective_design("ismanews_tamil_nadu", {}, {}, language="ta")
        with tempfile.TemporaryDirectory(prefix="cine_render_") as tmp:
            td = Path(tmp)
            photo1 = td / "photo1.png"
            photo2 = td / "photo2.png"
            ov1 = td / "ov1.png"
            ov2 = td / "ov2.png"
            cta = td / "cta.png"
            wav_path = td / "narration.wav"
            ass_path = td / "subtitles.ass"
            clip1 = td / "clip_01.mp4"
            clip2 = td / "clip_02.mp4"
            joined = td / "joined.mp4"
            final_mp4 = td / "final_cinematic.mp4"

            # Generate rich full-screen test news photos with visible detail so Ken Burns motion is measurable
            _run_ffmpeg_helper([
                "-f", "lavfi", "-i",
                "color=c=#1B4F72:s=1166x2074:d=1,geq=r='40+120*X/W':g='70+90*Y/H':b='140+80*(sin(X/55)*cos(Y/70))'",
                "-frames:v", "1", str(photo1),
            ])
            _run_ffmpeg_helper([
                "-f", "lavfi", "-i",
                "color=c=#4A235A:s=1166x2074:d=1,geq=r='130+70*cos(X/60)':g='55+90*Y/H':b='110+90*X/W'",
                "-frames:v", "1", str(photo2),
            ])
            # Transparent cinematic overlays (simulating top-left logo + bottom dark gradient scrim)
            _run_ffmpeg_helper([
                "-f", "lavfi", "-i",
                "color=c=black@0.0:s=1080x1920:d=1,format=rgba,"
                "drawbox=x=64:y=64:w=72:h=72:color=#1259E8@0.95:t=fill,"
                "drawbox=x=0:y=920:w=1080:h=1000:color=#050912@0.55:t=fill",
                "-frames:v", "1", str(ov1),
            ])
            _run_ffmpeg_helper([
                "-f", "lavfi", "-i",
                "color=c=black@0.0:s=1080x1920:d=1,format=rgba,"
                "drawbox=x=64:y=64:w=72:h=72:color=#1259E8@0.95:t=fill,"
                "drawbox=x=0:y=920:w=1080:h=1000:color=#050912@0.55:t=fill",
                "-frames:v", "1", str(ov2),
            ])
            # Transparent follow CTA pill overlay positioned inside CINEMATIC_CTA_ZONE
            cy0, cy1 = video_templates.CINEMATIC_CTA_ZONE
            _run_ffmpeg_helper([
                "-f", "lavfi", "-i",
                f"color=c=black@0.0:s=1080x1920:d=1,format=rgba,"
                f"drawbox=x=64:y={cy0}:w=560:h={cy1 - cy0}:color=#1259E8@0.95:t=fill",
                "-frames:v", "1", str(cta),
            ])

            _write_test_wav(wav_path, duration_sec=5.4)
            ass_text, _ = tts_provider.build_ass_subtitles(
                "சென்னையில் இன்று புதிய மெட்ரோ ரயில் சேவை தொடங்கப்பட்டுள்ளது.",
                duration_seconds=5.4,
                language="ta",
                font_size=42,
                margin_v=int(design["subtitle_margin_v"]),
                accent_color=design["accent_color"],
                bg_color=design["subtitle_bg_color"],
                bg_alpha_byte=140,
                highlight_active_word=True,
                start_offset_seconds=0.0,
            )
            ass_path.write_text(ass_text, encoding="utf-8")

            # Render Scene 1 (zoom-in pan right) & Scene 2 (zoom-out pan left + fading CTA overlay)
            video_worker._render_cinematic_scene_clip(
                photo1, ov1, clip1,
                duration_sec=3.0, scene_idx=1,
                ken_burns_enabled=True, transition_style="crossfade",
            )
            video_worker._render_cinematic_scene_clip(
                photo2, ov2, clip2,
                duration_sec=3.0, scene_idx=2,
                cta_png=cta, cta_start_sec=1.2,
                ken_burns_enabled=True, transition_style="crossfade",
            )

            total_dur = video_worker._join_scene_clips([clip1, clip2], [3.0, 3.0], joined, "crossfade")
            self.assertGreater(total_dur, 5.0)
            self.assertLess(total_dur, 6.2)

            video_worker._mux_final_broadcast_mp4(
                joined_video=joined,
                narration_audio=wav_path,
                ass_path=ass_path,
                final_mp4=final_mp4,
                total_video_duration=total_dur,
                design=design,
                bgm_path=None,
                intro_offset_sec=0.0,
                outro_duration_sec=0.0,
            )

            # Validate final MP4 strictly with FFprobe
            report = video_worker.validate_video_with_ffprobe(final_mp4)
            self.assertEqual(report["width"], 1080)
            self.assertEqual(report["height"], 1920)
            self.assertEqual(report["video_codec"], "h264")
            self.assertEqual(report["audio_codec"], "aac")
            self.assertEqual(report["pixel_format"], "yuv420p")
            self.assertGreaterEqual(report["fps"], 29.5)
            self.assertLessEqual(report["fps"], 30.5)
            self.assertGreater(report["duration"], 5.0)
            self.assertGreater(report["file_size_bytes"], 50_000)

            # Verify Ken Burns zoom/pan actually animates pixels over time
            md5_early = _frame_md5(final_mp4, 0.4)
            md5_mid = _frame_md5(final_mp4, 2.0)
            self.assertNotEqual(md5_early, md5_mid, "Ken Burns frames remained static between t=0.4s and t=2.0s")

            # Verify follow CTA overlay fades in over the live photo on Scene 2
            cta_before = _crop_region_md5(final_mp4, 3.1, 480, cy1 - cy0 - 8, 80, cy0 + 4)
            cta_after = _crop_region_md5(final_mp4, 5.1, 480, cy1 - cy0 - 8, 80, cy0 + 4)
            self.assertNotEqual(cta_before, cta_after, "Follow CTA overlay did not appear over Scene 2 photo")


if __name__ == "__main__":
    unittest.main()
