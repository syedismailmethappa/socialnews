"""
Cross-platform multilingual font engine for NewsPilot AI.
- Resolves bundled Noto Sans / Noto Sans Tamil / Noto Sans Devanagari TTFs relative to backend/.
- Segments mixed-script text (e.g. English + Tamil, English + Hindi) into script-accurate runs.
- Verifies actual TTF cmap glyph coverage so missing-glyph boxes (tofu) are never emitted silently.
- Supports complex-script shaping via Pillow RAQM (HarfBuzz/FriBidi) when available, with a
  pure-wheel uharfbuzz + freetype-py shaping fallback (works cleanly on Windows 11 & Linux).
"""
from __future__ import annotations

import logging
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, features

logger = logging.getLogger(__name__)

# Resolve backend/assets/fonts relative to this file (backend/apps/templates/font_engine.py)
BACKEND_DIR = Path(__file__).resolve().parents[2]
BUNDLED_FONTS_DIR = BACKEND_DIR / "assets" / "fonts"

FONT_FILES: dict[str, dict[str, str]] = {
    "en": {
        "regular": "NotoSans-Regular.ttf",
        "bold": "NotoSans-Bold.ttf",
    },
    "ta": {
        "regular": "NotoSansTamil-Regular.ttf",
        "bold": "NotoSansTamil-Bold.ttf",
    },
    "hi": {
        "regular": "NotoSansDevanagari-Regular.ttf",
        "bold": "NotoSansDevanagari-Bold.ttf",
    },
}

# System fallbacks used ONLY if a bundled font file is missing on disk
SYSTEM_FALLBACKS: dict[str, dict[str, list[str]]] = {
    "en": {
        "regular": [
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:\\Windows\\Fonts\\segoeui.ttf",
        ],
        "bold": [
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:\\Windows\\Fonts\\segoeuib.ttf",
        ],
    },
    "ta": {
        "regular": [
            "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf",
            "C:\\Windows\\Fonts\\Nirmala.ttf",
        ],
        "bold": [
            "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
            "C:\\Windows\\Fonts\\NirmalaB.ttf",
        ],
    },
    "hi": {
        "regular": [
            "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
            "C:\\Windows\\Fonts\\Nirmala.ttf",
        ],
        "bold": [
            "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
            "C:\\Windows\\Fonts\\NirmalaB.ttf",
        ],
    },
}


class FontRenderingError(RuntimeError):
    """Raised when required Unicode fonts, glyphs, or complex-script shaping are unavailable."""


@dataclass(frozen=True)
class TextRun:
    text: str
    script: str  # "en" | "ta" | "hi"


_UNEXPECTED_INDIC_SCRIPTS: tuple[tuple[str, int, int], ...] = (
    ("Bengali", 0x0980, 0x09FF),
    ("Gurmukhi", 0x0A00, 0x0A7F),
    ("Gujarati", 0x0A80, 0x0AFF),
    ("Oriya", 0x0B00, 0x0B7F),
    ("Telugu", 0x0C00, 0x0C7F),
    ("Kannada", 0x0C80, 0x0CFF),
    ("Malayalam", 0x0D00, 0x0D7F),
    ("Sinhala", 0x0D80, 0x0DFF),
)


def detect_unexpected_script(text: str, expected_language: str = "ta") -> list[str]:
    """Return human-readable entries for unsupported Indic scripts (e.g., Bengali inside Tamil content)."""
    if (expected_language or "en").strip().lower() not in {"ta", "hi", "en"}:
        return []
    hits: list[str] = []
    seen: set[str] = set()
    for ch in text or "":
        cp = ord(ch)
        for name, start, end in _UNEXPECTED_INDIC_SCRIPTS:
            if start <= cp <= end:
                token = f"{ch} ({name} U+{cp:04X})"
                if token not in seen:
                    seen.add(token)
                    hits.append(token)
                break
        if (expected_language or "").strip().lower() == "ta" and (0x0900 <= cp <= 0x097F):
            token = f"{ch} (Devanagari U+{cp:04X})"
            if token not in seen:
                seen.add(token)
                hits.append(token)
    return hits


