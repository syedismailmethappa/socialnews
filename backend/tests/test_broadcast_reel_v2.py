"""
Regression tests for the IsmaNEWS Broadcast v2 automated Reel rendering engine.

Validates:
  - 6 new category-matched IsmaNEWS Broadcast v2 styles + 6 legacy rollback styles
  - Strict breaking-news gating (ordinary stories are never labeled Breaking News)
  - Design-settings sanitizer & resolver allow-list / clamping
  - Original local broadcast WAV audio assets (existence, format, duration, peak level)
  - ASS/SRT subtitle intro offset shifting & strict max-2-lines-per-cue enforcement
  - FFmpeg filter graphs (Scene 1 opening, Scene 2 headline, final mux with sidechain ducking)
  - Duplicate photo URL guard in worker pipeline
"""
from __future__ import annotations

import importlib.util
import struct
import sys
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


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


video_templates = _load_module("vt_test", ROOT / "workers" / "video_templates.py")
broadcast_templates = _load_module("bt_test", ROOT / "backend" / "apps" / "videos" / "broadcast_templates.py")
tts_provider = _load_module("tts_test", ROOT / "workers" / "tts_provider.py")


def _load_video_worker_with_stubs():
    """Import workers/video_worker.py cleanly without contaminating global sys.modules.

    Uses genuinely installed packages (Pillow, requests) whenever available. Only installs
    temporary scoped stubs when an optional dependency is missing in a minimal environment,
    and restores sys.modules completely before returning so subsequent tests see real modules.
    """
    saved_modules: dict[str, object | None] = {}

    def _set_stub(mod_name: str, mod_obj: object) -> None:
        if mod_name not in saved_modules:
            saved_modules[mod_name] = sys.modules.get(mod_name)
        sys.modules[mod_name] = mod_obj

    def _has_real_module(mod_name: str) -> bool:
        try:
            return importlib.util.find_spec(mod_name) is not None
        except Exception:
            return False

    try:
        has_requests = _has_real_module("requests")
        has_pil = _has_real_module("PIL")
        if has_requests and has_pil:
            return _load_module("vw_test", ROOT / "workers" / "video_worker.py")

        if not has_requests and "requests" not in sys.modules:
            req_stub = types.ModuleType("requests")
            req_stub.get = None
            req_stub.head = None
            _set_stub("requests", req_stub)
        if not has_pil and "PIL" not in sys.modules:
            pil_stub = types.ModuleType("PIL")
            for sub in ("Image", "ImageDraw", "ImageFilter", "ImageFont", "ImageOps", "features"):
                sub_mod = types.ModuleType(f"PIL.{sub}")
                setattr(pil_stub, sub, sub_mod)
                _set_stub(f"PIL.{sub}", sub_mod)
            _set_stub("PIL", pil_stub)

        try:
            return _load_module("vw_test", ROOT / "workers" / "video_worker.py")
        except Exception:
            ru_stub = types.ModuleType("renderer_utils")
            for fn in (
                "render_closing_card_layers",
                "render_headline_scene_layers",
                "render_media_stage_layer",
                "render_opening_scene_layers",
                "render_scene_background",
                "render_scene_badge_layer",
                "render_scene_overlay_layer",
            ):
                setattr(ru_stub, fn, lambda *a, **kw: None)
            _set_stub("renderer_utils", ru_stub)

            sm_stub = types.ModuleType("safe_media")
            sm_stub.MAX_AUDIO_BYTES = 10_000_000
            sm_stub.MAX_IMAGE_BYTES = 10_000_000
            sm_stub.MAX_VIDEO_BYTES = 50_000_000
            sm_stub.UnsafeMediaError = RuntimeError
            for fn in (
                "download_secure_asset",
                "fetch_og_image_candidates",
                "inspect_and_normalize_image",
                "is_rendered_output_url",
                "render_temp_workspace",
            ):
                setattr(sm_stub, fn, lambda *a, **kw: None)
            _set_stub("safe_media", sm_stub)

            wc_stub = types.ModuleType("worker_client")
            wc_stub.WorkerClient = object
            _set_stub("worker_client", wc_stub)

            return _load_module("vw_test_stubbed", ROOT / "workers" / "video_worker.py")
    finally:
        for mod_name, prev_mod in saved_modules.items():
            if prev_mod is None:
                sys.modules.pop(mod_name, None)
            else:
                sys.modules[mod_name] = prev_mod


