"""
Pillow Unicode image & video-scene card renderer for NewsPilot AI workers.
Supports English, Tamil, and Hindi with bundled Noto fonts + mixed-script
complex shaping (reusing backend/apps/templates/font_engine.py when available),
automatic font-size reduction, overflow-safe wrapping, licensed background imagery,
brand colors, optional logo, and source attribution.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, features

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
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) != 6:
        return fallback
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return fallback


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
    words = text.split()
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
) -> tuple[int, list[str], int]:
    """Automatically reduce font size until wrapped text fits within (max_width, max_height)."""
    size = start_size
    while size >= min_size:
        lines = _wrap_lines(draw, text, language, size, bold, max_width)
        line_h = int(size * line_spacing)
        if len(lines) * line_h <= max_height:
            return size, lines, line_h
        size -= 4
    lines = _wrap_lines(draw, text, language, min_size, bold, max_width)
    line_h = int(min_size * line_spacing)
    max_lines = max(1, max_height // line_h)
    return min_size, lines[:max_lines], line_h


def _cover_crop(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w, new_h = int(src_w * scale), int(src_h * scale)
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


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
    """Render a branded Instagram news card (1080x1350, 1080x1080, or 1080x1920) to PNG."""
    primary_rgb = _hex_to_rgb(brand_primary, (9, 13, 22))
    accent_rgb = _hex_to_rgb(brand_accent, (59, 130, 246))

    base = Image.new("RGBA", (width, height), primary_rgb + (255,))
    if background_image_path and background_image_path.exists():
        bg_img = Image.open(background_image_path).convert("RGBA")
        bg_cropped = _cover_crop(bg_img, width, height)
        base.paste(bg_cropped, (0, 0))
        scrim = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        scrim_draw = ImageDraw.Draw(scrim)
        for y in range(height):
            ratio = y / max(1, height - 1)
            alpha = int(min(238, 95 + (ratio ** 1.35) * 165))
            scrim_draw.line([(0, y), (width, y)], fill=primary_rgb + (alpha,))
        base = Image.alpha_composite(base, scrim)
    else:
        # Crisp multi-tone editorial vertical gradient background when no licensed photo is provided
        grad = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(grad)
        deep_rgb = (max(0, primary_rgb[0] - 4), max(0, primary_rgb[1] - 4), min(255, primary_rgb[2] + 18))
        for y in range(height):
            t = y / max(1, height - 1)
            r = int(primary_rgb[0] * (1 - t) + deep_rgb[0] * t)
            g = int(primary_rgb[1] * (1 - t) + deep_rgb[1] * t)
            b = int(primary_rgb[2] * (1 - t) + deep_rgb[2] * t)
            gdraw.line([(0, y), (width, y)], fill=(r, g, b, 255))
        base = Image.alpha_composite(base, grad)
        deco = ImageDraw.Draw(base)
        deco.rectangle([0, 0, width, 14], fill=accent_rgb + (255,))
        deco.rectangle([0, height - 380, width, height], fill=(15, 22, 36, 170))
        deco.line([(76, height - 200), (width - 76, height - 200)], fill=(148, 163, 184, 65), width=2)

    draw = ImageDraw.Draw(base)
    margin = 76
    max_text_w = width - (margin * 2)

    # Top header area
    kicker_y = 92 if height >= 1900 else 84
    if logo_path and logo_path.exists():
        try:
            logo = Image.open(logo_path).convert("RGBA")
            logo.thumbnail((88, 88), Image.Resampling.LANCZOS)
            base.alpha_composite(logo, (margin, kicker_y - 10))
        except Exception:
            pass

    draw.rectangle([margin, kicker_y + 52, margin + 120, kicker_y + 60], fill=accent_rgb + (255,))
    num_prefix = f"{headline_number:02d}  ·  " if headline_number else ""
    kicker_text = f"{num_prefix}{category.upper()}  ·  {date_label}"
    _draw_text(
        base,
        draw,
        (margin, kicker_y),
        kicker_text,
        language=language,
        size=28,
        bold=True,
        fill=(148, 163, 184, 255),
    )

    # Headline & Summary region positioned cleanly above subtitle safe area (bottom ~280px)
    is_tall = height >= 1900
    headline_top = int(height * (0.34 if is_tall else 0.28))
    headline_max_h = int(height * (0.24 if is_tall else 0.27))
    h_start = 68 if is_tall else 64
    h_size, h_lines, h_step = _fit_text_block(
        draw, headline, language, max_text_w, headline_max_h, start_size=h_start, min_size=36, bold=True, line_spacing=1.28
    )
    y = headline_top
    for line in h_lines:
        _draw_text(
            base,
            draw,
            (margin, y),
            line,
            language=language,
            size=h_size,
            bold=True,
            fill=(248, 250, 252, 255),
        )
        y += h_step

    y += 32
    bottom_safe = 360 if is_tall else 190
    summary_max_h = max(160, height - y - bottom_safe)
    s_size, s_lines, s_step = _fit_text_block(
        draw, summary, language, max_text_w, summary_max_h, start_size=36, min_size=24, bold=False, line_spacing=1.38
    )
    for line in s_lines:
        _draw_text(
            base,
            draw,
            (margin, y),
            line,
            language=language,
            size=s_size,
            bold=False,
            fill=(203, 213, 225, 255),
        )
        y += s_step

    # Footer attribution bar
    footer_y = height - 128
    draw.line([(margin, footer_y - 24), (width - margin, footer_y - 24)], fill=(148, 163, 184, 90), width=2)
    label_suffix = " (Editorial card)" if is_illustrative else ""
    _draw_text(
        base,
        draw,
        (margin, footer_y),
        f"Source: {source_label}{label_suffix}",
        language=language,
        size=24,
        bold=False,
        fill=(148, 163, 184, 255),
    )
    bw = _measure_text_width(draw, brand_name, "en", 26, True)
    _draw_text(
        base,
        draw,
        (int(width - margin - bw), footer_y),
        brand_name,
        language="en",
        size=26,
        bold=True,
        fill=accent_rgb + (255,),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(output_path, format="PNG", optimize=True)
    return output_path