def _char_script(ch: str) -> str | None:
    cp = ord(ch)
    if 0x0B80 <= cp <= 0x0BFF:
        return "ta"
    if 0x0900 <= cp <= 0x097F or 0xA8E0 <= cp <= 0xA8FF:
        return "hi"
    if ch.isspace() or ch in ".,;:!?'\"()[]{}-–—/|·•+%@#&*_=<>\\":
        return None
    return "en"


def contains_complex_script(text: str) -> bool:
    """Return True if text contains Tamil, Devanagari, or other Indic characters requiring HarfBuzz shaping."""
    for ch in text or "":
        cp = ord(ch)
        if 0x0900 <= cp <= 0x0DFF:
            return True
    return False


def segment_script_runs(text: str, default_script: str = "en") -> list[TextRun]:
    """
    Split text into contiguous script runs so mixed strings like 'AI மற்றும் தமிழ்நாடு'
    or 'Source: BBC தமிழ்' render every glyph using the proper script font.
    Neutral spaces/punctuation inherit the surrounding script run.
    """
    if not text:
        return []
    base = default_script if default_script in {"en", "ta", "hi"} else "en"
    runs: list[TextRun] = []
    buf: list[str] = []
    current_script = base

    # Determine initial strong script if text starts with neutral chars
    for ch in text:
        sc = _char_script(ch)
        if sc is not None:
            current_script = sc
            break

    for ch in text:
        sc = _char_script(ch)
        if sc is None:
            buf.append(ch)
            continue
        if sc != current_script:
            if buf:
                runs.append(TextRun(text="".join(buf), script=current_script))
                buf = []
            current_script = sc
        buf.append(ch)

    if buf:
        runs.append(TextRun(text="".join(buf), script=current_script))
    return runs


@lru_cache(maxsize=16)
def resolve_font_path(script: str, weight: str = "regular") -> Path:
    """Resolve bundled font file path relative to backend/assets/fonts/."""
    sc = script if script in FONT_FILES else "en"
    wt = "bold" if weight == "bold" else "regular"
    bundled = BUNDLED_FONTS_DIR / FONT_FILES[sc][wt]
    if bundled.is_file():
        return bundled
    for fallback in SYSTEM_FALLBACKS.get(sc, {}).get(wt, []):
        fp = Path(fallback)
        if fp.is_file():
            logger.warning("Bundled font %s missing; using system fallback %s", bundled.name, fp)
            return fp
    raise FontRenderingError(
        f"Required font file missing for script='{sc}' weight='{wt}'. "
        f"Expected bundled font at: {bundled}"
    )


