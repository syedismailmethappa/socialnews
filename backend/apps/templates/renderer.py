"""
Server-side Pillow image template renderer for NewsPilot AI.
Supports 1080x1350 (default Instagram portrait), 1080x1080, and 1080x1920,
all 10 named news layout variants, Unicode shaping for English/Tamil/Hindi
(Raqm/HarfBuzz when available), automatic font fitting with overflow detection,
safe margins, brand kit colors, and SSRF-safe optional brand logo rendering.
"""
from __future__ import annotations

import io
import logging
import os
from typing import Any
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

FORMAT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "1080x1080": (1080, 1080),
    "1080x1350": (1080, 1350),
    "1080x1920": (1080, 1920),
}

FONT_PATHS: dict[str, dict[str, list[str]]] = {
    "en": {
        "bold": [
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "C:\\Windows\\Fonts\\segoeuib.ttf",
            "C:\\Windows\\Fonts\\arialbd.ttf",
        ],
        "regular": [
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "C:\\Windows\\Fonts\\segoeui.ttf",
            "C:\\Windows\\Fonts\\arial.ttf",
        ],
    },
    "ta": {
        "bold": [
            "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
            "/usr/share/fonts/truetype/lohit-tamil/Lohit-Tamil.ttf",
            "C:\\Windows\\Fonts\\NirmalaB.ttf",
            "C:\\Windows\\Fonts\\latha.ttf",
        ],
        "regular": [
            "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf",
            "/usr/share/fonts/truetype/lohit-tamil/Lohit-Tamil.ttf",
            "C:\\Windows\\Fonts\\Nirmala.ttf",
            "C:\\Windows\\Fonts\\latha.ttf",
        ],
    },
    "hi": {
        "bold": [
            "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
            "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
            "C:\\Windows\\Fonts\\NirmalaB.ttf",
            "C:\\Windows\\Fonts\\mangalb.ttf",
        ],
        "regular": [
            "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
            "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
            "C:\\Windows\\Fonts\\Nirmala.ttf",
            "C:\\Windows\\Fonts\\mangal.ttf",
        ],
    },
}