video_worker = _load_video_worker_with_stubs()


class BroadcastReelV2Tests(unittest.TestCase):
    def test_six_v2_styles_and_six_legacy_rollback_styles_synced(self):
        self.assertEqual(len(video_templates.LEGACY_TEMPLATE_IDS), 6)
        self.assertEqual(len(video_templates.BROADCAST_V2_TEMPLATE_IDS), 6)
        self.assertEqual(video_templates.LEGACY_TEMPLATE_IDS, broadcast_templates.LEGACY_TEMPLATE_IDS)
        self.assertEqual(video_templates.BROADCAST_V2_TEMPLATE_IDS, broadcast_templates.BROADCAST_V2_TEMPLATE_IDS)

        for tid in video_templates.BROADCAST_V2_TEMPLATE_IDS:
            self.assertIn(tid, video_templates.VIDEO_TEMPLATES)
            self.assertIn(tid, broadcast_templates.BROADCAST_TEMPLATE_MAP)
            self.assertEqual(video_templates.VIDEO_TEMPLATES[tid].primary_color, "#081225")
        for tid in video_templates.LEGACY_TEMPLATE_IDS:
            self.assertIn(tid, video_templates.VIDEO_TEMPLATES)
            self.assertIn(tid, broadcast_templates.BROADCAST_TEMPLATE_MAP)

    def test_strict_breaking_news_gating(self):
        # Ordinary stories MUST NOT be classified as breaking news
        for cat in ("", "news", "general", "tamil_nadu", "india", "world", "sports", "technology", "business"):
            self.assertFalse(video_templates.is_genuinely_breaking(cat, video_type="single", is_breaking=False))
            self.assertNotEqual(
                video_templates.pick_ismanews_reel_style(cat, is_breaking=False, video_type="single"),
                "ismanews_breaking",
            )
        # True breaking indicators DO select breaking style
        self.assertTrue(video_templates.is_genuinely_breaking("world", is_breaking=True))
        self.assertTrue(video_templates.is_genuinely_breaking("general", video_type="breaking"))
        self.assertTrue(video_templates.is_genuinely_breaking("breaking_news"))
        self.assertEqual(video_templates.pick_ismanews_reel_style("world", is_breaking=True), "ismanews_breaking")

    def test_category_style_routing(self):
        self.assertEqual(video_templates.pick_ismanews_reel_style("tamil_nadu"), "ismanews_tamil_nadu")
        self.assertEqual(video_templates.pick_ismanews_reel_style("india"), "ismanews_india")
        self.assertEqual(video_templates.pick_ismanews_reel_style("world"), "ismanews_world")
        self.assertEqual(video_templates.pick_ismanews_reel_style("technology"), "ismanews_tech_business")
        self.assertEqual(video_templates.pick_ismanews_reel_style("business"), "ismanews_tech_business")
        self.assertEqual(video_templates.pick_ismanews_reel_style("sports"), "ismanews_sports")
        self.assertEqual(video_templates.pick_ismanews_reel_style("cricket"), "ismanews_sports")

        # Legacy rollback default remains intact unless explicitly opted into v2
        self.assertEqual(
            broadcast_templates.pick_default_template_id("ta", video_type="single", category="sports", use_broadcast_v2=False),
            "tamil_news",
        )
        self.assertEqual(
            broadcast_templates.pick_default_template_id("ta", video_type="single", category="sports", use_broadcast_v2=True),
            "ismanews_sports",
        )

    def test_resolve_and_sanitize_v2_design_settings(self):
        sanitized = broadcast_templates.sanitize_design_settings(
            {
                "broadcast_sequence_enabled": True,
                "intro_sound_enabled": False,
                "background_audio_enabled": True,
                "outro_enabled": False,
                "ticker_enabled": True,
                "intro_duration_seconds": 99.0,
                "outro_duration_seconds": 0.2,
                "is_breaking_story": False,
                "background_music_volume": 0.07,
            }
        )
        self.assertEqual(sanitized["intro_sound_enabled"], False)
        self.assertEqual(sanitized["outro_enabled"], False)
        self.assertEqual(sanitized["intro_duration_seconds"], 3.0)
        self.assertEqual(sanitized["outro_duration_seconds"], 1.5)
        self.assertEqual(sanitized["background_music_volume"], 0.07)

        eff = video_templates.resolve_effective_design("ismanews_tamil_nadu", {}, {}, language="ta")
        self.assertTrue(eff["is_broadcast_v2"])
        self.assertEqual(eff["layout_mode"], "cinematic_fullscreen")
        self.assertTrue(eff["cinematic_fullscreen"])
        self.assertFalse(eff["broadcast_sequence_enabled"])
        self.assertFalse(eff["intro_enabled"])
        self.assertFalse(eff["outro_enabled"])
        self.assertFalse(eff["outro_card_enabled"])
        self.assertTrue(eff["follow_cta_overlay_enabled"])
        self.assertFalse(eff["show_source_label"])
        self.assertTrue(eff["ken_burns_enabled"])
        self.assertFalse(eff["intro_sound_enabled"])
        self.assertTrue(eff["background_audio_enabled"])
        self.assertEqual(eff["background_music_volume"], 0.07)
        self.assertEqual(eff["closing_cta_text"], "மேலும் செய்திகளுக்கு")
        self.assertEqual(eff["instagram_handle"], "@news.isma")

        legacy = video_templates.resolve_effective_design(
            "ismanews_tamil_nadu", {"layout_mode": "classic_boxed"}, {}, language="ta"
        )
        self.assertEqual(legacy["layout_mode"], "classic_boxed")
        self.assertFalse(legacy["cinematic_fullscreen"])
        self.assertTrue(legacy["broadcast_sequence_enabled"])
        self.assertFalse(legacy["intro_enabled"])
        self.assertTrue(legacy["ticker_enabled"])
        self.assertTrue(legacy["outro_enabled"])

    def test_original_broadcast_audio_assets_valid(self):
        assets = video_worker.resolve_broadcast_audio_assets()
        expected = {
            "opening_sting": (1.8, 2.2),
            "headline_impact": (0.4, 0.8),
            "transition_whoosh": (0.25, 0.55),
            "news_bed_loop": (10.0, 14.0),
            "closing_sting": (1.8, 2.2),
        }
        for key, (min_d, max_d) in expected.items():
            path = assets[key]
            self.assertIsNotNone(path, f"Missing broadcast audio asset: {key}")
            assert path is not None
            with wave.open(str(path), "rb") as wf:
                sr = wf.getframerate()
                ch = wf.getnchannels()
                sw = wf.getsampwidth()
                n_frames = wf.getnframes()
                raw = wf.readframes(n_frames)
            dur = n_frames / sr
            samples = struct.unpack(f"<{len(raw) // 2}h", raw)
            peak = max(abs(x) for x in samples) / 32767.0
            self.assertEqual(sr, 44100)
            self.assertEqual(ch, 2)
            self.assertEqual(sw, 2)
            self.assertTrue(min_d <= dur <= max_d, f"{key} duration {dur:.2f}s out of range")
            self.assertGreater(peak, 0.20, f"{key} appears too quiet ({peak:.3f})")
            self.assertLessEqual(peak, 0.95, f"{key} risks clipping ({peak:.3f})")

    def test_ass_and_srt_intro_offset_and_max_two_lines(self):
        tamil_text = "தமிழ்நாட்டில் இன்று முக்கிய வானிலை அறிவிப்பு வெளியிடப்பட்டுள்ளது பல மாவட்டங்களில் மழைக்கு வாய்ப்பு"
        ass, _ = tts_provider.build_ass_subtitles(
            tamil_text,
            duration_seconds=12.0,
            language="ta",
            accent_color="#1259E8",
            bg_color="#081225",
            start_offset_seconds=2.0,
        )
        stats = tts_provider.validate_ass_subtitles(ass, max_lines=2)
        self.assertTrue(stats["valid"], f"Subtitle exceeded 2 lines: {stats}")
        self.assertGreater(stats["cue_count"], 0)
        first_dialogue = next(ln for ln in ass.splitlines() if ln.startswith("Dialogue:"))
        start_ts = first_dialogue.split(",")[1]
        self.assertEqual(start_ts, "0:00:02.00")

        srt, _ = tts_provider.build_srt_subtitles(tamil_text, duration_seconds=12.0, start_offset_seconds=2.0)
        self.assertIn("00:00:02,000 -->", srt)

    def test_ffmpeg_filter_graphs_opening_headline_and_ducked_mux(self):
        open_fg, open_dur, open_frames = video_worker._build_opening_clip_filter_graph(duration_sec=2.0)
        self.assertEqual(open_dur, 2.0)
        self.assertEqual(open_frames, 60)
        self.assertIn("rotate=", open_fg)

        head_fg, head_dur, head_frames = video_worker._build_headline_clip_filter_graph(duration_sec=3.0)
        self.assertEqual(head_dur, 3.0)
        self.assertEqual(head_frames, 90)
        self.assertIn("[bdg]", head_fg)

        design = video_templates.resolve_effective_design("ismanews_world", {}, {}, language="ta")
        mux_fg, dur_safe = video_worker._build_final_mux_filter_graph(
            ass_path=Path("/tmp/subtitles.ass"),
            total_video_duration=24.0,
            design=design,
            include_bgm=True,
            intro_offset_sec=2.0,
            outro_duration_sec=2.0,
            has_opening_sting=True,
            has_headline_impact=True,
            has_closing_sting=True,
            transition_offsets_sec=[5.0, 12.5, 18.0],
            use_speech_ducking=True,
        )
        self.assertEqual(dur_safe, 24.0)
        self.assertIn("adelay=2000|2000", mux_fg)
        self.assertIn("sidechaincompress", mux_fg)
        self.assertIn("normalize=0", mux_fg)
        self.assertIn("alimiter=limit=0.95", mux_fg)
        self.assertIn("[sfx_open]", mux_fg)
        self.assertIn("[sfx_impact]", mux_fg)
        self.assertIn("[sfx_close]", mux_fg)
        self.assertIn("[sfx_w0]", mux_fg)

    def test_opening_sting_trims_to_custom_intro_duration(self):
        design = video_templates.resolve_effective_design(
            "ismanews_tamil_nadu",
            {"intro_duration_seconds": 1.0},
            {},
            language="ta",
        )
        mux_fg, _ = video_worker._build_final_mux_filter_graph(
            ass_path=Path("/tmp/subtitles.ass"),
            total_video_duration=20.0,
            design=design,
            include_bgm=False,
            intro_offset_sec=1.0,
            outro_duration_sec=2.0,
            has_opening_sting=True,
            has_headline_impact=True,
            has_closing_sting=False,
            transition_offsets_sec=None,
            use_speech_ducking=True,
        )
        self.assertIn("atrim=0:1.000", mux_fg)
        self.assertIn("afade=t=out:st=0.65:d=0.35", mux_fg)
        self.assertIn("adelay=1000|1000", mux_fg)

    def test_audio_toggles_mute_layers_cleanly(self):
        design = video_templates.resolve_effective_design(
            "ismanews_india",
            {
                "background_audio_enabled": False,
                "intro_sound_enabled": False,
                "outro_enabled": False,
            },
            {},
            language="ta",
        )
        self.assertFalse(design["background_audio_enabled"])
        self.assertFalse(design["intro_sound_enabled"])
        self.assertFalse(design["outro_enabled"])
        mux_fg, _ = video_worker._build_final_mux_filter_graph(
            ass_path=Path("/tmp/subtitles.ass"),
            total_video_duration=18.0,
            design=design,
            include_bgm=False,
            intro_offset_sec=0.0,
            outro_duration_sec=0.0,
            has_opening_sting=False,
            has_headline_impact=False,
            has_closing_sting=False,
            transition_offsets_sec=None,
            use_speech_ducking=True,
        )
        self.assertNotIn("sidechaincompress", mux_fg)
        self.assertNotIn("[sfx_open]", mux_fg)
        self.assertNotIn("[sfx_impact]", mux_fg)
        self.assertNotIn("[sfx_close]", mux_fg)
        self.assertIn("alimiter=limit=0.95", mux_fg)

    def test_word_synced_tamil_subtitles_never_exceed_two_lines(self):
        words = [
            "தமிழ்நாட்டில்", "இன்று", "முக்கிய", "வானிலை", "அறிவிப்பு",
            "வெளியிடப்பட்டுள்ளது", "சென்னை", "மதுரை", "கோவை", "மாவட்டங்களில்",
            "கனமழை", "பெய்ய", "வாய்ப்பு", "உள்ளதாக", "தகவல்",
        ]
        timings = [
            tts_provider.WordTiming(text=w, start_sec=i * 0.55, end_sec=i * 0.55 + 0.45)
            for i, w in enumerate(words)
        ]
        ass, method = tts_provider.build_ass_subtitles(
            " ".join(words),
            duration_seconds=9.5,
            language="ta",
            word_timings=timings,
            accent_color="#1259E8",
            bg_color="#081225",
            highlight_active_word=True,
            start_offset_seconds=2.0,
        )
        self.assertEqual(method, "word_boundary_ass")
        stats = tts_provider.validate_ass_subtitles(ass, max_lines=2)
        self.assertTrue(stats["valid"], f"Word-synced Tamil subtitle exceeded 2 lines: {stats}")
        self.assertLessEqual(stats["max_lines_seen"], 2)
        self.assertGreaterEqual(stats["cue_count"], len(words))

    def test_daily_reels_passes_is_breaking_and_renderer_gates_live_pill(self):
        daily_reels_src = (ROOT / "backend" / "apps" / "publishing" / "daily_reels.py").read_text(encoding="utf-8")
        self.assertIn("is_breaking=is_breaking_story", daily_reels_src)
        self.assertIn('"is_breaking_story": is_breaking_story', daily_reels_src)
        renderer_src = (ROOT / "workers" / "renderer_utils.py").read_text(encoding="utf-8")
        self.assertIn('pill_label = "LIVE" if bool(design.get("is_breaking_story", False)) else "HD"', renderer_src)
        worker_src = (ROOT / "workers" / "video_worker.py").read_text(encoding="utf-8")
        self.assertIn('design["is_breaking_story"] = story_is_breaking', worker_src)
        self.assertIn('if design.get("background_audio_enabled", True):', worker_src)

    def test_no_global_pil_stub_leak_and_brand_default_synced(self):
        # Neither PIL nor worker modules may be poisoned with fake stubs after importing test_broadcast_reel_v2
        for name in ("PIL", "PIL.ImageFont", "requests", "renderer_utils", "safe_media", "worker_client"):
            mod = sys.modules.get(name)
            if mod is not None:
                mod_file = getattr(mod, "__file__", None)
                self.assertIsNotNone(mod_file, f"Stub module leaked into sys.modules[{name!r}]")
        self.assertEqual(video_templates.DEFAULT_BRAND_NAME, "ISMA TAMIL NEWS")
        self.assertEqual(broadcast_templates.DEFAULT_BRAND_NAME, "ISMA TAMIL NEWS")


if __name__ == "__main__":
    unittest.main()
