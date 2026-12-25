"""
Pillow Unicode image & video-scene card renderer for NewsPilot AI workers.
Supports English, Tamil, and Hindi with Raqm/HarfBuzz complex shaping,
automatic font-size reduction, overflow-safe wrapping, licensed background imagery,
brand colors, optional logo, and source attribution.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

_BUNDLED_FONTS = Path(__file__).resolve().parents[1] / "backend" / "assets" / "fonts"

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


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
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
    line_spacing: float = 1.26,
) -> tuple[Any, list[str], int]:
    """Automatically reduce font size until wrapped text fits within (max_width, max_height)."""
    size = start_size
    while size >= min_size:
        font = load_unicode_font(language, size=size, bold=bold)
        lines = _wrap_lines(draw, text, font, max_width)
        line_h = int(size * line_spacing)
        if len(lines) * line_h <= max_height:
            return font, lines, line_h
        size -= 4
    font = load_unicode_font(language, size=min_size, bold=bold)
    lines = _wrap_lines(draw, text, font, max_width)
    line_h = int(min_size * line_spacing)
    max_lines = max(1, max_height // line_h)
    return font, lines[:max_lines], line_h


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
        # Dark gradient scrim ensuring WCAG AA readability over photography
        scrim = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        scrim_draw = ImageDraw.Draw(scrim)
        for y in range(height):
            ratio = y / max(1, height - 1)
            alpha = int(min(235, 90 + (ratio ** 1.4) * 165))
            scrim_draw.line([(0, y), (width, y)], fill=primary_rgb + (alpha,))
        base = Image.alpha_composite(base, scrim)
    else:
        # Subtle branded geometric background when no licensed news image is available
        deco = ImageDraw.Draw(base)
        deco.rectangle([0, height - 420, width, height], fill=(15, 22, 36, 255))
        deco.line([(48, 48), (width - 48, 48)], fill=(31, 42, 64, 255), width=2)
        deco.rectangle([0, 0, width, 10], fill=accent_rgb + (255,))

    draw = ImageDraw.Draw(base)
    margin = 76
    max_text_w = width - (margin * 2)

    # Top header area
    kicker_y = 84
    if logo_path and logo_path.exists():
        try:
            logo = Image.open(logo_path).convert("RGBA")
            logo.thumbnail((88, 88), Image.Resampling.LANCZOS)
            base.alpha_composite(logo, (margin, kicker_y - 10))
        except Exception:
            pass

    draw.rectangle([margin, kicker_y + 52, margin + 104, kicker_y + 60], fill=accent_rgb + (255,))
    num_prefix = f"{headline_number:02d}  ·  " if headline_number else ""
    kicker_font = load_unicode_font(language, 28, bold=True)
    draw.text(
        (margin, kicker_y),
        f"{num_prefix}{category.upper()}  ·  {date_label}",
        font=kicker_font,
        fill=(148, 163, 184, 255),
    )

    # Headline & Summary region positioned cleanly in lower-mid frame
    is_tall = height >= 1900
    headline_top = int(height * (0.48 if is_tall else 0.30))
    headline_max_h = int(height * 0.25)
    h_font, h_lines, h_step = _fit_text_block(
        draw, headline, language, max_text_w, headline_max_h, start_size=64 if width >= 1080 else 54, min_size=36, bold=True
    )
    y = headline_top
    for line in h_lines:
        draw.text((margin, y), line, font=h_font, fill=(248, 250, 252, 255))
        y += h_step

    y += 28
    summary_max_h = max(140, height - y - 190)
    s_font, s_lines, s_step = _fit_text_block(
        draw, summary, language, max_text_w, summary_max_h, start_size=34, min_size=24, bold=False, line_spacing=1.35
    )
    for line in s_lines:
        draw.text((margin, y), line, font=s_font, fill=(203, 213, 225, 255))
        y += s_step

    # Footer attribution bar
    footer_y = height - 128
    draw.line([(margin, footer_y - 24), (width - margin, footer_y - 24)], fill=(148, 163, 184, 90), width=2)
    meta_font = load_unicode_font(language, 24, bold=False)
    label_suffix = " (Illustrative visual)" if is_illustrative else ""
    draw.text((margin, footer_y), f"Source: {source_label}{label_suffix}", font=meta_font, fill=(148, 163, 184, 255))
    brand_font = load_unicode_font("en", 26, bold=True)
    bbox = draw.textbbox((0, 0), brand_name, font=brand_font)
    draw.text((width - margin - (bbox[2] - bbox[0]), footer_y), brand_name, font=brand_font, fill=accent_rgb + (255,))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(output_path, format="PNG", optimize=True)
    return output_path