@lru_cache(maxsize=16)
def _load_ttf_cmap_codepoints(font_path_str: str) -> frozenset[int]:
    """Parse TrueType cmap table directly to inspect exact Unicode glyph coverage."""
    data = Path(font_path_str).read_bytes()
    if len(data) < 12:
        return frozenset()
    _, num_tables = struct.unpack(">IH", data[:6])
    cmap_off = None
    for i in range(num_tables):
        base = 12 + i * 16
        if base + 16 > len(data):
            break
        tag, _, off, _ = struct.unpack(">4sIII", data[base:base + 16])
        if tag == b"cmap":
            cmap_off = off
            break
    if cmap_off is None or cmap_off + 4 > len(data):
        return frozenset()

    _, num_sub = struct.unpack(">HH", data[cmap_off:cmap_off + 4])
    cps: set[int] = set()
    for i in range(num_sub):
        entry = cmap_off + 4 + i * 8
        if entry + 8 > len(data):
            break
        plat, _, soff = struct.unpack(">HHI", data[entry:entry + 8])
        st = cmap_off + soff
        if st + 2 > len(data):
            continue
        fmt = struct.unpack(">H", data[st:st + 2])[0]
        if fmt == 4 and plat in (0, 3):
            seg_count = struct.unpack(">H", data[st + 6:st + 8])[0] // 2
            end_codes = struct.unpack(f">{seg_count}H", data[st + 14:st + 14 + seg_count * 2])
            start_off = st + 16 + seg_count * 2
            start_codes = struct.unpack(f">{seg_count}H", data[start_off:start_off + seg_count * 2])
            delta_off = start_off + seg_count * 2
            id_deltas = struct.unpack(f">{seg_count}h", data[delta_off:delta_off + seg_count * 2])
            range_off = delta_off + seg_count * 2
            id_ranges = struct.unpack(f">{seg_count}H", data[range_off:range_off + seg_count * 2])
            for idx in range(seg_count):
                s, e, d, ro = start_codes[idx], end_codes[idx], id_deltas[idx], id_ranges[idx]
                if s == 0xFFFF:
                    continue
                for cp in range(s, e + 1):
                    if ro == 0:
                        gid = (cp + d) & 0xFFFF
                    else:
                        addr = range_off + idx * 2 + ro + (cp - s) * 2
                        if addr + 2 > len(data):
                            continue
                        gid = struct.unpack(">H", data[addr:addr + 2])[0]
                        if gid != 0:
                            gid = (gid + d) & 0xFFFF
                    if gid != 0:
                        cps.add(cp)
        elif fmt == 12 and plat in (0, 3):
            n_groups = struct.unpack(">I", data[st + 12:st + 16])[0]
            for g in range(n_groups):
                g_off = st + 16 + g * 12
                if g_off + 12 > len(data):
                    break
                s, e, _ = struct.unpack(">III", data[g_off:g_off + 12])
                cps.update(range(s, e + 1))
    return frozenset(cps)


def has_pillow_raqm() -> bool:
    try:
        return bool(features.check("raqm"))
    except Exception:
        return False


def has_uharfbuzz_renderer() -> bool:
    try:
        import freetype  # noqa: F401
        import uharfbuzz  # noqa: F401

        return True
    except Exception:
        return False


def detect_shaping_engine() -> str:
    """Return 'raqm', 'uharfbuzz', or 'none'."""
    if has_pillow_raqm():
        return "raqm"
    if has_uharfbuzz_renderer():
        return "uharfbuzz"
    return "none"


def get_font_diagnostics() -> dict[str, Any]:
    """Return complete font and shaping engine diagnostics for API/health checks."""
    files: dict[str, dict[str, Any]] = {}
    all_bundled_ok = True
    for script, weights in FONT_FILES.items():
        files[script] = {}
        for weight, fname in weights.items():
            path = BUNDLED_FONTS_DIR / fname
            exists = path.is_file()
            glyph_count = len(_load_ttf_cmap_codepoints(str(path))) if exists else 0
            if not exists or glyph_count == 0:
                all_bundled_ok = False
            files[script][weight] = {
                "filename": fname,
                "bundled": exists,
                "path": str(path),
                "glyph_count": glyph_count,
            }
    shaping_engine = detect_shaping_engine()
    return {
        "fonts_dir": str(BUNDLED_FONTS_DIR),
        "all_bundled_fonts_present": all_bundled_ok,
        "pillow_raqm_available": has_pillow_raqm(),
        "uharfbuzz_available": has_uharfbuzz_renderer(),
        "active_shaping_engine": shaping_engine,
        "complex_scripts_ready": all_bundled_ok and shaping_engine != "none",
        "files": files,
    }


def verify_text_glyph_coverage(text: str, default_script: str = "en", weight: str = "regular") -> list[str]:
    """Verify every non-whitespace character has a real glyph in its script font. Returns missing chars."""
    if not text:
        return []
    missing: list[str] = []
    seen: set[str] = set()
    for run in segment_script_runs(text, default_script=default_script):
        font_path = resolve_font_path(run.script, weight=weight)
        cmap = _load_ttf_cmap_codepoints(str(font_path))
        fallback_cmap = _load_ttf_cmap_codepoints(str(resolve_font_path("en", weight=weight)))
        for ch in run.text:
            if ch.isspace() or ch in seen or ch == "…":
                continue
            cp = ord(ch)
            # Ignore zero-width formatting marks like ZWNJ/ZWJ
            if cp in (0x200B, 0x200C, 0x200D, 0xFEFF):
                continue
            if cp not in cmap and cp not in fallback_cmap:
                seen.add(ch)
                missing.append(f"{ch} (U+{cp:04X})")
    return missing


