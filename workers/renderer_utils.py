"""
Premium broadcast Pillow image & layered video-scene renderer for NewsPilot AI.
Supports English, Tamil, and Hindi with bundled Noto fonts + mixed-script
HarfBuzz/RAQM shaping, safe-area bounding boxes, 6 broadcast templates,
intelligent cover cropping (no stretching), branded motion backdrops,
animated sliding badge layers, and closing CTA cards.
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

from video_templates import (
    CONTENT_WIDTH,
    CONTENT_WIDTH_IG,
    DEFAULT_BRAND_NAME,
    SAFE_MARGIN_LEFT,
    SAFE_MARGIN_RIGHT,
    TARGET_HEIGHT,
    TARGET_WIDTH,
    ZONE_ATTRIBUTION,
    ZONE_BADGE_ROW,
    ZONE_HEADLINE_BODY,
    ZONE_HEADLINE_HOOK,
    ZONE_MEDIA_STAGE,
    ZONE_PROGRESS_BAR,
    ZONE_SUPPORT_BODY,
    ZONE_SUPPORT_HOOK,
    ZONE_TOP_BAR,
    hex_to_rgb,
    localize_category_badge,
    resolve_effective_design,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_ROOT = _REPO_ROOT / "backend"
_BUNDLED_FONTS = _BACKEND_ROOT / "assets" / "fonts"

# Reuse backend's verified HarfBuzz/RAQM multilingual font engine when available
_font_engine = None
if (_BACKEND_ROOT / "apps" / "templates" / "font_engine.py").exists():
    if str(_BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(_BACKEND_ROOT))
    try:
        from apps.templates import font_engine as _font_engine  # type: ignore
    except Exception:
        _font_engine = None

FONT_CANDIDATES = {
    "en": [
        str(_BUNDLED_FONTS / "NotoSans-Bold.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:\\Windows\\Fonts\\segoeuib.ttf",
    ],
    "en_reg": [
        str(_BUNDLED_FONTS / "NotoSans-Regular.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:\\Windows\\Fonts\\segoeui.ttf",
    ],
    "ta": [
        str(_BUNDLED_FONTS / "NotoSansTamil-Bold.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
        "C:\\Windows\\Fonts\\NirmalaB.ttf",
    ],
    "ta_reg": [
        str(_BUNDLED_FONTS / "NotoSansTamil-Regular.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf",
        "C:\\Windows\\Fonts\\Nirmala.ttf",
    ],
    "hi": [
        str(_BUNDLED_FONTS / "NotoSansDevanagari-Bold.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "C:\\Windows\\Fonts\\NirmalaB.ttf",
    ],
    "hi_reg": [
        str(_BUNDLED_FONTS / "NotoSansDevanagari-Regular.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "C:\\Windows\\Fonts\\Nirmala.ttf",
    ],
}


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (9, 13, 22)) -> tuple[int, int, int]:
    return hex_to_rgb(hex_color, fallback)


def _contains_indic(text: str) -> bool:
    return any(0x0900 <= ord(ch) <= 0x097F or 0x0B80 <= ord(ch) <= 0x0BFF for ch in text)


def load_unicode_font(language: str, size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = language if bold else f"{language}_reg"
    paths = FONT_CANDIDATES.get(key, []) + FONT_CANDIDATES.get("en" if bold else "en_reg", [])
    for path in paths:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size, layout_engine=ImageFont.Layout.RAQM)
            except Exception:
                return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _measure_text_width(draw: ImageDraw.ImageDraw, text: str, language: str, size: int, bold: bool) -> float:
    weight = "bold" if bold else "regular"
    if _font_engine is not None and hasattr(_font_engine, "measure_mixed_text"):
        try:
            return float(_font_engine.measure_mixed_text(draw, text, size=size, default_script=language, weight=weight))
        except Exception:
            pass
    font = load_unicode_font(language, size=size, bold=bold)
    bbox = draw.textbbox((0, 0), text, font=font)
    return float(bbox[2] - bbox[0])


def _draw_text(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    *,
    language: str,
    size: int,
    bold: bool,
    fill: tuple[int, int, int, int],
) -> None:
    if not text:
        return
    weight = "bold" if bold else "regular"
    if _font_engine is not None and hasattr(_font_engine, "draw_mixed_text"):
        try:
            if _contains_indic(text) and hasattr(_font_engine, "ensure_renderable"):
                _font_engine.ensure_renderable(text, language=language, weight=weight)
            _font_engine.draw_mixed_text(
                canvas,
                draw,
                xy,
                text,
                size=size,
                fill_rgba=fill,
                default_script=language,
                weight=weight,
            )
            return
        except Exception as exc:
            if _contains_indic(text):
                raise RuntimeError(f"Complex-script font shaping failed for '{language}': {exc}") from exc
    if _contains_indic(text) and not features.check("raqm"):
        raise RuntimeError(
            "Pillow RAQM and HarfBuzz font_engine are both unavailable; refusing to render broken Tamil/Hindi glyphs."
        )
    font = load_unicode_font(language, size=size, bold=bold)
    draw.text(xy, text, font=font, fill=fill)


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, language: str, size: int, bold: bool, max_width: int) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _measure_text_width(draw, candidate, language, size, bold) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _fit_text_block(
    draw: ImageDraw.ImageDraw,
    text: str,
    language: str,
    max_width: int,
    max_height: int,
    start_size: int,
    min_size: int = 24,
    bold: bool = True,
    line_spacing: float = 1.28,
    max_lines: int | None = None,
) -> tuple[int, list[str], int]:
    """Automatically reduce font size until wrapped text fits cleanly inside its safe bounding box."""
    size = max(min_size, start_size)
    while size >= min_size:
        lines = _wrap_lines(draw, text, language, size, bold, max_width)
        line_h = int(round(size * line_spacing))
        fits_height = len(lines) * line_h <= max_height
        fits_lines = max_lines is None or len(lines) <= max_lines
        if fits_height and fits_lines:
            return size, lines, line_h
        size -= 2
    lines = _wrap_lines(draw, text, language, min_size, bold, max_width)
    line_h = int(round(min_size * line_spacing))
    cap = max(1, max_height // max(1, line_h))
    if max_lines is not None:
        cap = min(cap, max_lines)
    if len(lines) > cap:
        kept = lines[:cap]
        kept[-1] = kept[-1].rstrip(".,;: ") + "…"
        return min_size, kept, line_h
    return min_size, lines, line_h


def _cover_crop(img: Image.Image, target_w: int, target_h: int, focus_y: float = 0.38) -> Image.Image:
    """Scale proportionally to fill target frame without stretching; bias slightly upward to preserve faces."""
    src_w, src_h = img.size
    if src_w <= 0 or src_h <= 0:
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    scale = max(target_w / src_w, target_h / src_h)
    new_w, new_h = max(target_w, int(round(src_w * scale))), max(target_h, int(round(src_h * scale)))
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = max(0, (new_w - target_w) // 2)
    max_top = max(0, new_h - target_h)
    top = max(0, min(max_top, int(round(max_top * focus_y))))
    return resized.crop((left, top, left + target_w, top + target_h))


def _paste_rounded_logo(canvas: Image.Image, logo_path: Path, xy: tuple[int, int], size: int) -> bool:
    if not logo_path or not logo_path.exists():
        return False
    try:
        logo = Image.open(logo_path).convert("RGBA")
        logo.thumbnail((size - 8, size - 8), Image.Resampling.LANCZOS)
        plate = Image.new("RGBA", (size + 8, size + 8), (255, 255, 255, 245))
        mask = Image.new("L", (size + 8, size + 8), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size + 7, size + 7], radius=16, fill=255)
        ox = (size + 8 - logo.width) // 2
        oy = (size + 8 - logo.height) // 2
        plate.alpha_composite(logo, (ox, oy))
        canvas.paste(plate, xy, mask)
        return True
    except Exception:
        return False


def _draw_brand_emblem(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    size: int,
    brand_name: str,
    accent: tuple[int, int, int],
    badge_fg: tuple[int, int, int],
) -> None:
    """Draw a crisp geometric broadcast shield/badge logo when no custom logo image is uploaded."""
    x, y = xy
    # Outer glow halo
    glow = Image.new("RGBA", (size + 16, size + 16), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle([4, 4, size + 11, size + 11], radius=max(14, size // 5), fill=accent + (90,))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=4))
    canvas.alpha_composite(glow, (x - 8, y - 8))

    # Crisp filled rounded emblem with inner broadcast stripe
    draw.rounded_rectangle([x, y, x + size, y + size], radius=max(14, size // 5), fill=accent + (255,))
    draw.rounded_rectangle([x + 3, y + 3, x + size - 3, y + size - 3], radius=max(12, size // 5 - 2), outline=(255, 255, 255, 110), width=2)
    # Broadcast signal dot (top-right corner)
    dot_r = max(4, size // 14)
    draw.ellipse([x + size - dot_r * 3, y + dot_r, x + size - dot_r, y + dot_r * 3], fill=badge_fg + (235,))

    words = [w for w in (brand_name or DEFAULT_BRAND_NAME).split() if w]
    if words and len(words[0]) <= 4 and words[0].isupper():
        monogram = words[0][:2] if len(words[0]) > 2 else words[0]
    else:
        monogram = "".join(w[0] for w in words[:2]).upper() or "IN"
    m_size = int(size * 0.40)
    mw = _measure_text_width(draw, monogram, "en", m_size, True)
    _draw_text(
        canvas,
        draw,
        (int(x + (size - mw) / 2), int(y + (size - m_size * 1.18) / 2)),
        monogram,
        language="en",
        size=m_size,
        bold=True,
        fill=badge_fg + (255,),
    )


def _draw_broadcast_backdrop(
    width: int,
    height: int,
    design: dict[str, Any],
    scene_index: int,
) -> Image.Image:
    """
    Create a rich, television-news-inspired motion backdrop (never an empty black frame)
    when no licensed article photograph is available.
    """
    primary = hex_to_rgb(design["primary_color"], (11, 25, 51))
    secondary = hex_to_rgb(design["secondary_color"], (7, 16, 34))
    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    style = design.get("gradient_style", "vertical")

    base = Image.new("RGBA", (width, height), primary + (255,))
    draw = ImageDraw.Draw(base)

    # Smooth multi-stop gradient
    for y in range(height):
        t = y / max(1, height - 1)
        curve = math.pow(t, 1.15)
        r = int(primary[0] * (1 - curve) + secondary[0] * curve)
        g = int(primary[1] * (1 - curve) + secondary[1] * curve)
        b = int(primary[2] * (1 - curve) + secondary[2] * curve)
        draw.line([(0, y), (width, y)], fill=(r, g, b, 255))

    # Soft radial ambient glow shifted subtly per scene so consecutive frames feel alive
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    cx = int(width * (0.28 if scene_index % 2 == 0 else 0.72))
    cy = int(height * 0.28)
    for radius, alpha in ((560, 24), (400, 34), (240, 42)):
        gdraw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=accent + (alpha,))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=60))
    base = Image.alpha_composite(base, glow)

    deco = ImageDraw.Draw(base)
    if style == "diagonal":
        # Urgent broadcast diagonal light beams (Breaking News)
        offset = (scene_index % 3) * 80
        deco.polygon(
            [(width - 280 - offset, 0), (width - 80 - offset, 0), (360 - offset, height), (140 - offset, height)],
            fill=accent + (26,),
        )
        deco.polygon(
            [(width - 40 - offset, 0), (width + 20 - offset, 0), (490 - offset, height), (430 - offset, height)],
            fill=(255, 255, 255, 16),
        )
    elif style == "tech_grid":
        # Crisp subtle technology grid + nodes
        step = 90
        for x in range(0, width, step):
            deco.line([(x, 0), (x, int(height * 0.65))], fill=accent + (22,), width=1)
        for y in range(0, int(height * 0.65), step):
            deco.line([(0, y), (width, y)], fill=accent + (22,), width=1)
        deco.ellipse([width - 260, 220, width + 160, 640], outline=accent + (55,), width=3)
    elif style == "finance":
        # Rising desk hairline chart motif (Business News)
        pts = [(0, 660), (180, 600), (360, 625), (540, 505), (720, 535), (900, 410), (1080, 355)]
        deco.line(pts, fill=accent + (70,), width=4)
        deco.polygon([*pts, (width, 760), (0, 760)], fill=accent + (18,))
        for x in range(90, width, 180):
            deco.line([(x, 220), (x, 760)], fill=(255, 255, 255, 14), width=1)
    elif style == "editorial":
        # Deep royal blue + gold framed editorial arcs (Tamil News)
        deco.rectangle([28, 28, width - 28, height - 28], outline=accent + (60,), width=2)
        deco.arc([-220, 120, 660, 1000], 270, 90, fill=accent + (40,), width=4)
        deco.line([(0, 560), (width, 560)], fill=accent + (38,), width=2)
    else:
        # Clean studio rings & hairline dividers (Modern / Cinematic)
        deco.ellipse([width - 420, 140, width + 180, 740], outline=(255, 255, 255, 24), width=3)
        deco.ellipse([width - 310, 250, width + 70, 630], outline=accent + (44,), width=2)

    return base


def _apply_broadcast_scrims(canvas: Image.Image, primary_rgb: tuple[int, int, int], has_photo: bool) -> Image.Image:
    """Apply smooth top + bottom cinematic dark gradient scrims guaranteeing WCAG AA contrast."""
    w, h = canvas.size
    scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scrim)

    # Top scrim for brand bar + badge readability
    top_end = 360
    for y in range(top_end):
        t = 1.0 - (y / top_end)
        alpha = int(round((215 if has_photo else 120) * (t ** 1.35)))
        sdraw.line([(0, y), (w, y)], fill=primary_rgb + (alpha,))

    # Lower broadcast scrim keeping upper-middle photo bright while making headline/subtitle/lower-third crisp
    lower_start = int(h * (0.28 if has_photo else 0.34))
    for y in range(lower_start, h):
        t = (y - lower_start) / max(1, h - lower_start)
        if has_photo:
            alpha = int(min(242, round(24 + (t ** 1.15) * 224)))
        else:
            alpha = int(min(220, round((t ** 1.3) * 180)))
        sdraw.line([(0, y), (w, y)], fill=primary_rgb + (alpha,))

    return Image.alpha_composite(canvas, scrim)


def _draw_editorial_stage_fallback(
    width: int,
    height: int,
    design: dict[str, Any],
    scene_index: int,
    category_label: str,
    language: str,
    brand_name: str,
) -> Image.Image:
    """
    Create a vibrant, story-framed broadcast graphic plate inside the 952x690 media stage
    when no licensed article photo is available (never an empty black void).
    """
    primary = hex_to_rgb(design["primary_color"], (11, 25, 51))
    secondary = hex_to_rgb(design["secondary_color"], (7, 16, 34))
    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    muted = hex_to_rgb(design["muted_color"], (203, 213, 225))
    style = design.get("gradient_style", "vertical")

    # Slightly lifted studio tone so the media window stands out cleanly from the outer frame
    lift = lambda rgb, amt: tuple(min(255, int(c + (255 - c) * amt)) for c in rgb)
    top_rgb = lift(primary, 0.14)
    bot_rgb = lift(secondary, 0.08)

    img = Image.new("RGBA", (width, height), top_rgb + (255,))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(top_rgb[0] * (1 - t) + bot_rgb[0] * t)
        g = int(top_rgb[1] * (1 - t) + bot_rgb[1] * t)
        b = int(top_rgb[2] * (1 - t) + bot_rgb[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b, 255))

    # Ambient broadcast glow
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    cx = int(width * (0.30 if scene_index % 2 == 0 else 0.70))
    cy = int(height * 0.42)
    for rad, alpha in ((340, 52), (220, 68), (120, 82)):
        gdraw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=accent + (alpha,))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=42))
    img = Image.alpha_composite(img, glow)
    deco = ImageDraw.Draw(img)

    if style == "diagonal":
        deco.polygon([(width - 340, 0), (width - 140, 0), (260, height), (60, height)], fill=accent + (55,))
        deco.polygon([(width - 90, 0), (width - 20, 0), (390, height), (320, height)], fill=(255, 255, 255, 28))
    elif style == "tech_grid":
        for x in range(0, width, 64):
            deco.line([(x, 0), (x, height)], fill=accent + (38,), width=1)
        for y in range(0, height, 64):
            deco.line([(0, y), (width, y)], fill=accent + (38,), width=1)
        deco.ellipse([width // 2 - 190, height // 2 - 190, width // 2 + 190, height // 2 + 190], outline=accent + (95,), width=4)
        deco.ellipse([width // 2 - 120, height // 2 - 120, width // 2 + 120, height // 2 + 120], outline=(255, 255, 255, 55), width=2)
    elif style == "finance":
        pts = [(40, height - 120), (200, height - 210), (340, height - 170), (490, height - 310), (650, height - 260), (800, height - 410), (920, height - 470)]
        deco.polygon([*pts, (920, height), (40, height)], fill=accent + (40,))
        deco.line(pts, fill=accent + (185,), width=6)
        for x, y in pts:
            deco.ellipse([x - 8, y - 8, x + 8, y + 8], fill=(255, 255, 255, 220))
    elif style == "editorial":
        deco.rectangle([28, 28, width - 28, height - 28], outline=accent + (120,), width=3)
        deco.arc([width // 2 - 250, height // 2 - 250, width // 2 + 250, height // 2 + 250], 0, 360, fill=accent + (65,), width=4)
    else:
        for rad, alpha in ((260, 48), (185, 68), (110, 90)):
            deco.ellipse([width // 2 - rad, height // 2 - rad, width // 2 + rad, height // 2 + rad], outline=accent + (alpha,), width=3)

    # Subtle stylized broadcast mark & localized desk kicker centered in frame
    bn = (brand_name or DEFAULT_BRAND_NAME).upper()
    bw = _measure_text_width(deco, bn, "en", 32, True)
    _draw_text(img, deco, (int((width - bw) / 2), height // 2 - 58), bn, language="en", size=32, bold=True, fill=(255, 255, 255, 210))
    deco.rounded_rectangle([width // 2 - 70, height // 2 - 12, width // 2 + 70, height // 2 - 6], radius=3, fill=accent + (240,))
    desk = (category_label or "NEWS DESK").strip()
    dw = _measure_text_width(deco, desk, language, 44, True)
    _draw_text(img, deco, (int(max(40, (width - dw) / 2)), height // 2 + 12), desk, language=language, size=44, bold=True, fill=(255, 255, 255, 245))

    note = "Add licensed photo in Video Studio" if language == "en" else (
        "வீடியோ ஸ்டுடியோவில் உரிமம் பெற்ற புகைப்படம் சேர்க்கலாம்" if language == "ta" else "वीडियो स्टूडियो में लाइसेंसयुक्त फ़ोटो जोड़ें"
    )
    nw = _measure_text_width(deco, note, language, 22, False)
    _draw_text(img, deco, (int(max(24, (width - nw) / 2)), height - 54), note, language=language, size=22, bold=False, fill=muted + (195,))
    return img


def render_media_stage_layer(
    output_path: Path,
    *,
    design: dict[str, Any],
    scene_index: int = 1,
    background_image_path: Path | None = None,
    category_label: str = "",
    language: str = "en",
    oversample: float = 1.08,
) -> tuple[Path, bool, tuple[int, int]]:
    """
    Render the dedicated visual media stage (35.9% of canvas: 952x690), oversampled
    slightly so FFmpeg can apply smooth Ken Burns zoom/pan clipped strictly inside the stage frame!
    Returns (path, used_real_photo, (src_w, src_h)).
    """
    sy0, sy1 = ZONE_MEDIA_STAGE
    stage_w = CONTENT_WIDTH
    stage_h = sy1 - sy0  # 690px
    out_w = max(stage_w, int(round(stage_w * oversample)))
    out_h = max(stage_h, int(round(stage_h * oversample)))

    src_dims = (0, 0)
    used_photo = False
    if background_image_path and background_image_path.exists():
        try:
            with Image.open(background_image_path) as raw:
                src_dims = raw.size
                photo = raw.convert("RGBA")
                stage = _cover_crop(photo, out_w, out_h, focus_y=0.35)
            # Light inner bottom vignette only inside bottom 24% so corner photo credit reads crisply
            vig = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            vdraw = ImageDraw.Draw(vig)
            start_y = int(out_h * 0.72)
            for y in range(start_y, out_h):
                t = (y - start_y) / max(1, out_h - start_y)
                vdraw.line([(0, y), (out_w, y)], fill=(0, 0, 0, int(155 * (t ** 1.2))))
            stage = Image.alpha_composite(stage, vig)
            used_photo = True
        except Exception:
            stage = _draw_editorial_stage_fallback(
                out_w, out_h, design, scene_index, category_label, language, design.get("brand_name") or DEFAULT_BRAND_NAME
            )
    else:
        stage = _draw_editorial_stage_fallback(
            out_w, out_h, design, scene_index, category_label, language, design.get("brand_name") or DEFAULT_BRAND_NAME
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    stage.convert("RGB").save(output_path, format="PNG", optimize=True)
    return output_path, used_photo, src_dims


def render_scene_background(
    output_path: Path,
    *,
    design: dict[str, Any],
    scene_index: int = 1,
    background_image_path: Path | None = None,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> Path:
    """Render full-bleed 1080x1920 broadcast studio frame backdrop (subtle blurred photo aura OR rich studio gradient)."""
    primary_rgb = hex_to_rgb(design["primary_color"], (11, 25, 51))
    base = _draw_broadcast_backdrop(width, height, design, scene_index)

    # When a real photo exists, softly tint the outer studio backdrop with a heavily blurred ambient version
    if background_image_path and background_image_path.exists():
        try:
            with Image.open(background_image_path) as raw:
                aura = _cover_crop(raw.convert("RGBA"), width, height, focus_y=0.4)
            aura = aura.filter(ImageFilter.GaussianBlur(radius=42))
            tint = Image.new("RGBA", (width, height), primary_rgb + (208,))
            base = Image.alpha_composite(aura, tint)
        except Exception:
            pass

    base = _apply_broadcast_scrims(base, primary_rgb, has_photo=False)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(output_path, format="PNG", optimize=True)
    return output_path


def render_scene_badge_layer(
    output_path: Path,
    *,
    badge_text: str,
    date_label: str,
    language: str,
    design: dict[str, Any],
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> Path:
    """Transparent 1080x1920 overlay holding the sliding localized EN/TA/HI category badge & date row."""
    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    badge_fg = hex_to_rgb(design["badge_text_color"], (255, 255, 255))
    muted = hex_to_rgb(design["muted_color"], (203, 213, 225))
    badge_size = int(design.get("badge_font_size", 28))

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    bx = SAFE_MARGIN_LEFT
    by = ZONE_BADGE_ROW[0]
    bh = ZONE_BADGE_ROW[1] - ZONE_BADGE_ROW[0]
    label = localize_category_badge(badge_text, language=language, template_id=design.get("template_id", "modern_news"))

    tw = _measure_text_width(draw, label, language, badge_size, True)
    pad_x = 24
    bw = min(640, int(tw) + pad_x * 2 + 24)

    # Crisp broadcast category pill with live indicator dot
    draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=12, fill=accent + (250,))
    dot_r = 7
    dot_cx = bx + 20
    dot_cy = by + bh // 2
    draw.ellipse([dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r], fill=badge_fg + (255,))
    text_y = by + max(4, (bh - int(badge_size * 1.24)) // 2)
    _draw_text(
        layer,
        draw,
        (dot_cx + 16, text_y),
        label,
        language=language,
        size=badge_size,
        bold=True,
        fill=badge_fg + (255,),
    )

    if date_label:
        date_x = bx + bw + 20
        if date_x < width - SAFE_MARGIN_RIGHT - 120:
            _draw_text(
                layer,
                draw,
                (date_x, by + max(6, (bh - int(25 * 1.18)) // 2)),
                date_label,
                language="en",
                size=25,
                bold=True,
                fill=muted + (245,),
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(output_path, format="PNG")
    return output_path


def render_scene_overlay_layer(
    output_path: Path,
    *,
    headline: str,
    supporting_text: str,
    source_label: str,
    language: str,
    design: dict[str, Any],
    scene_index: int,
    total_scenes: int,
    is_hook: bool = False,
    logo_path: Path | None = None,
    photo_credit: str = "",
    has_media_stage_cutout: bool = False,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> Path:
    """
    Transparent 1080x1920 broadcast overlay layer containing:
      - Prominent channel logo / geometric ISMA NEWS emblem + bold brand header (y=76..176)
      - Accent frame border around the dedicated 952x690 visual media stage (y=268..958)
      - Crisp photo credit pill inside bottom-left of media stage when photo credit exists
      - Tight headline + supporting copy directly beneath media stage (y=986..1278)
      - High-contrast enlarged source attribution bar (y=1592..1686)
      - Progress bar track (y=1712..1722)
    Subtitles render in their own dedicated band (y=1296..1554) via ASS v4+!
    """
    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    badge_fg = hex_to_rgb(design["badge_text_color"], (255, 255, 255))
    text_rgb = hex_to_rgb(design["text_color"], (248, 250, 252))
    muted_rgb = hex_to_rgb(design["muted_color"], (203, 213, 225))
    primary_rgb = hex_to_rgb(design["primary_color"], (11, 25, 51))
    line_mult = float(design.get("line_spacing_mult", 1.24))
    brand_name = (design.get("brand_name") or DEFAULT_BRAND_NAME).strip() or DEFAULT_BRAND_NAME

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    # Top broadcast accent stripe
    draw.rectangle([0, 0, width, 12], fill=accent + (255,))

    # 1. Prominent Channel Brand Header (y=76..176)
    top_y = ZONE_TOP_BAR[0]
    logo_size = 76
    logo_drawn = _paste_rounded_logo(layer, logo_path, (SAFE_MARGIN_LEFT, top_y + 8), logo_size) if logo_path else False
    if not logo_drawn:
        _draw_brand_emblem(layer, draw, (SAFE_MARGIN_LEFT, top_y + 10), logo_size, brand_name, accent, badge_fg)
    name_x = SAFE_MARGIN_LEFT + logo_size + 26

    bn_display = brand_name.upper() if brand_name.isascii() else brand_name
    bn_lang = "en" if bn_display.isascii() else language
    _draw_text(
        layer,
        draw,
        (name_x, top_y + 12),
        bn_display[:22],
        language=bn_lang,
        size=44,
        bold=True,
        fill=text_rgb + (255,),
    )
    sub_tag = design.get("instagram_handle") or "DAILY VERIFIED BROADCAST"
    if sub_tag and not sub_tag.startswith("@") and design.get("instagram_handle"):
        sub_tag = f"@{sub_tag}"
    _draw_text(
        layer,
        draw,
        (name_x, top_y + 64),
        sub_tag[:34],
        language="en",
        size=22,
        bold=False,
        fill=muted_rgb + (235,),
    )

    # Right-aligned LIVE / VERIFIED mini pill in top bar
    pill_label = "LIVE" if design.get("template_id") == "breaking_news" else "HD"
    pw = int(_measure_text_width(draw, pill_label, "en", 20, True)) + 40
    px0 = width - SAFE_MARGIN_RIGHT - pw
    py_mid = top_y + 28
    draw.rounded_rectangle([px0, py_mid, px0 + pw, py_mid + 38], radius=10, fill=primary_rgb + (225,), outline=accent + (180,), width=2)
    draw.ellipse([px0 + 14, py_mid + 13, px0 + 26, py_mid + 25], fill=accent + (255,))
    _draw_text(layer, draw, (px0 + 32, py_mid + 7), pill_label, language="en", size=20, bold=True, fill=text_rgb + (250,))

    # 2. Dedicated Visual Media Stage Frame Border (y=268..958, 952x690)
    sy0, sy1 = ZONE_MEDIA_STAGE
    sx0, sx1 = SAFE_MARGIN_LEFT, width - SAFE_MARGIN_RIGHT
    draw.rounded_rectangle([sx0 - 2, sy0 - 2, sx1 + 2, sy1 + 2], radius=22, outline=accent + (175,), width=4)
    # Crisp bottom accent bar grounding the photo stage into the headline
    draw.rounded_rectangle([sx0, sy1 - 6, sx1, sy1 + 2], radius=3, fill=accent + (255,))
    if photo_credit:
        pc_text = f"Photo: {photo_credit[:36]}"
        pc_w = int(_measure_text_width(draw, pc_text, "en", 20, False)) + 26
        draw.rounded_rectangle([sx0 + 16, sy1 - 52, sx0 + 16 + pc_w, sy1 - 14], radius=8, fill=(0, 0, 0, 175))
        _draw_text(layer, draw, (sx0 + 29, sy1 - 44), pc_text, language="en", size=20, bold=False, fill=(241, 245, 249, 245))

    # Subtle rounded corner masks for crisp studio framing when FFmpeg overlays the photo behind this PNG
    if has_media_stage_cutout:
        corner_mask = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cm_draw = ImageDraw.Draw(corner_mask)
        cm_draw.rectangle([sx0, sy0, sx1, sy1], fill=primary_rgb + (255,))
        cm_draw.rounded_rectangle([sx0, sy0, sx1, sy1], radius=20, fill=(0, 0, 0, 0))
        # Preserve only the corner triangles outside radius=20
        layer = Image.alpha_composite(corner_mask, layer)
        draw = ImageDraw.Draw(layer)

    # 3. Headline & Supporting Text Band (tightly anchored directly beneath media stage!)
    h_zone = ZONE_HEADLINE_HOOK if is_hook else ZONE_HEADLINE_BODY
    s_zone = ZONE_SUPPORT_HOOK if is_hook else ZONE_SUPPORT_BODY
    h_start_size = int(design.get("headline_font_size", 64) if is_hook else design.get("scene_title_font_size", 52))
    s_start_size = int(design.get("supporting_font_size", 34))

    text_x = SAFE_MARGIN_LEFT + 24
    text_max_w = CONTENT_WIDTH - 24

    h_max_h = h_zone[1] - h_zone[0]
    h_size, h_lines, h_step = _fit_text_block(
        draw,
        headline,
        language,
        text_max_w,
        h_max_h,
        start_size=h_start_size,
        min_size=36 if is_hook else 32,
        bold=True,
        line_spacing=line_mult,
        max_lines=3,
    )
    h_total_h = len(h_lines) * h_step
    h_y = h_zone[0]
    draw.rounded_rectangle([SAFE_MARGIN_LEFT, h_y + 4, SAFE_MARGIN_LEFT + 9, h_y + h_total_h], radius=4, fill=accent + (255,))
    cy = h_y
    for line in h_lines:
        _draw_text(layer, draw, (text_x + 2, cy + 3), line, language=language, size=h_size, bold=True, fill=(0, 0, 0, 150))
        _draw_text(layer, draw, (text_x, cy), line, language=language, size=h_size, bold=True, fill=text_rgb + (255,))
        cy += h_step

    if supporting_text and supporting_text.strip():
        sup_top = max(cy + 12, min(s_zone[0], cy + 20))
        sup_max_h = max(44, s_zone[1] - sup_top)
        if sup_max_h >= 40:
            s_size, s_lines, s_step = _fit_text_block(
                draw,
                supporting_text.strip(),
                language,
                CONTENT_WIDTH,
                sup_max_h,
                start_size=s_start_size,
                min_size=24,
                bold=False,
                line_spacing=max(1.22, line_mult - 0.04),
                max_lines=2,
            )
            sy = sup_top
            for line in s_lines:
                _draw_text(layer, draw, (SAFE_MARGIN_LEFT + 1, sy + 2), line, language=language, size=s_size, bold=False, fill=(0, 0, 0, 125))
                _draw_text(layer, draw, (SAFE_MARGIN_LEFT, sy), line, language=language, size=s_size, bold=False, fill=muted_rgb + (248,))
                sy += s_step

    # 4. Enlarged High-Contrast Source Attribution Bar (y=1592..1686, clears IG right rail!)
    attr_y = ZONE_ATTRIBUTION[0]
    attr_h = ZONE_ATTRIBUTION[1] - ZONE_ATTRIBUTION[0]
    draw.rounded_rectangle(
        [SAFE_MARGIN_LEFT, attr_y, SAFE_MARGIN_LEFT + CONTENT_WIDTH_IG, attr_y + attr_h],
        radius=14,
        fill=primary_rgb + (232,),
        outline=accent + (145,),
        width=2,
    )
    draw.rounded_rectangle(
        [SAFE_MARGIN_LEFT, attr_y, SAFE_MARGIN_LEFT + 10, attr_y + attr_h],
        radius=5,
        fill=accent + (255,),
    )
    src_kicker = "SOURCE" if language == "en" else ("ஆதாரம்" if language == "ta" else "स्रोत")
    _draw_text(
        layer,
        draw,
        (SAFE_MARGIN_LEFT + 26, attr_y + 14),
        src_kicker,
        language=language,
        size=21,
        bold=True,
        fill=accent + (255,),
    )
    src_value = (source_label or "Verified News Source").strip()[:42]
    _draw_text(
        layer,
        draw,
        (SAFE_MARGIN_LEFT + 26, attr_y + 44),
        src_value,
        language=language,
        size=28,
        bold=True,
        fill=text_rgb + (255,),
    )
    counter_text = f"{scene_index:02d} / {max(1, total_scenes):02d}"
    cw = _measure_text_width(draw, counter_text, "en", 28, True)
    _draw_text(
        layer,
        draw,
        (int(SAFE_MARGIN_LEFT + CONTENT_WIDTH_IG - cw - 24), attr_y + 30),
        counter_text,
        language="en",
        size=28,
        bold=True,
        fill=accent + (255,),
    )

    # 5. Progress Track (animated fill drawn smoothly by FFmpeg across full Reel duration)
    py0, py1 = ZONE_PROGRESS_BAR
    draw.rounded_rectangle([SAFE_MARGIN_LEFT, py0, width - SAFE_MARGIN_RIGHT, py1], radius=5, fill=(255, 255, 255, 70))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(output_path, format="PNG")
    return output_path


def render_closing_card_layers(
    bg_path: Path,
    overlay_path: Path,
    *,
    language: str,
    design: dict[str, Any],
    sources_text: str,
    logo_path: Path | None = None,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> tuple[Path, Path]:
    """Render a prominent animated broadcast closing card with ISMA NEWS logo, CTA, and sources."""
    render_scene_background(bg_path, design=design, scene_index=9, background_image_path=None, width=width, height=height)

    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    badge_fg = hex_to_rgb(design["badge_text_color"], (255, 255, 255))
    text_rgb = hex_to_rgb(design["text_color"], (248, 250, 252))
    muted_rgb = hex_to_rgb(design["muted_color"], (203, 213, 225))
    brand_name = (design.get("brand_name") or DEFAULT_BRAND_NAME).strip() or DEFAULT_BRAND_NAME
    handle = design.get("instagram_handle") or ""
    if handle and not handle.startswith("@"):
        handle = f"@{handle}"
    cta_text = design.get("closing_cta_text") or "Follow for daily news updates"

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rectangle([0, 0, width, 12], fill=accent + (255,))

    center_x = width // 2
    # Subtle broadcast halo rings behind closing emblem
    for rad, alpha in ((290, 32), (215, 50), (145, 72)):
        draw.ellipse([center_x - rad, 670 - rad, center_x + rad, 670 + rad], outline=accent + (alpha,), width=3)

    y = 588
    if logo_path and logo_path.exists():
        _paste_rounded_logo(layer, logo_path, (center_x - 86, y), 164)
        y += 220
    else:
        _draw_brand_emblem(layer, draw, (center_x - 80, y), 160, brand_name, accent, badge_fg)
        y += 210

    bn_display = brand_name.upper() if brand_name.isascii() else brand_name
    bn_size, bn_lines, bn_step = _fit_text_block(draw, bn_display, "en", CONTENT_WIDTH, 150, start_size=72, min_size=44, bold=True, max_lines=2)
    for line in bn_lines:
        lw = _measure_text_width(draw, line, "en", bn_size, True)
        _draw_text(layer, draw, (int(center_x - lw / 2), y), line, language="en", size=bn_size, bold=True, fill=text_rgb + (255,))
        y += bn_step

    if handle:
        y += 10
        hw = _measure_text_width(draw, handle, "en", 36, True)
        _draw_text(layer, draw, (int(center_x - hw / 2), y), handle, language="en", size=36, bold=True, fill=accent + (255,))
        y += 64

    y += 22
    draw.rounded_rectangle([center_x - 110, y, center_x + 110, y + 6], radius=3, fill=accent + (255,))
    y += 44

    cta_size, cta_lines, cta_step = _fit_text_block(
        draw, cta_text, language, CONTENT_WIDTH - 40, 170, start_size=48, min_size=30, bold=True, line_spacing=1.35, max_lines=2
    )
    for line in cta_lines:
        cw = _measure_text_width(draw, line, language, cta_size, True)
        _draw_text(layer, draw, (int(center_x - cw / 2), y), line, language=language, size=cta_size, bold=True, fill=text_rgb + (255,))
        y += cta_step

    if sources_text:
        s_line = f"Sources: {sources_text[:84]}"
        sw = _measure_text_width(draw, s_line, language, 28, False)
        _draw_text(layer, draw, (int(max(SAFE_MARGIN_LEFT, center_x - sw / 2)), 1598), s_line, language=language, size=28, bold=False, fill=muted_rgb + (245,))

    py0, py1 = ZONE_PROGRESS_BAR
    draw.rounded_rectangle([SAFE_MARGIN_LEFT, py0, width - SAFE_MARGIN_RIGHT, py1], radius=5, fill=accent + (255,))

    overlay_path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(overlay_path, format="PNG")
    return bg_path, overlay_path


def render_news_graphic(
    output_path: Path,
    *,
    width: int = 1080,
    height: int = 1350,
    headline: str,
    summary: str,
    category: str,
    date_label: str,
    source_label: str,
    brand_name: str,
    language: str = "en",
    headline_number: int | None = None,
    brand_primary: str = "#090D16",
    brand_accent: str = "#3B82F6",
    background_image_path: Path | None = None,
    logo_path: Path | None = None,
    is_illustrative: bool = False,
) -> Path:
    """Backwards-compatible branded Instagram card renderer used by workers/image_worker.py."""
    design = resolve_effective_design(
        "modern_news",
        {"primary_color": brand_primary, "accent_color": brand_accent, "brand_name": brand_name},
        {"brand_name": brand_name},
        language=language,
    )
    primary_rgb = hex_to_rgb(design["primary_color"], (9, 13, 22))
    accent_rgb = hex_to_rgb(design["accent_color"], (59, 130, 246))

    if background_image_path and background_image_path.exists():
        bg_img = Image.open(background_image_path).convert("RGBA")
        base = _cover_crop(bg_img, width, height, focus_y=0.38)
        base = _apply_broadcast_scrims(base, primary_rgb, has_photo=True)
    else:
        base = _draw_broadcast_backdrop(width, height, design, headline_number or 1)
        base = _apply_broadcast_scrims(base, primary_rgb, has_photo=False)

    draw = ImageDraw.Draw(base)
    margin = 76
    max_text_w = width - (margin * 2)
    kicker_y = 84
    if logo_path and logo_path.exists():
        _paste_rounded_logo(base, logo_path, (margin, kicker_y - 10), 64)
        margin_k = margin + 84
    else:
        margin_k = margin

    draw.rectangle([margin_k, kicker_y + 52, margin_k + 120, kicker_y + 60], fill=accent_rgb + (255,))
    num_prefix = f"{headline_number:02d}  ·  " if headline_number else ""
    _draw_text(
        base,
        draw,
        (margin_k, kicker_y),
        f"{num_prefix}{category.upper()}  ·  {date_label}",
        language=language,
        size=28,
        bold=True,
        fill=(148, 163, 184, 255),
    )

    is_tall = height >= 1900
    headline_top = int(height * (0.34 if is_tall else 0.28))
    headline_max_h = int(height * (0.24 if is_tall else 0.27))
    h_size, h_lines, h_step = _fit_text_block(
        draw, headline, language, max_text_w, headline_max_h, start_size=68 if is_tall else 64, min_size=36, bold=True, line_spacing=1.28
    )
    y = headline_top
    for line in h_lines:
        _draw_text(base, draw, (margin, y), line, language=language, size=h_size, bold=True, fill=(248, 250, 252, 255))
        y += h_step

    y += 32
    summary_max_h = max(160, height - y - (360 if is_tall else 190))
    s_size, s_lines, s_step = _fit_text_block(
        draw, summary, language, max_text_w, summary_max_h, start_size=36, min_size=24, bold=False, line_spacing=1.38
    )
    for line in s_lines:
        _draw_text(base, draw, (margin, y), line, language=language, size=s_size, bold=False, fill=(203, 213, 225, 255))
        y += s_step

    footer_y = height - 128
    draw.line([(margin, footer_y - 24), (width - margin, footer_y - 24)], fill=(148, 163, 184, 90), width=2)
    label_suffix = " (Editorial card)" if is_illustrative else ""
    _draw_text(base, draw, (margin, footer_y), f"Source: {source_label}{label_suffix}", language=language, size=24, bold=False, fill=(148, 163, 184, 255))
    bw = _measure_text_width(draw, brand_name, "en", 26, True)
    _draw_text(base, draw, (int(width - margin - bw), footer_y), brand_name, language="en", size=26, bold=True, fill=accent_rgb + (255,))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(output_path, format="PNG", optimize=True)
    return output_path
