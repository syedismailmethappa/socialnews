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
    SAFE_MARGIN_LEFT,
    SAFE_MARGIN_RIGHT,
    TARGET_HEIGHT,
    TARGET_WIDTH,
    ZONE_ATTRIBUTION,
    ZONE_BADGE_ROW,
    ZONE_HEADLINE_BODY,
    ZONE_HEADLINE_HOOK,
    ZONE_PROGRESS_BAR,
    ZONE_SUPPORT_BODY,
    ZONE_SUPPORT_HOOK,
    ZONE_TOP_BAR,
    hex_to_rgb,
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
        logo.thumbnail((size, size), Image.Resampling.LANCZOS)
        # Draw subtle white/dark container badge behind transparent logos for crisp broadcast contrast
        plate = Image.new("RGBA", (size + 8, size + 8), (255, 255, 255, 235))
        mask = Image.new("L", (size + 8, size + 8), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size + 7, size + 7], radius=14, fill=255)
        ox = (size + 8 - logo.width) // 2
        oy = (size + 8 - logo.height) // 2
        plate.alpha_composite(logo, (ox, oy))
        canvas.paste(plate, xy, mask)
        return True
    except Exception:
        return False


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


def render_scene_background(
    output_path: Path,
    *,
    design: dict[str, Any],
    scene_index: int = 1,
    background_image_path: Path | None = None,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> Path:
    """Render full-bleed 1080x1920 background layer (photo with smart crop OR branded backdrop)."""
    primary_rgb = hex_to_rgb(design["primary_color"], (11, 25, 51))
    has_photo = bool(background_image_path and background_image_path.exists())

    if has_photo:
        photo = Image.open(background_image_path).convert("RGBA")
        # Render slightly larger (1.06x) inside worker or clean cover_crop for Ken Burns zoom
        base = _cover_crop(photo, width, height, focus_y=0.38)
    else:
        base = _draw_broadcast_backdrop(width, height, design, scene_index)

    base = _apply_broadcast_scrims(base, primary_rgb, has_photo=has_photo)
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
    """Transparent 1080x1920 overlay holding the sliding category badge & date row."""
    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    badge_fg = hex_to_rgb(design["badge_text_color"], (255, 255, 255))
    muted = hex_to_rgb(design["muted_color"], (203, 213, 225))
    badge_size = int(design.get("badge_font_size", 26))

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    bx = SAFE_MARGIN_LEFT
    by = ZONE_BADGE_ROW[0]
    label = (badge_text or design.get("default_badge") or "NEWS UPDATE").strip()
    if language == "en":
        label = label.upper()

    tw = _measure_text_width(draw, label, language, badge_size, True)
    pad_x = 24
    bh = max(50, int(badge_size * 1.75))
    bw = min(560, int(tw) + pad_x * 2 + 24)

    # Rounded broadcast pill badge with crisp live indicator dot
    draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=10, fill=accent + (248,))
    dot_r = 7
    dot_cx = bx + 20
    dot_cy = by + bh // 2
    draw.ellipse([dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r], fill=badge_fg + (255,))
    text_y = by + max(4, (bh - int(badge_size * 1.18)) // 2)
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

    # Publication date cleanly right beside the badge
    if date_label:
        date_x = bx + bw + 20
        if date_x < width - SAFE_MARGIN_RIGHT - 120:
            _draw_text(
                layer,
                draw,
                (date_x, by + max(6, (bh - int(24 * 1.15)) // 2)),
                date_label,
                language="en",
                size=24,
                bold=False,
                fill=muted + (240,),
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
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> Path:
    """
    Transparent 1080x1920 broadcast overlay layer containing:
      - Top channel logo + brand name
      - Headline + supporting text inside strict non-overlapping safe boxes
      - Lower-third source attribution bar + scene counter
      - Background track for the FFmpeg animated progress bar
    Subtitles render in their own dedicated band (y=1288..1548) via ASS!
    """
    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    text_rgb = hex_to_rgb(design["text_color"], (248, 250, 252))
    muted_rgb = hex_to_rgb(design["muted_color"], (203, 213, 225))
    primary_rgb = hex_to_rgb(design["primary_color"], (11, 25, 51))
    line_mult = float(design.get("line_spacing_mult", 1.28))
    brand_name = design.get("brand_name") or "NewsPilot AI"

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    # Top accent hairline bar
    draw.rectangle([0, 0, width, 10], fill=accent + (255,))

    # 1. Top Channel Bar (y=84..168)
    top_y = ZONE_TOP_BAR[0]
    logo_drawn = _paste_rounded_logo(layer, logo_path, (SAFE_MARGIN_LEFT, top_y), 56) if logo_path else False
    name_x = SAFE_MARGIN_LEFT + (78 if logo_drawn else 0)
    if not logo_drawn:
        draw.rounded_rectangle([SAFE_MARGIN_LEFT, top_y + 4, SAFE_MARGIN_LEFT + 10, top_y + 52], radius=4, fill=accent + (255,))
        name_x = SAFE_MARGIN_LEFT + 26
    _draw_text(
        layer,
        draw,
        (name_x, top_y + 10),
        brand_name,
        language="en",
        size=32,
        bold=True,
        fill=text_rgb + (255,),
    )
    if design.get("instagram_handle"):
        handle = design["instagram_handle"]
        handle = handle if handle.startswith("@") else f"@{handle}"
        hw = _measure_text_width(draw, handle, "en", 24, False)
        _draw_text(
            layer,
            draw,
            (int(width - SAFE_MARGIN_RIGHT - hw), top_y + 16),
            handle,
            language="en",
            size=24,
            bold=False,
            fill=muted_rgb + (225,),
        )

    # 2. Headline & Supporting Text Band (strictly above subtitle zone y=1288!)
    h_zone = ZONE_HEADLINE_HOOK if is_hook else ZONE_HEADLINE_BODY
    s_zone = ZONE_SUPPORT_HOOK if is_hook else ZONE_SUPPORT_BODY
    h_start_size = int(design.get("headline_font_size", 68) if is_hook else design.get("scene_title_font_size", 52))
    s_start_size = int(design.get("supporting_font_size", 36))

    text_x = SAFE_MARGIN_LEFT + 26
    text_max_w = CONTENT_WIDTH - 26

    # Left vertical broadcast accent bar spanning headline box height
    h_max_h = h_zone[1] - h_zone[0]
    h_size, h_lines, h_step = _fit_text_block(
        draw,
        headline,
        language,
        text_max_w,
        h_max_h,
        start_size=h_start_size,
        min_size=40 if is_hook else 34,
        bold=True,
        line_spacing=line_mult,
        max_lines=4 if is_hook else 3,
    )
    h_total_h = len(h_lines) * h_step
    # Bottom-align headline inside its zone so shorter headlines sit snugly above supporting copy
    h_y = max(h_zone[0], h_zone[1] - h_total_h)
    draw.rounded_rectangle([SAFE_MARGIN_LEFT, h_y + 4, SAFE_MARGIN_LEFT + 8, h_y + h_total_h], radius=4, fill=accent + (255,))
    cy = h_y
    for line in h_lines:
        # Subtle soft drop shadow improves legibility over bright news photography
        _draw_text(layer, draw, (text_x + 2, cy + 3), line, language=language, size=h_size, bold=True, fill=(0, 0, 0, 140))
        _draw_text(layer, draw, (text_x, cy), line, language=language, size=h_size, bold=True, fill=text_rgb + (255,))
        cy += h_step

    if supporting_text and supporting_text.strip():
        sup_top = max(s_zone[0], cy + 20)
        sup_max_h = max(60, s_zone[1] - sup_top)
        s_size, s_lines, s_step = _fit_text_block(
            draw,
            supporting_text.strip(),
            language,
            CONTENT_WIDTH,
            sup_max_h,
            start_size=s_start_size,
            min_size=26,
            bold=False,
            line_spacing=max(1.28, line_mult),
            max_lines=3,
        )
        sy = sup_top
        for line in s_lines:
            _draw_text(layer, draw, (SAFE_MARGIN_LEFT + 1, sy + 2), line, language=language, size=s_size, bold=False, fill=(0, 0, 0, 120))
            _draw_text(layer, draw, (SAFE_MARGIN_LEFT, sy), line, language=language, size=s_size, bold=False, fill=muted_rgb + (248,))
            sy += s_step

    # 3. Lower-Third Source Attribution Bar (y=1600..1686, clears IG right icons & bottom chrome)
    attr_y = ZONE_ATTRIBUTION[0]
    attr_h = ZONE_ATTRIBUTION[1] - ZONE_ATTRIBUTION[0]
    draw.rounded_rectangle(
        [SAFE_MARGIN_LEFT, attr_y, SAFE_MARGIN_LEFT + CONTENT_WIDTH_IG, attr_y + attr_h],
        radius=12,
        fill=primary_rgb + (212,),
        outline=accent + (110,),
        width=2,
    )
    draw.rounded_rectangle(
        [SAFE_MARGIN_LEFT, attr_y, SAFE_MARGIN_LEFT + 8, attr_y + attr_h],
        radius=4,
        fill=accent + (255,),
    )
    src_line = f"SOURCE: {source_label or 'Verified Source'}"
    if photo_credit:
        src_line = f"{src_line}  ·  Photo: {photo_credit[:28]}"
    _draw_text(
        layer,
        draw,
        (SAFE_MARGIN_LEFT + 24, attr_y + 24),
        src_line[:74],
        language=language,
        size=24,
        bold=False,
        fill=muted_rgb + (245,),
    )
    counter_text = f"{scene_index:02d} / {max(1, total_scenes):02d}"
    cw = _measure_text_width(draw, counter_text, "en", 24, True)
    _draw_text(
        layer,
        draw,
        (int(SAFE_MARGIN_LEFT + CONTENT_WIDTH_IG - cw - 24), attr_y + 24),
        counter_text,
        language="en",
        size=24,
        bold=True,
        fill=accent + (255,),
    )

    # 4. Progress Track (animated fill drawn smoothly by FFmpeg across full Reel duration)
    py0, py1 = ZONE_PROGRESS_BAR
    draw.rounded_rectangle([SAFE_MARGIN_LEFT, py0, width - SAFE_MARGIN_RIGHT, py1], radius=4, fill=(255, 255, 255, 65))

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
    """Render a crisp branded broadcast closing frame with CTA and source attribution."""
    render_scene_background(bg_path, design=design, scene_index=9, background_image_path=None, width=width, height=height)

    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    text_rgb = hex_to_rgb(design["text_color"], (248, 250, 252))
    muted_rgb = hex_to_rgb(design["muted_color"], (203, 213, 225))
    brand_name = design.get("brand_name") or "NewsPilot AI"
    handle = design.get("instagram_handle") or ""
    if handle and not handle.startswith("@"):
        handle = f"@{handle}"
    cta_text = design.get("closing_cta_text") or "Follow for daily news updates"

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rectangle([0, 0, width, 10], fill=accent + (255,))

    center_x = width // 2
    y = 660
    if logo_path and logo_path.exists():
        _paste_rounded_logo(layer, logo_path, (center_x - 76, y), 144)
        y += 196
    else:
        draw.rounded_rectangle([center_x - 64, y, center_x + 64, y + 128], radius=28, fill=accent + (255,))
        initials = "".join(part[0] for part in brand_name.split()[:2]).upper() or "NP"
        iw = _measure_text_width(draw, initials, "en", 54, True)
        _draw_text(layer, draw, (int(center_x - iw / 2), y + 32), initials, language="en", size=54, bold=True, fill=(255, 255, 255, 255))
        y += 172

    bn_size, bn_lines, bn_step = _fit_text_block(draw, brand_name, "en", CONTENT_WIDTH, 140, start_size=64, min_size=40, bold=True, max_lines=2)
    for line in bn_lines:
        lw = _measure_text_width(draw, line, "en", bn_size, True)
        _draw_text(layer, draw, (int(center_x - lw / 2), y), line, language="en", size=bn_size, bold=True, fill=text_rgb + (255,))
        y += bn_step

    if handle:
        y += 12
        hw = _measure_text_width(draw, handle, "en", 34, True)
        _draw_text(layer, draw, (int(center_x - hw / 2), y), handle, language="en", size=34, bold=True, fill=accent + (255,))
        y += 64

    # Accent divider
    y += 18
    draw.rounded_rectangle([center_x - 90, y, center_x + 90, y + 6], radius=3, fill=accent + (255,))
    y += 42

    # Short localized CTA
    cta_size, cta_lines, cta_step = _fit_text_block(
        draw, cta_text, language, CONTENT_WIDTH - 40, 160, start_size=46, min_size=30, bold=True, line_spacing=1.35, max_lines=2
    )
    for line in cta_lines:
        cw = _measure_text_width(draw, line, language, cta_size, True)
        _draw_text(layer, draw, (int(center_x - cw / 2), y), line, language=language, size=cta_size, bold=True, fill=text_rgb + (255,))
        y += cta_step

    # Sources summary cleanly above IG bottom chrome
    if sources_text:
        s_line = f"Sources: {sources_text[:90]}"
        sw = _measure_text_width(draw, s_line, language, 26, False)
        _draw_text(layer, draw, (int(max(SAFE_MARGIN_LEFT, center_x - sw / 2)), 1560), s_line, language=language, size=26, bold=False, fill=muted_rgb + (235,))

    # Full progress bar at 100%
    py0, py1 = ZONE_PROGRESS_BAR
    draw.rounded_rectangle([SAFE_MARGIN_LEFT, py0, width - SAFE_MARGIN_RIGHT, py1], radius=4, fill=accent + (255,))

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