def ensure_renderable(text: str, language: str = "en", weight: str = "regular") -> str:
    """
    Validate shaping engine availability and glyph coverage before drawing.
    Returns the active shaping engine ('raqm', 'uharfbuzz', or 'basic_latin').
    Raises FontRenderingError instead of silently emitting broken glyphs or boxes.
    """
    needs_shaping = contains_complex_script(text) or language in {"ta", "hi"}
    if contains_complex_script(text):
        engine = detect_shaping_engine()
        if engine == "none":
            raise FontRenderingError(
                "Tamil/Hindi complex-script shaping is unavailable in this Python environment "
                "(Pillow RAQM is disabled and uharfbuzz/freetype-py are not installed). "
                "On Windows 11 run: pip install uharfbuzz freetype-py  |  "
                "On Linux/Render install: libraqm0 libharfbuzz0b libfribidi0."
            )
    else:
        engine = detect_shaping_engine() if needs_shaping else "basic_latin"

    unexpected = detect_unexpected_script(text, expected_language=language)
    if unexpected:
        raise FontRenderingError(
            f"Unexpected non-'{language}' script characters detected: {', '.join(unexpected[:8])}"
        )

    missing = verify_text_glyph_coverage(text, default_script=language, weight=weight)
    if missing:
        raise FontRenderingError(
            f"Bundled fonts are missing glyphs for characters: {', '.join(missing[:8])}"
        )
    return engine


@lru_cache(maxsize=64)
def _get_pil_font(font_path_str: str, size: int, use_raqm: bool) -> ImageFont.FreeTypeFont:
    if use_raqm:
        layout_engine = getattr(getattr(ImageFont, "Layout", None), "RAQM", None)
        if layout_engine is not None:
            return ImageFont.truetype(font_path_str, size=size, layout_engine=layout_engine)
    return ImageFont.truetype(font_path_str, size=size)


@lru_cache(maxsize=16)
def _read_font_bytes(font_path_str: str) -> bytes:
    return Path(font_path_str).read_bytes()


def _measure_uharfbuzz_run(font_path_str: str, text: str, size: int) -> tuple[int, int, int]:
    """Return (advance_width_px, ascent_px, descent_px) using HarfBuzz + FreeType."""
    import freetype
    import uharfbuzz as hb

    font_bytes = _read_font_bytes(font_path_str)
    face = hb.Face(font_bytes)
    hb_font = hb.Font(face)
    upem = face.upem or 1000
    scale = size / upem

    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hb_font, buf)
    positions = buf.glyph_positions
    total_w = sum(pos.x_advance for pos in positions) * scale

    ft_face = freetype.Face(font_path_str)
    ft_face.set_pixel_sizes(0, size)
    ascent = int(ft_face.size.ascender >> 6)
    descent = int(abs(ft_face.size.descender) >> 6)
    return int(round(total_w)), ascent, descent


