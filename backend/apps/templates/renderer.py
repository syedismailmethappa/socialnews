"""
Server-side Pillow image template renderer (Agent 5).
Supports Instagram square (1080x1080), portrait (1080x1350), and Story/Reel (1080x1920),
with verified Noto Sans Tamil / Devanagari Unicode font paths and Raqm/HarfBuzz shaping.
"""
from __future__ import annotations

import io
import os
from typing import Any
from PIL import Image, ImageDraw, ImageFont

FORMAT_DIMENSIONS = {
    "1080x1080": (1080, 1080),
    "1080x1350": (1080, 1350),
    "1080x1920": (1080, 1920),
}

FONT_PATHS = {
    "en": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf",
    ],
    "ta": [
        "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
        "C:\\Windows\\Fonts\\NirmalaB.ttf",
    ],
    "hi": [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "C:\\Windows\\Fonts\\NirmalaB.ttf",
    ],
}


def _load_font(language: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = FONT_PATHS.get(language, FONT_PATHS["en"]) + FONT_PATHS["en"]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size, layout_engine=ImageFont.Layout.RAQM)
            except Exception:
                return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
            if len(lines) >= max_lines - 1:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines


def render_template_png(format_key: str, context: dict[str, Any], language: str = "en", brand_accent: str = "#3B82F6") -> bytes:
    """Render a branded news graphic to PNG bytes without requiring a browser."""
    width, height = FORMAT_DIMENSIONS.get(format_key, (1080, 1350))
    image = Image.new("RGBA", (width, height), (9, 13, 22, 255))
    draw = ImageDraw.Draw(image)

    draw.rectangle([48, 48, width - 48, height - 48], outline=(31, 42, 64, 255), width=2)
    accent_rgb = tuple(int(brand_accent.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    draw.rectangle([84, 88, 220, 96], fill=accent_rgb + (255,))

    kicker_font = _load_font(language, 30)
    headline_font = _load_font(language, 64 if format_key != "1080x1080" else 56)
    body_font = _load_font(language, 34)
    meta_font = _load_font(language, 26)

    category = str(context.get("category", "Daily News")).upper()
    date_str = str(context.get("date", ""))
    headline = str(context.get("headline", "Headline"))
    summary = str(context.get("summary", ""))
    source = str(context.get("source", ""))
    brand = str(context.get("brand_name", "NewsPilot AI"))

    draw.text((84, 120), f"{category}  ·  {date_str}", font=kicker_font, fill=(148, 163, 184, 255))

    max_text_width = width - 168
    headline_lines = _wrap_text(draw, headline, headline_font, max_text_width, max_lines=4)
    y = 220
    for line in headline_lines:
        draw.text((84, y), line, font=headline_font, fill=(241, 245, 249, 255))
        y += 82

    y += 40
    summary_lines = _wrap_text(draw, summary, body_font, max_text_width, max_lines=5)
    for line in summary_lines:
        draw.text((84, y), line, font=body_font, fill=(203, 213, 225, 255))
        y += 48

    draw.line([(84, height - 150), (width - 84, height - 150)], fill=(31, 42, 64, 255), width=2)
    draw.text((84, height - 122), f"Source: {source}", font=meta_font, fill=(148, 163, 184, 255))
    draw.text((width - 340, height - 122), brand, font=meta_font, fill=accent_rgb + (255,))

    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
