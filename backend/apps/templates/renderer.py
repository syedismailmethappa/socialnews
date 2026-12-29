"""
High-impact server-side Pillow news graphic renderer for NewsPilot AI.
- Bundled Noto Sans, Noto Sans Tamil, and Noto Sans Devanagari fonts (relative to backend/).
- Mixed-script run rendering (e.g., English + Tamil / Hindi on the same line).
- Real binary cmap glyph verification & complex-script shaping detection (RAQM or uharfbuzz).
- Multi-stop editorial gradients, balanced optical layout (zero excessive empty space),
  bold readable headlines (up to 84px), clear summaries (up to 38px), prominent badges,
  brand logo, publication date, and source attribution.
- Supports 1080x1350 (default Instagram portrait), 1080x1080, and 1080x1920.
"""
from __future__ import annotations

import io
import logging
from typing import Any
from PIL import Image, ImageDraw

from .font_engine import (
    FontRenderingError,
    contains_complex_script,
    draw_mixed_text,
    ensure_renderable,
    get_font_diagnostics,
    measure_mixed_text,
)

logger = logging.getLogger(__name__)

FORMAT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "1080x1080": (1080, 1080),
    "1080x1350": (1080, 1350),
    "1080x1920": (1080, 1920),
}

DEFAULT_GRADIENT_ENDS: dict[str, str] = {
    "breaking": "#1F0A10",
    "daily_brief": "#12213F",
    "world": "#0F2942",
    "india": "#1A192D",
    "tamil_nadu": "#0B2F35",
    "technology": "#1A1336",
    "business": "#E8EEF7",
    "sports": "#211014",
    "science": "#0A283A",
    "minimal_editorial": "#F3EEE4",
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


def _lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def _is_light(rgb: tuple[int, int, int]) -> bool:
    return (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) > 165


def _crop_photo_cover(
    photo: Image.Image,
    width: int,
    height: int,
    crop_mode: str = "center",
) -> Image.Image:
    """Resize and crop a licensed source photo to fill (width, height) using safe crop mode."""
    src_w, src_h = photo.size
    if src_w <= 0 or src_h <= 0:
        return Image.new("RGBA", (width, height), (8, 18, 37, 255))
    target_ratio = width / float(height)
    src_ratio = src_w / float(src_h)
    if src_ratio > target_ratio:
        new_h = height
        new_w = int(round(src_w * (height / float(src_h))))
    else:
        new_w = width
        new_h = int(round(src_h * (width / float(src_w))))
    resized = photo.resize((max(width, new_w), max(height, new_h)), Image.Resampling.LANCZOS).convert("RGBA")
    rw, rh = resized.size
    left = max(0, (rw - width) // 2)
    mode = (crop_mode or "center").strip().lower()
    if mode == "top":
        top = 0
    elif mode == "face_bias":
        top = max(0, int((rh - height) * 0.22))
    elif mode == "bottom":
        top = max(0, rh - height)
    else:
        top = max(0, (rh - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def _apply_bottom_scrim(image: Image.Image, scrim_strength: float = 0.80) -> Image.Image:
    """Apply a clean top-subtle / bottom-deep dark gradient scrim so text stays readable over photos."""
    width, height = image.size
    strength = max(0.35, min(0.95, float(scrim_strength)))
    strip = Image.new("RGBA", (1, height))
    px = strip.load()
    for y in range(height):
        t = y / max(1, height - 1)
        if t < 0.22:
            # Gentle top scrim for logo/category/date contrast
            alpha = int(round((1.0 - t / 0.22) * 145))
        elif t < 0.48:
            # Open clean photo window
            alpha = int(round((t - 0.22) / 0.26 * 70))
        else:
            # Smooth deepening scrim behind headline, summary, and footer
            u = (t - 0.48) / 0.52
            eased = u * u * (3 - 2 * u)
            alpha = int(round(70 + eased * (238 * strength)))
        px[0, y] = (8, 18, 37, max(0, min(255, alpha)))
    scrim = strip.resize((width, height), Image.Resampling.BILINEAR)
    return Image.alpha_composite(image.convert("RGBA"), scrim)


def _build_gradient_background(
    width: int,
    height: int,
    top_rgb: tuple[int, int, int],
    bottom_rgb: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
    light_mode: bool,
) -> Image.Image:
    """Create a smooth vertical editorial gradient with a subtle ambient corner glow."""
    strip = Image.new("RGB", (1, height))
    pixels = strip.load()
    for y in range(height):
        t = y / max(1, height - 1)
        eased = t * t * (3 - 2 * t)
        pixels[0, y] = _lerp_rgb(top_rgb, bottom_rgb, eased)
    base = strip.resize((width, height), Image.Resampling.BILINEAR).convert("RGBA")

    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    cx, cy = int(width * 0.88), int(height * 0.16)
    max_r = int(width * 0.58)
    max_alpha = 26 if not light_mode else 18
    for step in range(18, 0, -1):
        ratio = step / 18.0
        r = int(max_r * ratio)
        a = int(max_alpha * ((1.0 - ratio) ** 1.35) + 2)
        gdraw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_rgba(accent_rgb, a))
    return Image.alpha_composite(base, glow)


def _wrap_all_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    size: int,
    max_width: int,
    default_script: str,
    weight: str,
) -> list[str]:
    paragraphs = [p.strip() for p in (text or "").splitlines() if p.strip()]
    if not paragraphs:
        return []
    lines: list[str] = []
    for para in paragraphs:
        words = para.split()
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if measure_mixed_text(draw, candidate, size, default_script=default_script, weight=weight) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                if measure_mixed_text(draw, word, size, default_script=default_script, weight=weight) > max_width:
                    chunk = ""
                    for ch in word:
                        if measure_mixed_text(draw, chunk + ch, size, default_script=default_script, weight=weight) <= max_width:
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
    default_script: str,
    weight: str,
    max_width: int,
    max_height: int,
    start_size: int,
    min_size: int,
    line_height_ratio: float = 1.24,
) -> tuple[list[str], int, int, bool]:
    """Automatically reduce font size until text fits cleanly inside (max_width, max_height)."""
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return [], int(start_size * line_height_ratio), start_size, False

    for size in range(start_size, min_size - 1, -2):
        lines = _wrap_all_lines(draw, cleaned, size, max_width, default_script=default_script, weight=weight)
        line_h = max(int(size * line_height_ratio), size + 8)
        if len(lines) * line_h <= max_height:
            return lines, line_h, size, False

    # Still overflowing at min_size: clamp with ellipsis inside safe region
    lines = _wrap_all_lines(draw, cleaned, min_size, max_width, default_script=default_script, weight=weight)
    line_h = max(int(min_size * line_height_ratio), min_size + 8)
    max_lines = max(1, max_height // line_h)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1].rstrip(" .…")
        while last and measure_mixed_text(draw, last + "…", min_size, default_script=default_script, weight=weight) > max_width:
            last = last[:-1].rstrip()
        lines[-1] = f"{last}…" if last else "…"
    return lines, line_h, min_size, True


def _fetch_logo_image(logo_url: str | None, max_size: tuple[int, int] = (170, 64)) -> Image.Image | None:
    """Safely download workspace brand logo via SSRF-protected helper."""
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


def _draw_editorial_chrome(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    variant: str,
    width: int,
    height: int,
    accent_rgb: tuple[int, int, int],
    secondary_rgb: tuple[int, int, int],
    light_mode: bool,
    margin: int,
) -> None:
    grid_rgb = (15, 23, 42) if light_mode else (226, 232, 240)
    grid_alpha = 14 if light_mode else 16
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    if variant == "breaking":
        draw.rectangle([0, 0, width, 24], fill=_rgba(accent_rgb))
        draw.rectangle([0, 24, width, 32], fill=_rgba(secondary_rgb))
        # Subtle vertical alert accent bar on left edge
        draw.rectangle([0, 32, 16, height], fill=_rgba(accent_rgb, 210))
        # Diagonal broadcast stripes faint in top-right
        for offset in range(0, 280, 36):
            odraw.line([(width - 340 + offset, 32), (width - 120 + offset, 250)], fill=_rgba(accent_rgb, 28), width=10)
        draw.rectangle([0, height - 18, width, height], fill=_rgba(accent_rgb))

    elif variant == "india":
        third = width // 3
        draw.rectangle([0, 0, third, 20], fill=(249, 115, 22, 255))
        draw.rectangle([third, 0, third * 2, 20], fill=(248, 250, 252, 255))
        draw.rectangle([third * 2, 0, width, 20], fill=(22, 163, 74, 255))
        odraw.line([(margin, 152), (width - margin, 152)], fill=_rgba((249, 115, 22), 110), width=2)
        odraw.ellipse([width - 340, -140, width + 140, 340], outline=_rgba((249, 115, 22), 45), width=3)
        odraw.ellipse([width - 280, -80, width + 80, 280], outline=_rgba((22, 163, 74), 40), width=2)

    elif variant == "tamil_nadu":
        draw.rectangle([0, 0, 22, height], fill=_rgba(accent_rgb))
        draw.rectangle([22, 0, 32, height], fill=_rgba(secondary_rgb))
        draw.rectangle([32, 0, width, 12], fill=_rgba(accent_rgb, 220))
        for y in range(180, height - 200, 140):
            odraw.line([(margin + 12, y), (width - margin, y)], fill=_rgba(accent_rgb, 18), width=1)
        odraw.ellipse([width - 360, height - 420, width + 120, height + 60], outline=_rgba(accent_rgb, 42), width=3)

    elif variant == "world":
        for x in range(120, width, 150):
            odraw.line([(x, 0), (x, height)], fill=_rgba(grid_rgb, grid_alpha), width=1)
        for y in range(120, height, 150):
            odraw.line([(0, y), (width, y)], fill=_rgba(grid_rgb, grid_alpha), width=1)
        odraw.ellipse([width - 420, -190, width + 160, 390], outline=_rgba(accent_rgb, 65), width=3)
        odraw.ellipse([width - 330, -120, width + 110, 320], outline=_rgba(accent_rgb, 42), width=2)
        draw.rectangle([0, 0, width, 18], fill=_rgba(accent_rgb))

    elif variant == "technology":
        for x in range(0, width, 84):
            odraw.line([(x, 0), (x, height)], fill=_rgba(grid_rgb, 12), width=1)
        for y in range(0, height, 84):
            odraw.line([(0, y), (width, y)], fill=_rgba(grid_rgb, 12), width=1)
        draw.rectangle([0, 0, int(width * 0.65), 14], fill=_rgba(accent_rgb))
        draw.rectangle([int(width * 0.65), 0, width, 14], fill=_rgba(secondary_rgb))
        c_len = 56
        ox, oy = 40, 42
        for (x1, y1, x2, y2, x3, y3) in [
            (ox, oy + c_len, ox, oy, ox + c_len, oy),
            (width - ox - c_len, oy, width - ox, oy, width - ox, oy + c_len),
            (ox, height - oy - c_len, ox, height - oy, ox + c_len, height - oy),
            (width - ox - c_len, height - oy, width - ox, height - oy, width - ox, height - oy - c_len),
        ]:
            odraw.line([(x1, y1), (x2, y2), (x3, y3)], fill=_rgba(accent_rgb, 210), width=4)

    elif variant == "business":
        draw.rectangle([0, 0, width, 22], fill=_rgba(accent_rgb))
        draw.line([(margin, 152), (width - margin, 152)], fill=_rgba(secondary_rgb, 230), width=5)
        draw.line([(margin, 164), (width - margin, 164)], fill=_rgba(accent_rgb, 110), width=2)
        # Subtle financial bar chart silhouette behind bottom-right area
        bars = [110, 150, 130, 190, 230, 210, 275]
        bw = 46
        gap = 18
        start_x = width - margin - len(bars) * (bw + gap)
        base_y = height - 180
        for idx, bh in enumerate(bars):
            bx = start_x + idx * (bw + gap)
            odraw.rectangle([bx, base_y - bh, bx + bw, base_y], fill=_rgba(accent_rgb, 16))

    elif variant == "sports":
        draw.polygon([(width - 420, 0), (width, 0), (width, 320), (width - 130, 320)], fill=_rgba(accent_rgb, 230))
        draw.polygon([(width - 490, 0), (width - 440, 0), (width - 150, 320), (width - 200, 320)], fill=_rgba(secondary_rgb, 235))
        draw.rectangle([0, 0, 20, height], fill=_rgba(accent_rgb))
        draw.rectangle([0, height - 16, width, height], fill=_rgba(secondary_rgb, 220))

    elif variant == "science":
        odraw.ellipse([width - 560, -260, width + 240, 540], outline=_rgba(accent_rgb, 80), width=3)
        odraw.ellipse([width - 430, -140, width + 130, 420], outline=_rgba(secondary_rgb, 60), width=2)
        odraw.ellipse([-260, height - 420, 340, height + 180], outline=_rgba(accent_rgb, 48), width=2)
        # Faint starfield/constellation dots
        for (px, py, pr) in [(880, 180, 4), (760, 260, 3), (950, 320, 5), (140, 960, 4), (240, 1040, 3)]:
            odraw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=_rgba(accent_rgb, 120))
        draw.rectangle([0, 0, width, 14], fill=_rgba(accent_rgb))

    elif variant == "minimal_editorial":
        draw.rectangle([38, 38, width - 38, height - 38], outline=_rgba((15, 23, 42), 235), width=4)
        draw.rectangle([50, 50, width - 50, height - 50], outline=_rgba((120, 113, 108), 140), width=1)
        draw.line([(margin, 152), (width - margin, 152)], fill=_rgba((15, 23, 42), 180), width=2)

    else:
        # Daily News Brief
        draw.rectangle([0, 0, width, 18], fill=_rgba(accent_rgb))
        for y in range(180, height - 180, 160):
            odraw.line([(margin, y), (width - margin, y)], fill=_rgba(grid_rgb, 10), width=1)
        odraw.rectangle([42, 42, width - 42, height - 42], outline=_rgba((148, 163, 184), 45), width=2)

    image.alpha_composite(overlay)


def render_news_graphic(
    format_key: str,
    context: dict[str, Any],
    language: str = "en",
    brand_accent: str = "#3B82F6",
    canvas_json: dict[str, Any] | None = None,
    brand_kit: dict[str, Any] | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """
    Render a high-impact news graphic to PNG bytes and return (png_bytes, metadata).
    Raises FontRenderingError instead of silently generating missing-glyph boxes.
    """
    cfg = canvas_json or {}
    bk = brand_kit or {}

    width, height = FORMAT_DIMENSIONS.get(format_key, (1080, 1350))
    margin = max(56, min(92, int(cfg.get("safeMargin") or 68)))

    variant = str(cfg.get("layoutVariant") or "daily_brief")
    bg_hex = str(cfg.get("bgColor") or "#0A1020")
    bg_end_hex = str(cfg.get("bgGradientEnd") or DEFAULT_GRADIENT_ENDS.get(variant, "#12213F"))
    accent_hex = str(cfg.get("accentColor") or brand_accent or bk.get("accent_color") or "#3B82F6")
    secondary_hex = str(cfg.get("secondaryColor") or bk.get("secondary_color") or accent_hex)

    bg_rgb = _hex_to_rgb(bg_hex, (10, 16, 32))
    bg_end_rgb = _hex_to_rgb(bg_end_hex, bg_rgb)
    accent_rgb = _hex_to_rgb(accent_hex, (59, 130, 246))
    secondary_rgb = _hex_to_rgb(secondary_hex, accent_rgb)
    light_mode = _is_light(bg_rgb)

    default_text_rgb = (15, 23, 42) if light_mode else (255, 255, 255)
    default_muted_rgb = (71, 85, 105) if light_mode else (203, 213, 225)
    text_rgb = _hex_to_rgb(cfg.get("textColor"), default_text_rgb)
    muted_rgb = _hex_to_rgb(cfg.get("mutedColor"), default_muted_rgb)
    summary_rgb = (51, 65, 85) if light_mode else (226, 232, 240)
    card_fill = _rgba((15, 23, 42), 14) if light_mode else _rgba((255, 255, 255), 14)
    footer_bg = _rgba((241, 245, 249), 235) if light_mode else _rgba((6, 10, 20), 195)
    divider_rgb = (203, 213, 225) if light_mode else (71, 85, 105)

    is_breaking_ctx = bool(context.get("is_breaking", False))
    show_breaking_label = bool(cfg.get("showBreakingLabel", variant == "breaking")) and (variant == "breaking" or is_breaking_ctx)
    badge_raw = str(context.get("badge") or cfg.get("badgeText") or context.get("category") or "WORLD NEWS").upper().strip()
    if not show_breaking_label and "BREAKING" in badge_raw:
        badge_raw = "WORLD NEWS"
    badge_text = badge_raw
    kicker_text = str(context.get("kicker") or cfg.get("kickerText") or "").upper().strip()
    date_str = str(context.get("date") or "").strip()
    headline = str(context.get("headline") or "").strip()
    summary = str(context.get("summary") or "").strip()
    source = str(context.get("source") or "").strip()
    image_credit = str(context.get("image_credit") or context.get("attribution") or "").strip()
    is_illustrative = bool(context.get("is_illustrative", False))
    illustrative_label = str(
        context.get("illustrative_label")
        or cfg.get("illustrativeLabelTa")
        or ("விளக்கப் படம்" if language == "ta" else "Illustrative image")
    ).strip()
    footer_attribution = str(
        context.get("footer_attribution")
        or cfg.get("footerAttribution")
        or ("IsmaNEWS  ·  சரிபார்க்கப்பட்ட செய்தி" if language == "ta" else "IsmaNEWS  ·  Verified Digital Newsroom")
    ).strip()
    brand_name = str(context.get("brand_name") or bk.get("brand_name") or "IsmaNEWS").strip()
    logo_url = str(context.get("logo_url") or bk.get("logo_url") or cfg.get("brandLogoUrl") or "").strip()
    logo_placement = str(cfg.get("logoPlacement") or "top_left").strip().lower()
    if logo_placement not in {"top_left", "top_right", "top_center"}:
        logo_placement = "top_left"
    photo_crop = str(cfg.get("photoCrop") or "center").strip().lower()
    region_label = str(context.get("region") or "").strip()
    show_logo = bool(cfg.get("showLogo", True))
    show_date = bool(cfg.get("showDate", True))
    show_source = bool(cfg.get("showSource", True))

    # Auto-detect complex script even if caller left language='en'
    full_text_check = " ".join([
        badge_text, kicker_text, date_str, headline, summary, source,
        image_credit, illustrative_label if is_illustrative else "", brand_name,
    ])
    effective_lang = language if language in {"en", "ta", "hi"} else "en"
    if effective_lang == "en" and contains_complex_script(full_text_check):
        if any(0x0B80 <= ord(c) <= 0x0BFF for c in full_text_check):
            effective_lang = "ta"
        elif any(0x0900 <= ord(c) <= 0x097F for c in full_text_check):
            effective_lang = "hi"

    # Fail loudly if required Unicode glyphs or complex-script shaping are missing!
    shaping_engine = ensure_renderable(full_text_check, language=effective_lang, weight="bold")
    ensure_renderable(summary, language=effective_lang, weight="regular")

    # Always start with a completely clean fresh canvas
    photo_used = False
    raw_photo_img = context.get("photo_image")
    raw_photo_bytes = context.get("photo_bytes")
    if raw_photo_img is None and isinstance(raw_photo_bytes, (bytes, bytearray)) and raw_photo_bytes:
        try:
            raw_photo_img = Image.open(io.BytesIO(raw_photo_bytes)).convert("RGBA")
        except Exception:
            raw_photo_img = None

    if isinstance(raw_photo_img, Image.Image):
        cropped = _crop_photo_cover(raw_photo_img, width, height, crop_mode=photo_crop)
        image = _apply_bottom_scrim(cropped, scrim_strength=float(cfg.get("scrimStrength") or 0.80))
        light_mode = False
        text_rgb = (248, 250, 252)
        summary_rgb = (226, 232, 240)
        muted_rgb = (203, 213, 225)
        card_fill = _rgba((8, 18, 37), 165)
        footer_bg = _rgba((8, 18, 37), 230)
        photo_used = True
    else:
        image = _build_gradient_background(width, height, bg_rgb, bg_end_rgb, accent_rgb, light_mode)
    draw = ImageDraw.Draw(image)
    if not photo_used:
        _draw_editorial_chrome(image, draw, variant, width, height, accent_rgb, secondary_rgb, light_mode, margin)
    else:
        draw.rectangle([0, 0, width, 12], fill=_rgba(accent_rgb))

    content_left = margin + (18 if variant in {"tamil_nadu", "sports", "breaking"} and not photo_used else 0)
    content_right = width - margin
    content_width = content_right - content_left

    # ---------------- MASTHEAD (Top Bar — single pass, zero overlap) ----------------
    top_y = 66
    badge_size = 25
    badge_w_text = measure_mixed_text(draw, badge_text, badge_size, default_script="en", weight="bold")
    badge_pad_x, badge_h = 24, 52
    badge_fill = accent_rgb
    badge_text_rgb = (255, 255, 255) if not _is_light(badge_fill) else (15, 23, 42)
    extra_dot = 24 if show_breaking_label else 0
    pill_w = min(content_width - 180, badge_w_text + badge_pad_x * 2 + extra_dot)
    badge_x = content_right - pill_w if logo_placement == "top_left" else content_left
    draw.rounded_rectangle([badge_x, top_y, badge_x + pill_w, top_y + badge_h], radius=8, fill=_rgba(badge_fill))
    if show_breaking_label:
        draw.ellipse([badge_x + 18, top_y + 18, badge_x + 34, top_y + 34], fill=_rgba(badge_text_rgb))
    draw_mixed_text(
        image,
        draw,
        (badge_x + badge_pad_x + extra_dot, top_y + 12),
        badge_text,
        badge_size,
        _rgba(badge_text_rgb),
        default_script="en",
        weight="bold",
    )

    logo_rendered = False
    if show_logo and logo_url:
        logo_img = _fetch_logo_image(logo_url, max_size=(160, 56))
        if logo_img is not None:
            if logo_placement == "top_center":
                lx = (width - logo_img.width) // 2
            elif logo_placement == "top_right":
                lx = content_right - logo_img.width
            else:
                lx = content_left
            ly = top_y + max(0, (badge_h - logo_img.height) // 2)
            image.alpha_composite(logo_img, (lx, ly))
            logo_rendered = True

    if show_date and date_str:
        date_size = 22
        dw = measure_mixed_text(draw, date_str, date_size, default_script="en", weight="regular")
        dx = badge_x + max(0, pill_w - dw)
        dy = top_y + badge_h + 12
        draw_mixed_text(image, draw, (dx, dy), date_str, date_size, _rgba(muted_rgb), default_script="en", weight="regular")

    if is_illustrative and illustrative_label:
        ill_size = 20
        ill_w = measure_mixed_text(draw, illustrative_label, ill_size, default_script=effective_lang, weight="bold")
        ill_x = content_left
        ill_y = top_y + badge_h + 10
        draw.rounded_rectangle([ill_x, ill_y, ill_x + ill_w + 24, ill_y + 36], radius=6, fill=_rgba((8, 18, 37), 210))
        draw_mixed_text(image, draw, (ill_x + 12, ill_y + 6), illustrative_label, ill_size, _rgba((253, 230, 138)), default_script=effective_lang, weight="bold")

    # ---------------- MAIN HERO CONTENT (Optically Balanced) ----------------
    zone_top = 186
    footer_top_y = height - 188
    zone_bottom = footer_top_y - 38
    zone_height = zone_bottom - zone_top

    is_indic = effective_lang in {"ta", "hi"}
    base_headline_size = int(cfg.get("headlineFontSize") or (72 if format_key == "1080x1080" else 80))
    base_summary_size = int(cfg.get("summaryFontSize") or 36)
    if is_indic:
        base_headline_size = min(base_headline_size, 70)
        base_summary_size = min(base_summary_size, 34)
    if format_key == "1080x1080":
        base_headline_size = min(base_headline_size, 70)
        base_summary_size = min(base_summary_size, 32)

    headline_ratio = 1.28 if is_indic else 1.16
    summary_ratio = 1.44 if is_indic else 1.38

    kicker_block_h = 54 if kicker_text else 0
    divider_gap_h = 68  # padding + thick accent bar + padding
    summary_pad = 36 if summary else 0

    # Generous space budget so headlines render LARGE and readable
    headline_budget_h = int((zone_height - kicker_block_h - divider_gap_h) * 0.56)
    headline_lines, headline_lh, used_headline_size, headline_overflow = _fit_text_block(
        draw=draw,
        text=headline,
        default_script=effective_lang,
        weight="bold",
        max_width=content_width,
        max_height=headline_budget_h,
        start_size=base_headline_size,
        min_size=38,
        line_height_ratio=headline_ratio,
    )

    headline_block_h = len(headline_lines) * headline_lh
    remaining_for_summary = max(140, zone_height - kicker_block_h - headline_block_h - divider_gap_h - summary_pad * 2)
    summary_lines, summary_lh, used_summary_size, summary_overflow = _fit_text_block(
        draw=draw,
        text=summary,
        default_script=effective_lang,
        weight="regular",
        max_width=content_width - 48,
        max_height=remaining_for_summary,
        start_size=base_summary_size,
        min_size=24,
        line_height_ratio=summary_ratio,
    )

    summary_block_h = (len(summary_lines) * summary_lh + summary_pad * 2) if summary_lines else 0
    total_content_h = kicker_block_h + headline_block_h + divider_gap_h + summary_block_h

    # Optical vertical centering inside content zone (eliminates huge empty void!)
    slack = max(0, zone_height - total_content_h)
    cursor_y = zone_top + int(slack * 0.36)

    # Kicker line with region tag if meaningful
    if kicker_text:
        kicker_display = kicker_text
        if region_label and region_label.lower() not in {"global", "unknown"} and region_label.lower() not in kicker_text.lower() and region_label.lower() not in badge_text.lower():
            kicker_display = f"{kicker_text}  ·  {region_label.upper()}"
        draw.rectangle([content_left, cursor_y + 11, content_left + 32, cursor_y + 17], fill=_rgba(accent_rgb))
        draw_mixed_text(
            image,
            draw,
            (content_left + 46, cursor_y),
            kicker_display,
            24,
            _rgba(accent_rgb),
            default_script="en",
            weight="bold",
        )
        cursor_y += kicker_block_h

    # Bold large headline
    for line in headline_lines:
        draw_mixed_text(
            image,
            draw,
            (content_left, cursor_y),
            line,
            used_headline_size,
            _rgba(text_rgb),
            default_script=effective_lang,
            weight="bold",
        )
        cursor_y += headline_lh

    # Strong accent rule
    cursor_y += 28
    draw.rounded_rectangle([content_left, cursor_y, content_left + 132, cursor_y + 8], radius=4, fill=_rgba(accent_rgb))
    cursor_y += 40

    # Elevated summary editorial card with accent left stripe
    if summary_lines:
        card_h = len(summary_lines) * summary_lh + summary_pad * 2 - 12
        draw.rounded_rectangle(
            [content_left, cursor_y, content_right, cursor_y + card_h],
            radius=16,
            fill=card_fill,
        )
        draw.rounded_rectangle(
            [content_left, cursor_y + 14, content_left + 7, cursor_y + card_h - 14],
            radius=3,
            fill=_rgba(accent_rgb, 230),
        )
        sy = cursor_y + summary_pad - 6
        for line in summary_lines:
            draw_mixed_text(
                image,
                draw,
                (content_left + 30, sy),
                line,
                used_summary_size,
                _rgba(summary_rgb),
                default_script=effective_lang,
                weight="regular",
            )
            sy += summary_lh

    # ---------------- FOOTER ATTRIBUTION BAR ----------------
    draw.rectangle([0, footer_top_y, width, height], fill=footer_bg)
    draw.line([(0, footer_top_y), (width, footer_top_y)], fill=_rgba(divider_rgb, 110), width=2)

    brand_size = 30
    brand_w = measure_mixed_text(draw, brand_name, brand_size, default_script="en", weight="bold")
    draw_mixed_text(
        image,
        draw,
        (content_right - brand_w, footer_top_y + 40),
        brand_name,
        brand_size,
        _rgba(accent_rgb),
        default_script="en",
        weight="bold",
    )

    if show_source and (source or image_credit):
        parts: list[str] = []
        if source:
            parts.append(f"Source: {source}")
        if image_credit and image_credit.lower() not in (source or "").lower():
            parts.append(f"Photo: {image_credit}")
        src_label = "  ·  ".join(parts)
        src_size = 24
        max_src_w = max(220, content_width - brand_w - 36)
        while src_label and measure_mixed_text(draw, src_label, src_size, default_script=effective_lang, weight="regular") > max_src_w:
            src_label = src_label[:-2].rstrip() + "…"
            if len(src_label) <= 10:
                break
        draw_mixed_text(
            image,
            draw,
            (content_left, footer_top_y + 42),
            src_label,
            src_size,
            _rgba(text_rgb if light_mode else (226, 232, 240)),
            default_script=effective_lang,
            weight="regular",
        )

    draw_mixed_text(
        image,
        draw,
        (content_left, height - 68),
        footer_attribution,
        20,
        _rgba(muted_rgb, 210),
        default_script=effective_lang,
        weight="regular",
    )

    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG", optimize=True)
    metadata = {
        "width": width,
        "height": height,
        "format": format_key,
        "layout_variant": variant,
        "language": effective_lang,
        "shaping_engine": shaping_engine,
        "headline_font_size": used_headline_size,
        "summary_font_size": used_summary_size,
        "headline_lines": len(headline_lines),
        "summary_lines": len(summary_lines),
        "overflow_detected": bool(headline_overflow or summary_overflow),
        "headline_overflow": headline_overflow,
        "summary_overflow": summary_overflow,
        "logo_rendered": logo_rendered,
        "logo_placement": logo_placement,
        "photo_used": photo_used,
        "photo_crop": photo_crop,
        "show_breaking_label": show_breaking_label,
        "is_illustrative": is_illustrative,
        "font_diagnostics": get_font_diagnostics(),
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