def _hex_to_rgb(value: str | None, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if not value or not isinstance(value, str):
        return fallback
    cleaned = value.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        return fallback
    try:
        return tuple(int(cleaned[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return fallback


def _rgba(rgb: tuple[int, int, int], alpha: int = 255) -> tuple[int, int, int, int]:
    return (rgb[0], rgb[1], rgb[2], alpha)


def _is_light(rgb: tuple[int, int, int]) -> bool:
    luminance = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    return luminance > 165


def _load_font(language: str, size: int, weight: str = "bold") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    lang_map = FONT_PATHS.get(language, FONT_PATHS["en"])
    fallback_list = FONT_PATHS["en"].get(weight, FONT_PATHS["en"]["bold"])
    candidates = lang_map.get(weight, []) + fallback_list
    for path in candidates:
        if os.path.exists(path):
            try:
                layout_engine = getattr(getattr(ImageFont, "Layout", None), "RAQM", None)
                if layout_engine is not None:
                    return ImageFont.truetype(path, size=size, layout_engine=layout_engine)
                return ImageFont.truetype(path, size=size)
            except Exception:
                try:
                    return ImageFont.truetype(path, size=size)
                except Exception:
                    continue
    return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0])


def _wrap_all_lines(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    paragraphs = [p.strip() for p in (text or "").splitlines() if p.strip()]
    if not paragraphs:
        return []
    lines: list[str] = []
    for para in paragraphs:
        words = para.split()
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if _text_width(draw, candidate, font) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                # Break unusually long unbroken tokens (URLs or long compound words)
                if _text_width(draw, word, font) > max_width:
                    chunk = ""
                    for ch in word:
                        if _text_width(draw, chunk + ch, font) <= max_width:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    current = chunk
                else:
                    current = word
        if current:
            lines.append(current)
    return lines


def _fit_text_block(
    draw: ImageDraw.ImageDraw,
    text: str,
    language: str,
    weight: str,
    max_width: int,
    max_height: int,
    start_size: int,
    min_size: int,
    line_height_ratio: float = 1.28,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, list[str], int, int, bool]:
    """
    Automatically reduce font size until text fits within max_width × max_height.
    Returns (font, lines, line_height_px, final_font_size, overflow_detected).
    """
    cleaned = " ".join((text or "").split())
    if not cleaned:
        font = _load_font(language, start_size, weight=weight)
        return font, [], int(start_size * line_height_ratio), start_size, False

    step = 2
    for size in range(start_size, min_size - 1, -step):
        font = _load_font(language, size, weight=weight)
        lines = _wrap_all_lines(draw, cleaned, font, max_width)
        line_h = max(int(size * line_height_ratio), size + 6)
        total_h = len(lines) * line_h
        if total_h <= max_height:
            return font, lines, line_h, size, False

    # Still overflowing at minimum font size — clamp cleanly with ellipsis
    font = _load_font(language, min_size, weight=weight)
    lines = _wrap_all_lines(draw, cleaned, font, max_width)
    line_h = max(int(min_size * line_height_ratio), min_size + 6)
    max_lines = max(1, max_height // line_h)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1].rstrip(" .…")
        while last and _text_width(draw, last + "…", font) > max_width:
            last = last[:-1].rstrip()
        lines[-1] = f"{last}…" if last else "…"
    return font, lines, line_h, min_size, True


def _fetch_logo_image(logo_url: str | None, max_size: tuple[int, int] = (140, 64)) -> Image.Image | None:
    """Safely download workspace brand logo via SSRF-protected helper. Never downloads publisher article photos."""
    if not logo_url or not logo_url.startswith("https://"):
        return None
    try:
        from apps.core.security import safe_http_get

        resp = safe_http_get(logo_url, timeout=5, max_bytes=2 * 1024 * 1024)
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if not content_type.startswith("image/"):
            return None
        img = Image.open(io.BytesIO(resp.content)).convert("RGBA")
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        return img
    except Exception as exc:
        logger.debug("Skipping remote brand logo render (%s): %s", logo_url, exc)
        return None


def _draw_background_and_chrome(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    variant: str,
    width: int,
    height: int,
    bg_rgb: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
    secondary_rgb: tuple[int, int, int],
    light_mode: bool,
    margin: int,
) -> None:
    border_color = _rgba((203, 213, 225) if light_mode else (31, 42, 64), 255)
    subtle_grid = _rgba((15, 23, 42) if light_mode else (148, 163, 184), 24 if not light_mode else 18)

    if variant == "breaking":
        # Alert top band + subtle crimson glow bar
        draw.rectangle([0, 0, width, 24], fill=_rgba(accent_rgb))
        draw.rectangle([0, 24, width, 30], fill=_rgba(secondary_rgb))
        draw.rectangle([margin - 24, margin - 12, width - margin + 24, height - margin + 12], outline=_rgba(accent_rgb, 110), width=2)
        draw.rectangle([0, height - 18, width, height], fill=_rgba(accent_rgb))

    elif variant == "india":
        # Subtle saffron / white / green top editorial rule
        third = width // 3
        draw.rectangle([0, 0, third, 18], fill=(249, 115, 22, 255))
        draw.rectangle([third, 0, third * 2, 18], fill=(248, 250, 252, 255))
        draw.rectangle([third * 2, 0, width, 18], fill=(22, 163, 74, 255))
        draw.rectangle([margin - 24, 52, width - margin + 24, height - 52], outline=border_color, width=2)

    elif variant == "tamil_nadu":
        # Strong emerald-teal left editorial spine
        draw.rectangle([0, 0, 22, height], fill=_rgba(accent_rgb))
        draw.rectangle([22, 0, 30, height], fill=_rgba(secondary_rgb))
        draw.rectangle([margin, 56, width - margin, height - 56], outline=_rgba(accent_rgb, 90), width=2)

    elif variant == "world":
        # Subtle latitude/longitude grid in background
        for x in range(120, width, 160):
            draw.line([(x, 0), (x, height)], fill=subtle_grid, width=1)
        for y in range(120, height, 160):
            draw.line([(0, y), (width, y)], fill=subtle_grid, width=1)
        draw.rectangle([0, 0, width, 16], fill=_rgba(accent_rgb))
        draw.rectangle([margin - 20, 56, width - margin + 20, height - 56], outline=_rgba(accent_rgb, 80), width=2)

    elif variant == "technology":
        # Geometric corner brackets & subtle tech grid
        for y in range(0, height, 90):
            draw.line([(0, y), (width, y)], fill=subtle_grid, width=1)
        draw.rectangle([0, 0, width, 12], fill=_rgba(accent_rgb))
        # Top-right accent corner block
        draw.rectangle([width - 170, 0, width, 12], fill=_rgba(secondary_rgb))
        c_len = 56
        ox, oy = 48, 48
        for (x1, y1, x2, y2, x3, y3) in [
            (ox, oy + c_len, ox, oy, ox + c_len, oy),
            (width - ox - c_len, oy, width - ox, oy, width - ox, oy + c_len),
            (ox, height - oy - c_len, ox, height - oy, ox + c_len, height - oy),
            (width - ox - c_len, height - oy, width - ox, height - oy, width - ox, height - oy - c_len),
        ]:
            draw.line([(x1, y1), (x2, y2), (x3, y3)], fill=_rgba(accent_rgb, 210), width=4)

    elif variant == "business":
        # Clean light masthead rule
        draw.rectangle([0, 0, width, 20], fill=_rgba(accent_rgb))
        draw.line([(margin, 152), (width - margin, 152)], fill=_rgba(secondary_rgb, 220), width=4)
        draw.line([(margin, 162), (width - margin, 162)], fill=_rgba(accent_rgb, 90), width=2)

    elif variant == "sports":
        # Bold diagonal stripe energy motif in top-right corner
        draw.polygon([(width - 360, 0), (width, 0), (width, 280), (width - 120, 280)], fill=_rgba(accent_rgb, 230))
        draw.polygon([(width - 420, 0), (width - 375, 0), (width - 135, 280), (width - 180, 280)], fill=_rgba(secondary_rgb, 220))
        draw.rectangle([0, 0, 20, height], fill=_rgba(accent_rgb))

    elif variant == "science":
        # Subtle orbital arcs
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        odraw.ellipse([width - 520, -260, width + 260, 520], outline=_rgba(accent_rgb, 75), width=3)
        odraw.ellipse([width - 410, -150, width + 150, 410], outline=_rgba(secondary_rgb, 55), width=2)
        odraw.ellipse([-260, height - 420, 320, height + 160], outline=_rgba(accent_rgb, 45), width=2)
        image.alpha_composite(overlay)
        draw.rectangle([0, 0, width, 12], fill=_rgba(accent_rgb))

    elif variant == "minimal_editorial":
        # Print magazine inset frame
        draw.rectangle([40, 40, width - 40, height - 40], outline=_rgba((15, 23, 42), 230), width=3)
        draw.rectangle([50, 50, width - 50, height - 50], outline=_rgba((148, 163, 184), 160), width=1)

    else:
        # Daily News Brief (default)
        draw.rectangle([0, 0, width, 14], fill=_rgba(accent_rgb))
        draw.rectangle([48, 48, width - 48, height - 48], outline=border_color, width=2)
        draw.rectangle([margin, 96, margin + 124, 104], fill=_rgba(accent_rgb))


def render_news_graphic(
    format_key: str,
    context: dict[str, Any],
    language: str = "en",
    brand_accent: str = "#3B82F6",
    canvas_json: dict[str, Any] | None = None,
    brand_kit: dict[str, Any] | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """
    Render a branded news graphic to PNG bytes and return (png_bytes, metadata).
    Metadata includes actual width/height, layout_variant, font sizes used, and overflow flags.
    """
    cfg = canvas_json or {}
    bk = brand_kit or {}

    width, height = FORMAT_DIMENSIONS.get(format_key, (1080, 1350))
    margin = int(cfg.get("safeMargin") or 72)
    margin = max(48, min(112, margin))

    variant = str(cfg.get("layoutVariant") or "daily_brief")
    bg_hex = str(cfg.get("bgColor") or "#0F1624")
    accent_hex = str(cfg.get("accentColor") or brand_accent or bk.get("accent_color") or "#3B82F6")
    secondary_hex = str(cfg.get("secondaryColor") or bk.get("secondary_color") or accent_hex)

    bg_rgb = _hex_to_rgb(bg_hex, (15, 22, 36))
    accent_rgb = _hex_to_rgb(accent_hex, (59, 130, 246))
    secondary_rgb = _hex_to_rgb(secondary_hex, accent_rgb)
    light_mode = _is_light(bg_rgb)

    default_text_rgb = (15, 23, 42) if light_mode else (248, 250, 252)
    default_muted_rgb = (71, 85, 105) if light_mode else (148, 163, 184)
    text_rgb = _hex_to_rgb(cfg.get("textColor"), default_text_rgb)
    muted_rgb = _hex_to_rgb(cfg.get("mutedColor"), default_muted_rgb)
    summary_rgb = (51, 65, 85) if light_mode else (203, 213, 225)
    divider_rgb = (203, 213, 225) if light_mode else (39, 51, 74)

    image = Image.new("RGBA", (width, height), _rgba(bg_rgb))
    draw = ImageDraw.Draw(image)

    _draw_background_and_chrome(
        image=image,
        draw=draw,
        variant=variant,
        width=width,
        height=height,
        bg_rgb=bg_rgb,
        accent_rgb=accent_rgb,
        secondary_rgb=secondary_rgb,
        light_mode=light_mode,
        margin=margin,
    )

    content_left = margin + (12 if variant in {"tamil_nadu", "sports"} else 0)
    content_right = width - margin
    content_width = content_right - content_left

    badge_text = str(context.get("badge") or cfg.get("badgeText") or context.get("category") or "DAILY NEWS").upper().strip()
    kicker_text = str(context.get("kicker") or cfg.get("kickerText") or "").upper().strip()
    date_str = str(context.get("date") or "").strip()
    headline = str(context.get("headline") or "").strip()
    summary = str(context.get("summary") or "").strip()
    source = str(context.get("source") or "").strip()
    brand_name = str(context.get("brand_name") or bk.get("brand_name") or "NewsPilot AI").strip()
    logo_url = str(context.get("logo_url") or bk.get("logo_url") or cfg.get("brandLogoUrl") or "").strip()
    show_logo = bool(cfg.get("showLogo", True))
    show_date = bool(cfg.get("showDate", True))
    show_source = bool(cfg.get("showSource", True))

    # Top bar: Category badge + Date
    top_y = 84 if variant != "daily_brief" else 128
    badge_font = _load_font(language, 24, weight="bold")
    badge_w = _text_width(draw, badge_text, badge_font)
    badge_pad_x, badge_pad_y = 20, 10
    badge_h = 46
    badge_fill = accent_rgb
    badge_text_color = (255, 255, 255) if not _is_light(badge_fill) else (15, 23, 42)
    draw.rounded_rectangle(
        [content_left, top_y, content_left + badge_w + badge_pad_x * 2, top_y + badge_h],
        radius=8,
        fill=_rgba(badge_fill),
    )
    draw.text((content_left + badge_pad_x, top_y + badge_pad_y), badge_text, font=badge_font, fill=_rgba(badge_text_color))

    # Optional brand logo at top-right if configured
    logo_rendered = False
    if show_logo and logo_url:
        logo_img = _fetch_logo_image(logo_url, max_size=(150, 56))
        if logo_img is not None:
            lx = content_right - logo_img.width
            ly = top_y + max(0, (badge_h - logo_img.height) // 2)
            image.alpha_composite(logo_img, (lx, ly))
            logo_rendered = True

    if show_date and date_str:
        date_font = _load_font(language, 24, weight="regular")
        date_x = content_left + badge_w + badge_pad_x * 2 + 20
        if not logo_rendered:
            dw = _text_width(draw, date_str, date_font)
            if content_right - dw > date_x:
                date_x = content_right - dw
        draw.text((date_x, top_y + 10), date_str, font=date_font, fill=_rgba(muted_rgb))

    # Kicker
    cursor_y = top_y + badge_h + (56 if variant == "business" else 42)
    if kicker_text:
        kicker_font = _load_font(language, 24, weight="bold")
        draw.text((content_left, cursor_y), kicker_text, font=kicker_font, fill=_rgba(accent_rgb))
        cursor_y += 42

    # Compute dynamic safe area for headline & summary above footer
    footer_top_y = height - 156
    available_body_height = max(280, footer_top_y - cursor_y - 40)
    headline_budget_h = int(available_body_height * 0.50)
    summary_budget_h = int(available_body_height * 0.42)

    base_headline_size = int(cfg.get("headlineFontSize") or (56 if format_key == "1080x1080" else 62))
    base_summary_size = int(cfg.get("summaryFontSize") or 32)
    if language in {"ta", "hi"}:
        # Indic scripts benefit from slightly smaller base sizing & taller leading
        base_headline_size = min(base_headline_size, 56)
        base_summary_size = min(base_summary_size, 30)

    headline_font, headline_lines, headline_lh, used_headline_size, headline_overflow = _fit_text_block(
        draw=draw,
        text=headline,
        language=language,
        weight="bold",
        max_width=content_width,
        max_height=headline_budget_h,
        start_size=base_headline_size,
        min_size=34,
        line_height_ratio=1.30 if language in {"ta", "hi"} else 1.20,
    )

    for line in headline_lines:
        draw.text((content_left, cursor_y), line, font=headline_font, fill=_rgba(text_rgb))
        cursor_y += headline_lh

    # Accent divider bar between headline and summary
    cursor_y += 26
    draw.rectangle([content_left, cursor_y, content_left + 112, cursor_y + 6], fill=_rgba(accent_rgb))
    cursor_y += 34

    summary_remaining_h = max(120, min(summary_budget_h + 60, footer_top_y - cursor_y - 24))
    summary_font, summary_lines, summary_lh, used_summary_size, summary_overflow = _fit_text_block(
        draw=draw,
        text=summary,
        language=language,
        weight="regular",
        max_width=content_width,
        max_height=summary_remaining_h,
        start_size=base_summary_size,
        min_size=22,
        line_height_ratio=1.42 if language in {"ta", "hi"} else 1.36,
    )

    for line in summary_lines:
        draw.text((content_left, cursor_y), line, font=summary_font, fill=_rgba(summary_rgb))
        cursor_y += summary_lh

    # Footer: Divider + Source Attribution + Brand Name
    draw.line([(content_left, footer_top_y), (content_right, footer_top_y)], fill=_rgba(divider_rgb), width=2)
    meta_font_reg = _load_font(language, 24, weight="regular")
    meta_font_bold = _load_font(language, 26, weight="bold")

    brand_w = _text_width(draw, brand_name, meta_font_bold)
    draw.text((content_right - brand_w, footer_top_y + 34), brand_name, font=meta_font_bold, fill=_rgba(accent_rgb))

    if show_source and source:
        src_label = f"Source: {source}"
        max_src_w = max(200, content_width - brand_w - 32)
        while src_label and _text_width(draw, src_label, meta_font_reg) > max_src_w:
            src_label = src_label[:-2].rstrip() + "…"
            if len(src_label) <= 10:
                break
        draw.text((content_left, footer_top_y + 36), src_label, font=meta_font_reg, fill=_rgba(muted_rgb))

    # Subtle AI/editorial credit note on bottom edge
    note_font = _load_font("en", 18, weight="regular")
    note_text = "Generated with NewsPilot AI · Verify source attribution before publishing"
    draw.text((content_left, height - 62), note_text, font=note_font, fill=_rgba(muted_rgb, 180))

    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG", optimize=True)
    metadata = {
        "width": width,
        "height": height,
        "format": format_key,
        "layout_variant": variant,
        "language": language,
        "headline_font_size": used_headline_size,
        "summary_font_size": used_summary_size,
        "headline_lines": len(headline_lines),
        "summary_lines": len(summary_lines),
        "overflow_detected": bool(headline_overflow or summary_overflow),
        "headline_overflow": headline_overflow,
        "summary_overflow": summary_overflow,
        "logo_rendered": logo_rendered,
    }
    return buf.getvalue(), metadata


def render_template_png(
    format_key: str,
    context: dict[str, Any],
    language: str = "en",
    brand_accent: str = "#3B82F6",
    canvas_json: dict[str, Any] | None = None,
    brand_kit: dict[str, Any] | None = None,
) -> bytes:
    """Backwards-compatible helper returning PNG bytes."""
    png_bytes, _ = render_news_graphic(
        format_key=format_key,
        context=context,
        language=language,
        brand_accent=brand_accent,
        canvas_json=canvas_json,
        brand_kit=brand_kit,
    )
    return png_bytes