def _draw_uharfbuzz_run(
    canvas: Image.Image,
    xy: tuple[int, int],
    font_path_str: str,
    text: str,
    size: int,
    fill_rgba: tuple[int, int, int, int],
    baseline_offset: int,
) -> int:
    """Shape a Unicode run via HarfBuzz and rasterize glyphs via FreeType onto RGBA canvas."""
    import freetype
    import uharfbuzz as hb

    font_bytes = _read_font_bytes(font_path_str)
    face = hb.Face(font_bytes)
    hb_font = hb.Font(face)
    upem = face.upem or 1000
    scale = size / upem

    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hb_font, buf)
    infos = buf.glyph_infos
    positions = buf.glyph_positions

    ft_face = freetype.Face(font_path_str)
    ft_face.set_pixel_sizes(0, size)

    pen_x = float(xy[0])
    base_y = float(xy[1] + baseline_offset)
    r, g, b, a = fill_rgba

    for info, pos in zip(infos, positions):
        ft_face.load_glyph(info.codepoint, freetype.FT_LOAD_RENDER)
        bitmap = ft_face.glyph.bitmap
        bw, bh = bitmap.width, bitmap.rows
        if bw > 0 and bh > 0:
            glyph_alpha = Image.frombytes("L", (bw, bh), bytes(bitmap.buffer))
            if a < 255:
                glyph_alpha = glyph_alpha.point(lambda p: int(p * (a / 255.0)))
            color_patch = Image.new("RGBA", (bw, bh), (r, g, b, 255))
            gx = int(round(pen_x + pos.x_offset * scale + ft_face.glyph.bitmap_left))
            gy = int(round(base_y - pos.y_offset * scale - ft_face.glyph.bitmap_top))
            canvas.paste(color_patch, (gx, gy), glyph_alpha)
        pen_x += pos.x_advance * scale

    return int(round(pen_x - xy[0]))


def measure_mixed_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    size: int,
    default_script: str = "en",
    weight: str = "regular",
) -> int:
    """Measure pixel width of a single line across mixed English/Tamil/Hindi runs."""
    if not text:
        return 0
    runs = segment_script_runs(text, default_script=default_script)
    use_raqm = has_pillow_raqm()
    use_hb = not use_raqm and has_uharfbuzz_renderer()
    total = 0
    for run in runs:
        font_path = resolve_font_path(run.script, weight=weight)
        if run.script in {"ta", "hi"} and use_hb:
            w, _, _ = _measure_uharfbuzz_run(str(font_path), run.text, size)
            total += w
        else:
            font = _get_pil_font(str(font_path), size, use_raqm=use_raqm)
            try:
                total += int(round(draw.textlength(run.text, font=font)))
            except Exception:
                bbox = draw.textbbox((0, 0), run.text, font=font)
                total += int(bbox[2] - bbox[0])
    return total


def draw_mixed_text(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    size: int,
    fill_rgba: tuple[int, int, int, int],
    default_script: str = "en",
    weight: str = "regular",
) -> int:
    """Draw a single line across mixed English/Tamil/Hindi runs using HarfBuzz shaping."""
    if not text:
        return 0
    runs = segment_script_runs(text, default_script=default_script)
    use_raqm = has_pillow_raqm()
    use_hb = not use_raqm and has_uharfbuzz_renderer()
    x, y = int(xy[0]), int(xy[1])

    # Baseline anchor keeps Latin, Tamil, and Devanagari optically aligned on one line
    ref_path = resolve_font_path(default_script, weight=weight)
    ref_font = _get_pil_font(str(ref_path), size, use_raqm=use_raqm)
    try:
        ref_ascent, _ = ref_font.getmetrics()
    except Exception:
        ref_ascent = int(size * 0.85)
    baseline_y = y + ref_ascent

    cursor_x = x
    for run in runs:
        font_path = resolve_font_path(run.script, weight=weight)
        if run.script in {"ta", "hi"} and use_hb:
            adv = _draw_uharfbuzz_run(
                canvas=image,
                xy=(cursor_x, y),
                font_path_str=str(font_path),
                text=run.text,
                size=size,
                fill_rgba=fill_rgba,
                baseline_offset=ref_ascent,
            )
            cursor_x += adv
        else:
            font = _get_pil_font(str(font_path), size, use_raqm=use_raqm)
            draw.text((cursor_x, baseline_y), run.text, font=font, fill=fill_rgba, anchor="ls")
            try:
                cursor_x += int(round(draw.textlength(run.text, font=font)))
            except Exception:
                bbox = draw.textbbox((0, 0), run.text, font=font)
                cursor_x += int(bbox[2] - bbox[0])
    return cursor_x - x
