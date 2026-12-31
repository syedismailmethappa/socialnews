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

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, features

if __package__:
    from .video_templates import (
        CINEMATIC_CATEGORY_TOP,
        CINEMATIC_CREDIT_ZONE,
        CINEMATIC_CTA_ZONE,
        CINEMATIC_HEADLINE_ZONE,
        CINEMATIC_LOGO_SIZE,
        CINEMATIC_LOGO_TOP,
        CINEMATIC_PROGRESS_BAR,
        CINEMATIC_SUPPORT_ZONE,
        CONTENT_WIDTH,
        CONTENT_WIDTH_IG,
        DEFAULT_BRAND_NAME,
        DEFAULT_INSTAGRAM_HANDLE,
        OUTRO_CTA_LINE1_TA,
        OUTRO_CTA_LINE2,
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
        ZONE_PROGRESS_BAR_V2,
        ZONE_SUPPORT_BODY,
        ZONE_SUPPORT_HOOK,
        ZONE_TICKER_STRIP,
        ZONE_TOP_BAR,
        hex_to_rgb,
        localize_category_badge,
        resolve_effective_design,
    )
else:
    from video_templates import (
        CINEMATIC_CATEGORY_TOP,
        CINEMATIC_CREDIT_ZONE,
        CINEMATIC_CTA_ZONE,
        CINEMATIC_HEADLINE_ZONE,
        CINEMATIC_LOGO_SIZE,
        CINEMATIC_LOGO_TOP,
        CINEMATIC_PROGRESS_BAR,
        CINEMATIC_SUPPORT_ZONE,
        CONTENT_WIDTH,
        CONTENT_WIDTH_IG,
        DEFAULT_BRAND_NAME,
        DEFAULT_INSTAGRAM_HANDLE,
        OUTRO_CTA_LINE1_TA,
        OUTRO_CTA_LINE2,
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
        ZONE_PROGRESS_BAR_V2,
        ZONE_SUPPORT_BODY,
        ZONE_SUPPORT_HOOK,
        ZONE_TICKER_STRIP,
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
    return any(0x0900 <= ord(ch) <= 0x0DFF for ch in text)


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


def _break_oversized_word(
    draw: ImageDraw.ImageDraw,
    word: str,
    language: str,
    size: int,
    bold: bool,
    max_width: int,
) -> list[str]:
    """Split a single token wider than max_width into safe character chunks without overflowing."""
    if not word or max_width <= 0:
        return [word] if word else []
    if _measure_text_width(draw, word, language, size, bold) <= max_width:
        return [word]
    chunks: list[str] = []
    buf = ""
    for ch in word:
        cand = buf + ch
        if buf and _measure_text_width(draw, cand, language, size, bold) > max_width:
            chunks.append(buf)
            buf = ch
        else:
            buf = cand
    if buf:
        chunks.append(buf)
    return chunks


def _truncate_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    language: str,
    size: int,
    bold: bool,
    max_width: int,
) -> str:
    """Truncate text cleanly by measured pixel width (handles wide Tamil glyphs accurately)."""
    cleaned = (text or "").strip()
    if not cleaned or max_width <= 0:
        return ""
    if _measure_text_width(draw, cleaned, language, size, bold) <= max_width:
        return cleaned
    ellipsis = "…"
    lo, hi = 0, len(cleaned)
    best = ellipsis
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = cleaned[:mid].rstrip(" .,:;|/-") + ellipsis
        if _measure_text_width(draw, cand, language, size, bold) <= max_width:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _is_rendered_image_path(path: Path | None) -> bool:
    """Defense-in-depth: refuse to composite previously rendered graphic filenames as backgrounds."""
    if path is None:
        return False
    low = str(path).replace("\\", "/").lower()
    basename = low.rsplit("/", 1)[-1]
    if any(frag in low for frag in ("/newspilot_ai/images/", "/newspilot_ai/carousels/", "/graphics/")):
        return True
    return any(tok in basename for tok in ("news_card_", "carousel_slide_", "template_", "thumb_"))


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, language: str, size: int, bold: bool, max_width: int) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    expanded: list[str] = []
    for w in words:
        expanded.extend(_break_oversized_word(draw, w, language, size, bold, max_width))
    lines: list[str] = []
    current = expanded[0]
    for word in expanded[1:]:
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
    if len(words) >= 3:
        monogram = "".join(w[0] for w in words[:3]).upper()
    elif words and len(words[0]) <= 3 and words[0].isupper():
        monogram = words[0]
    else:
        monogram = "".join(w[0] for w in words[:2]).upper() or "ITN"
    m_size = int(size * (0.31 if len(monogram) >= 3 else 0.38))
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
        # Refined obsidian newsroom backdrop with subtle studio horizon & corner accents (no repetitive red stripes)
        deco.line([(0, 186), (width, 186)], fill=accent + (72,), width=2)
        deco.ellipse([width - 360, -140, width + 160, 380], outline=accent + (40,), width=2)
        deco.ellipse([-180, height - 520, 380, height + 40], outline=(255, 255, 255, 20), width=2)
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


def _classify_stage_motif(category_label: str, style: str) -> str:
    """Map raw/localized category labels or template style to a crisp vector editorial motif."""
    key = (category_label or "").strip().lower()
    if any(k in key for k in (
        "sport", "cricket", "football", "olymp", "tennis", "odi", "t20",
        "ipl", "bcci", "icc", "selectors", "opener", "innings", "jaiswal",
        "srikkanth", "விளையாட்டு", "கிரிக்கெட்", "खेल",
    )):
        return "sports"
    if any(k in key for k in ("world", "international", "global", "உலக", "विश्व", "india", "national", "இந்திய", "भारत", "tamil_nadu", "tamil nadu", "தமிழ்நாடு")):
        return "globe"
    if any(k in key for k in ("politic", "government", "election", "parliament", "அரசியல்", "राजनीति")):
        return "politics"
    if any(k in key for k in ("tech", "ai", "cyber", "space", "science", "தொழில்நுட்ப", "அறிவியல்", "செயற்கை", "टेक", "विज्ञान")):
        return "tech"
    if any(k in key for k in ("business", "finance", "econom", "market", "stock", "bank", "வணிக", "நிதி", "பொருளாதார", "பங்கு", "व्यापार", "वित्त", "बाज़ार")):
        return "finance"
    if any(k in key for k in ("entertain", "cinema", "movie", "music", "celebr", "பொழுதுபோக்கு", "मनोरंजन")):
        return "entertainment"
    if any(k in key for k in ("health", "medical", "hospital", "vaccine", "சுகாதார", "மருத்துவ", "நலம்", "स्वास्थ्य")):
        return "health"
    if any(k in key for k in ("weather", "climate", "rain", "storm", "environment", "வானிலை", "சுற்றுச்சூழல்", "मौसम", "पर्यावरण")):
        return "weather"
    if any(k in key for k in ("educat", "school", "university", "exam", "கல்வி", "शिक्षा")):
        return "education"
    if style == "tech_grid":
        return "tech"
    if style == "finance":
        return "finance"
    return "broadcast"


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
    Create a clean, refined editorial visual plate inside the 952x690 media stage
    when no article photograph is available.
    Deliberately avoids red diagonal repetition and never repeats the channel name
    or category text inside the media frame.
    """
    del language, brand_name  # Text is rendered cleanly outside the media stage
    primary = hex_to_rgb(design["primary_color"], (11, 25, 51))
    secondary = hex_to_rgb(design["secondary_color"], (7, 16, 34))
    accent = hex_to_rgb(design["accent_color"], (59, 130, 246))
    style = design.get("gradient_style", "vertical")
    motif = _classify_stage_motif(category_label, style)

    # Refined slate/navy editorial gradient (calms intense reds inside the photo window)
    if motif == "globe":
        top_rgb, bot_rgb = (10, 28, 56), (6, 15, 32)
        motif_accent = (96, 165, 250)
    elif motif == "finance":
        top_rgb, bot_rgb = (8, 28, 36), (4, 15, 22)
        motif_accent = (52, 211, 153)
    elif motif == "tech":
        top_rgb, bot_rgb = (6, 22, 42), (3, 12, 24)
        motif_accent = (34, 211, 238)
    elif motif == "health":
        top_rgb, bot_rgb = (10, 30, 38), (5, 16, 22)
        motif_accent = (45, 212, 191)
    elif motif == "sports":
        top_rgb, bot_rgb = (10, 30, 24), (5, 17, 15)
        motif_accent = (74, 222, 128)
    elif motif == "entertainment":
        top_rgb, bot_rgb = (26, 16, 44), (12, 8, 24)
        motif_accent = (244, 184, 72)
    elif motif == "politics":
        top_rgb, bot_rgb = (16, 24, 46), (8, 13, 28)
        motif_accent = (226, 232, 240)
    elif motif == "weather":
        top_rgb, bot_rgb = (11, 28, 48), (6, 16, 30)
        motif_accent = (125, 211, 252)
    else:
        lift = lambda rgb, amt: tuple(min(255, int(c + (255 - c) * amt)) for c in rgb)
        top_rgb = lift(primary, 0.08)
        bot_rgb = lift(secondary, 0.05)
        # Keep breaking-news fallback composed rather than blinding red
        motif_accent = (248, 250, 252) if style == "diagonal" else accent

    img = Image.new("RGBA", (width, height), top_rgb + (255,))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(top_rgb[0] * (1 - t) + bot_rgb[0] * t)
        g = int(top_rgb[1] * (1 - t) + bot_rgb[1] * t)
        b = int(top_rgb[2] * (1 - t) + bot_rgb[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b, 255))

    # Subtle ambient studio spotlight
    cx, cy = width // 2, height // 2
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    shift = -40 if scene_index % 2 == 0 else 40
    for rad, alpha in ((340, 34), (220, 46), (125, 58)):
        gdraw.ellipse([cx + shift - rad, cy - rad, cx + shift + rad, cy + rad], fill=motif_accent + (alpha,))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=48))
    img = Image.alpha_composite(img, glow)
    deco = ImageDraw.Draw(img)

    # Fine editorial hairline grid (subtle studio texture)
    grid_step = 72
    for gx in range(grid_step, width, grid_step):
        deco.line([(gx, 0), (gx, height)], fill=(255, 255, 255, 10), width=1)
    for gy in range(grid_step, height, grid_step):
        deco.line([(0, gy), (width, gy)], fill=(255, 255, 255, 10), width=1)

    # Corner registration brackets for a refined newsroom graphic feel
    m, bl = 34, 34
    bc = motif_accent + (155,)
    for x0, y0, dx, dy in (
        (m, m, bl, bl),
        (width - m, m, -bl, bl),
        (m, height - m, bl, -bl),
        (width - m, height - m, -bl, -bl),
    ):
        deco.line([(x0, y0), (x0 + dx, y0)], fill=bc, width=3)
        deco.line([(x0, y0), (x0, y0 + dy)], fill=bc, width=3)

    # Centered category-specific minimalist editorial vector graphic (zero repeated text!)
    soft = motif_accent + (70,)
    mid = motif_accent + (150,)
    bright = motif_accent + (235,)
    white_soft = (255, 255, 255, 58)

    if motif == "globe":
        r = 185
        deco.ellipse([cx - r - 36, cy - r - 36, cx + r + 36, cy + r + 36], outline=soft, width=2)
        deco.ellipse([cx - r, cy - r, cx + r, cy + r], fill=motif_accent + (24,), outline=bright, width=4)
        for rx in (125, 65):
            deco.ellipse([cx - rx, cy - r, cx + rx, cy + r], outline=mid, width=2)
        for dy, half_w in ((-92, 160), (0, 185), (92, 160)):
            ey = 26 if dy == 0 else 18
            deco.ellipse([cx - half_w, cy + dy - ey, cx + half_w, cy + dy + ey], outline=mid, width=2)
        deco.line([(cx, cy - r), (cx, cy + r)], fill=white_soft, width=2)
        for bx, by in ((cx - 64, cy - 52), (cx + 76, cy - 12), (cx + 22, cy + 72)):
            deco.ellipse([bx - 12, by - 12, bx + 12, by + 12], fill=motif_accent + (75,))
            deco.ellipse([bx - 5, by - 5, bx + 5, by + 5], fill=(255, 255, 255, 240))
    elif motif == "politics":
        base_y = cy + 145
        deco.rectangle([cx - 210, base_y, cx + 210, base_y + 16], fill=bright)
        deco.rectangle([cx - 185, base_y - 18, cx + 185, base_y - 4], fill=mid)
        for px in (-150, -90, -30, 30, 90, 150):
            deco.rectangle([cx + px - 12, cy - 30, cx + px + 12, base_y - 22], fill=motif_accent + (180,))
        deco.polygon([(cx - 198, cy - 36), (cx + 198, cy - 36), (cx + 170, cy - 72), (cx - 170, cy - 72)], fill=bright)
        deco.pieslice([cx - 110, cy - 175, cx + 110, cy + 30], 180, 360, fill=motif_accent + (60,), outline=bright, width=4)
        deco.line([(cx, cy - 220), (cx, cy - 175)], fill=bright, width=4)
        deco.ellipse([cx - 10, cy - 230, cx + 10, cy - 210], fill=(255, 255, 255, 235))
    elif motif == "tech":
        # Central processor / AI hub with radiating circuit traces
        deco.ellipse([cx - 195, cy - 195, cx + 195, cy + 195], outline=soft, width=2)
        deco.rounded_rectangle([cx - 72, cy - 72, cx + 72, cy + 72], radius=18, fill=motif_accent + (38,), outline=bright, width=4)
        deco.rounded_rectangle([cx - 38, cy - 38, cx + 38, cy + 38], radius=10, fill=motif_accent + (125,), outline=(255, 255, 255, 210), width=2)
        rays = [
            (-72, -32, -165, -32, -210, -86),
            (-72, 32, -155, 32, -205, 86),
            (72, -32, 165, -32, 210, -86),
            (72, 32, 155, 32, 205, 86),
            (-32, -72, -32, -155, -80, -198),
            (32, -72, 32, -155, 80, -198),
            (-32, 72, -32, 155, -80, 198),
            (32, 72, 32, 155, 80, 198),
        ]
        for x0, y0, x1, y1, x2, y2 in rays:
            deco.line([(cx + x0, cy + y0), (cx + x1, cy + y1), (cx + x2, cy + y2)], fill=mid, width=4)
            deco.ellipse([cx + x2 - 9, cy + y2 - 9, cx + x2 + 9, cy + y2 + 9], fill=(255, 255, 255, 230), outline=bright, width=2)
    elif motif == "finance":
        # Clean market trendline + subtle candlesticks
        left_x, right_x, bot_y, top_y = 110, width - 110, height - 125, 130
        for i in range(5):
            yy = top_y + int((bot_y - top_y) * i / 4)
            deco.line([(left_x, yy), (right_x, yy)], fill=white_soft, width=1)
        bars = [(170, 420, 505), (275, 375, 480), (380, 395, 495), (485, 315, 435), (590, 275, 395), (695, 235, 355), (800, 185, 310)]
        for bx, y_hi, y_lo in bars:
            deco.line([(bx, y_hi - 30), (bx, y_lo + 22)], fill=mid, width=3)
            deco.rounded_rectangle([bx - 22, y_hi, bx + 22, y_lo], radius=6, fill=motif_accent + (72,), outline=bright, width=2)
        pts = [(170, 435), (275, 390), (380, 405), (485, 330), (590, 285), (695, 245), (800, 188)]
        deco.polygon([*pts, (800, bot_y), (170, bot_y)], fill=motif_accent + (26,))
        deco.line(pts, fill=bright, width=6)
        for px, py in pts:
            deco.ellipse([px - 8, py - 8, px + 8, py + 8], fill=(255, 255, 255, 240))
    elif motif == "sports":
        # Minimalist stadium pitch arcs & dynamic track lines
        deco.rounded_rectangle([cx - 290, cy - 165, cx + 290, cy + 165], radius=18, outline=bright, width=4, fill=motif_accent + (22,))
        deco.line([(cx, cy - 165), (cx, cy + 165)], fill=mid, width=3)
        deco.ellipse([cx - 78, cy - 78, cx + 78, cy + 78], outline=bright, width=4)
        deco.ellipse([cx - 10, cy - 10, cx + 10, cy + 10], fill=(255, 255, 255, 240))
        deco.arc([cx - 350, cy - 90, cx - 200, cy + 90], 270, 90, fill=mid, width=3)
        deco.arc([cx + 200, cy - 90, cx + 350, cy + 90], 90, 270, fill=mid, width=3)
    elif motif == "entertainment":
        # Stylized cinema lens / spotlight aperture
        for rad, w_px, col in ((195, 2, soft), (145, 4, bright), (92, 3, mid)):
            deco.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=col, width=w_px)
        deco.ellipse([cx - 46, cy - 46, cx + 46, cy + 46], fill=motif_accent + (100,), outline=(255, 255, 255, 220), width=3)
        deco.polygon([(cx - 18, cy - 24), (cx - 18, cy + 24), (cx + 26, cy)], fill=(255, 255, 255, 240))
        for deg in range(0, 360, 45):
            ang = math.radians(deg)
            x0, y0 = cx + int(math.cos(ang) * 165), cy + int(math.sin(ang) * 165)
            x1, y1 = cx + int(math.cos(ang) * 235), cy + int(math.sin(ang) * 235)
            deco.line([(x0, y0), (x1, y1)], fill=mid, width=3)
    elif motif == "health":
        # Clean rounded medical badge + ECG heartbeat line
        deco.ellipse([cx - 170, cy - 170, cx + 170, cy + 170], outline=soft, width=3, fill=motif_accent + (24,))
        deco.rounded_rectangle([cx - 28, cy - 92, cx + 28, cy + 92], radius=12, fill=motif_accent + (110,))
        deco.rounded_rectangle([cx - 92, cy - 28, cx + 92, cy + 28], radius=12, fill=motif_accent + (110,))
        ecg = [(cx - 240, cy), (cx - 125, cy), (cx - 92, cy - 58), (cx - 56, cy + 72), (cx - 18, cy - 96), (cx + 24, cy + 48), (cx + 58, cy), (cx + 240, cy)]
        deco.line(ecg, fill=(255, 255, 255, 240), width=5)
    elif motif == "weather":
        # Stylized sun behind minimalist cloud layers
        deco.ellipse([cx - 25, cy - 155, cx + 125, cy - 5], fill=motif_accent + (115,), outline=(255, 255, 255, 200), width=3)
        deco.ellipse([cx - 165, cy - 75, cx + 25, cy + 95], fill=(241, 245, 249, 175))
        deco.ellipse([cx - 70, cy - 100, cx + 110, cy + 80], fill=(241, 245, 249, 195))
        deco.rounded_rectangle([cx - 175, cy + 10, cx + 145, cy + 98], radius=44, fill=(241, 245, 249, 215))
        for rx in (-105, -20, 65):
            deco.line([(cx + rx, cy + 126), (cx + rx - 18, cy + 178)], fill=bright, width=5)
    elif motif == "education":
        # Clean open editorial book
        deco.polygon([(cx, cy - 42), (cx - 175, cy - 105), (cx - 175, cy + 75), (cx, cy + 125)], fill=motif_accent + (68,), outline=bright, width=4)
        deco.polygon([(cx, cy - 42), (cx + 175, cy - 105), (cx + 175, cy + 75), (cx, cy + 125)], fill=motif_accent + (46,), outline=bright, width=4)
        deco.line([(cx, cy - 42), (cx, cy + 125)], fill=(255, 255, 255, 220), width=4)
        for ly in (-35, 10, 55):
            deco.line([(cx - 140, cy + ly - 15), (cx - 32, cy + ly + 18)], fill=white_soft, width=3)
            deco.line([(cx + 32, cy + ly + 18), (cx + 140, cy + ly - 15)], fill=white_soft, width=3)
    else:
        # Refined broadcast studio signal rings + vertical equalizer bars (calm, authoritative)
        for rad, alpha in ((230, 38), (168, 62), (108, 92)):
            deco.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=motif_accent + (alpha,), width=3)
        bar_heights = [64, 128, 96, 176, 134, 214, 134, 176, 96, 128, 64]
        spacing = 34
        start_x = cx - ((len(bar_heights) - 1) * spacing) // 2
        for i, bh in enumerate(bar_heights):
            bx = start_x + i * spacing
            col = motif_accent + (235,) if i in (4, 5, 6) else motif_accent + (155,)
            deco.rounded_rectangle([bx - 8, cy - bh // 2, bx + 8, cy + bh // 2], radius=8, fill=col)

    return img


def _fit_photo_to_stage(img: Image.Image, target_w: int, target_h: int, focus_y: float = 0.35) -> Image.Image:
    """
    Frame an editorial photo prominently inside the target stage without stretching or excessive cropping.
    - When source aspect ratio is reasonably close to stage (crop loss <= ~42%), use face-biased cover crop.
    - For very wide banners or tall portrait photos, preserve the full subject using contain fit
      centered over a softly blurred darkened backdrop generated from the exact same photo.
    """
    src_w, src_h = img.size
    if src_w <= 0 or src_h <= 0:
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    src_ratio = src_w / src_h
    stage_ratio = target_w / target_h
    ratio_mismatch = max(src_ratio / stage_ratio, stage_ratio / src_ratio)
    if ratio_mismatch <= 1.72:
        return _cover_crop(img, target_w, target_h, focus_y=focus_y)

    # Full-subject contain fit over softly blurred extension of the exact same photo
    bg = _cover_crop(img, target_w, target_h, focus_y=0.5).filter(ImageFilter.GaussianBlur(radius=30))
    dimmer = Image.new("RGBA", (target_w, target_h), (6, 10, 18, 128))
    stage = Image.alpha_composite(bg.convert("RGBA"), dimmer)

    scale = min(target_w / src_w, target_h / src_h)
    fit_w = max(1, int(round(src_w * scale)))
    fit_h = max(1, int(round(src_h * scale)))
    fg = img.resize((fit_w, fit_h), Image.Resampling.LANCZOS).convert("RGBA")
    ox = (target_w - fit_w) // 2
    oy = (target_h - fit_h) // 2
    stage.alpha_composite(fg, (ox, oy))
    return stage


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
                oriented = ImageOps.exif_transpose(raw)
                src_dims = oriented.size
                photo = oriented.convert("RGBA")
                stage = _fit_photo_to_stage(photo, out_w, out_h, focus_y=0.35)
            # Subtle inner bottom vignette only in bottom 22% so corner photo credit reads crisply
            # without hiding or darkening the main subject of the photograph.
            vig = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            vdraw = ImageDraw.Draw(vig)
            start_y = int(out_h * 0.78)
            for y in range(start_y, out_h):
                t = (y - start_y) / max(1, out_h - start_y)
                vdraw.line([(0, y), (out_w, y)], fill=(0, 0, 0, int(135 * (t ** 1.3))))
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
                oriented = ImageOps.exif_transpose(raw)
                aura = _cover_crop(oriented.convert("RGBA"), width, height, focus_y=0.4)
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
    visual_label_ta: str = "",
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
    logo_size = 86
    logo_drawn = _paste_rounded_logo(layer, logo_path, (SAFE_MARGIN_LEFT, top_y + 6), logo_size) if logo_path else False
    if not logo_drawn:
        _draw_brand_emblem(layer, draw, (SAFE_MARGIN_LEFT, top_y + 6), logo_size, brand_name, accent, badge_fg)
    name_x = SAFE_MARGIN_LEFT + logo_size + 24

    # Right-aligned LIVE / HD mini pill in top bar (measure first so brand title never overlaps)
    pill_label = "LIVE" if bool(design.get("is_breaking_story", False)) else "HD"
    pw = int(_measure_text_width(draw, pill_label, "en", 20, True)) + 40
    px0 = width - SAFE_MARGIN_RIGHT - pw
    py_mid = top_y + 30
    draw.rounded_rectangle([px0, py_mid, px0 + pw, py_mid + 38], radius=10, fill=primary_rgb + (225,), outline=accent + (180,), width=2)
    draw.ellipse([px0 + 14, py_mid + 13, px0 + 26, py_mid + 25], fill=accent + (255,))
    _draw_text(layer, draw, (px0 + 32, py_mid + 7), pill_label, language="en", size=20, bold=True, fill=text_rgb + (250,))

    bn_display = brand_name.upper() if brand_name.isascii() else brand_name
    bn_lang = "en" if bn_display.isascii() else language
    bn_max_w = max(240, px0 - name_x - 20)
    bn_font_size = 48
    while bn_font_size > 30 and _measure_text_width(draw, bn_display[:28], bn_lang, bn_font_size, True) > bn_max_w:
        bn_font_size -= 2
    _draw_text(
        layer,
        draw,
        (name_x, top_y + 10 + max(0, (48 - bn_font_size) // 2)),
        bn_display[:28],
        language=bn_lang,
        size=bn_font_size,
        bold=True,
        fill=text_rgb + (255,),
    )
    sub_tag = design.get("instagram_handle") or "DAILY VERIFIED BROADCAST"
    if sub_tag and not sub_tag.startswith("@") and design.get("instagram_handle"):
        sub_tag = f"@{sub_tag}"
    _draw_text(
        layer,
        draw,
        (name_x, top_y + 66),
        sub_tag[:34],
        language="en",
        size=22,
        bold=False,
        fill=muted_rgb + (235,),
    )

    # 2. Dedicated Visual Media Stage Frame Border (y=268..958, 952x690)
    sy0, sy1 = ZONE_MEDIA_STAGE
    sx0, sx1 = SAFE_MARGIN_LEFT, width - SAFE_MARGIN_RIGHT
    draw.rounded_rectangle([sx0 - 2, sy0 - 2, sx1 + 2, sy1 + 2], radius=22, outline=accent + (175,), width=4)
    # Crisp bottom accent bar grounding the photo stage into the headline
    draw.rounded_rectangle([sx0, sy1 - 6, sx1, sy1 + 2], radius=3, fill=accent + (255,))
    if photo_credit:
        pc_text = photo_credit[:42] if photo_credit.lower().startswith(("photo", "video", "image", "ai ")) else f"Photo: {photo_credit[:36]}"
        pc_w = int(_measure_text_width(draw, pc_text, "en", 20, False)) + 26
        draw.rounded_rectangle([sx0 + 16, sy1 - 52, min(sx1 - 16, sx0 + 16 + pc_w), sy1 - 14], radius=8, fill=(0, 0, 0, 185))
        _draw_text(layer, draw, (sx0 + 29, sy1 - 44), pc_text, language="en", size=20, bold=False, fill=(241, 245, 249, 245))
    if visual_label_ta:
        vl_text = visual_label_ta.strip()[:28]
        vl_lang = "ta" if any("\u0B80" <= ch <= "\u0BFF" for ch in vl_text) else "en"
        vl_w = int(_measure_text_width(draw, vl_text, vl_lang, 20, True)) + 28
        bx0 = max(sx0 + 16, sx1 - 16 - vl_w)
        draw.rounded_rectangle([bx0, sy0 + 16, sx1 - 16, sy0 + 54], radius=8, fill=(15, 23, 42, 210), outline=accent + (210,), width=2)
        _draw_text(layer, draw, (bx0 + 14, sy0 + 24), vl_text, language=vl_lang, size=20, bold=True, fill=(248, 250, 252, 255))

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

    # 5. Optional lower-third news ticker strip (v2) + Progress Track
    is_v2 = bool(design.get("is_broadcast_v2", False))
    ticker_on = bool(design.get("ticker_enabled", is_v2))
    if ticker_on:
        ty0, ty1 = ZONE_TICKER_STRIP
        draw.rounded_rectangle(
            [SAFE_MARGIN_LEFT, ty0, width - SAFE_MARGIN_RIGHT, ty1],
            radius=6,
            fill=(8, 18, 37, 238),
            outline=(18, 89, 232, 165),
            width=1,
        )
        # Left red/blue tag block inside ticker
        tag_text = "NEWS" if not bool(design.get("is_breaking_story", False)) else "BREAKING"
        tag_bg = (240, 24, 50, 255) if tag_text == "BREAKING" else (18, 89, 232, 255)
        tag_w = 112 if tag_text == "NEWS" else 148
        draw.rounded_rectangle([SAFE_MARGIN_LEFT, ty0, SAFE_MARGIN_LEFT + tag_w, ty1], radius=6, fill=tag_bg)
        tw = _measure_text_width(draw, tag_text, "en", 19, True)
        _draw_text(
            layer,
            draw,
            (int(SAFE_MARGIN_LEFT + (tag_w - tw) / 2), ty0 + 11),
            tag_text,
            language="en",
            size=19,
            bold=True,
            fill=(248, 250, 252, 255),
        )
        ticker_summary = _truncate_to_width(
            draw,
            str(design.get("ticker_text") or headline or brand_name).strip(),
            language,
            21,
            False,
            max(180, (width - SAFE_MARGIN_RIGHT) - (SAFE_MARGIN_LEFT + tag_w + 30)),
        )
        _draw_text(
            layer,
            draw,
            (SAFE_MARGIN_LEFT + tag_w + 18, ty0 + 10),
            ticker_summary,
            language=language,
            size=21,
            bold=False,
            fill=(248, 250, 252, 240),
        )
        py0, py1 = ZONE_PROGRESS_BAR_V2
    else:
        py0, py1 = ZONE_PROGRESS_BAR
    draw.rounded_rectangle([SAFE_MARGIN_LEFT, py0, width - SAFE_MARGIN_RIGHT, py1], radius=4, fill=(255, 255, 255, 70))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(output_path, format="PNG")
    return output_path


def render_opening_scene_layers(
    bg_path: Path,
    globe_path: Path,
    streaks_path: Path,
    logo_overlay_path: Path,
    *,
    language: str,
    design: dict[str, Any],
    logo_path: Path | None = None,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> tuple[Path, Path, Path, Path]:
    """
    Generate Scene 1 (News Opening, 0-2s) assets for FFmpeg animation:
      - bg_path: Midnight navy (#081225) studio canvas with blue/red radial glow
      - globe_path: Transparent wireframe digital globe (rotated smoothly by FFmpeg)
      - streaks_path: Transparent blue (#1259E8) & red (#F01832) diagonal light streaks
      - logo_overlay_path: Centered IsmaNEWS logo reveal + tagline
    """
    navy = (8, 18, 37)
    news_blue = (18, 89, 232)
    breaking_red = (240, 24, 50)
    white = (248, 250, 252)

    # 1. Studio navy backdrop with dual blue/red horizon glow
    bg = Image.new("RGBA", (width, height), navy + (255,))
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy = width // 2, int(height * 0.44)
    gd.ellipse([cx - 460, cy - 460, cx + 460, cy + 460], fill=news_blue + (62,))
    gd.ellipse([cx - 120, cy + 120, cx + 520, cy + 640], fill=breaking_red + (34,))
    gd.ellipse([cx - 560, cy - 520, cx + 60, cy + 80], fill=news_blue + (40,))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=95))
    bg = Image.alpha_composite(bg, glow)
    bd = ImageDraw.Draw(bg)
    bd.rectangle([0, 0, width, 14], fill=breaking_red + (255,))
    bd.rectangle([0, height - 14, width, height], fill=news_blue + (255,))
    # Subtle studio grid lines
    for gx in range(0, width, 90):
        bd.line([(gx, 0), (gx, height)], fill=(18, 89, 232, 18), width=1)
    for gy in range(0, height, 90):
        bd.line([(0, gy), (width, gy)], fill=(18, 89, 232, 18), width=1)
    bg_path.parent.mkdir(parents=True, exist_ok=True)
    bg.convert("RGB").save(bg_path, format="PNG")

    # 2. Digital wireframe globe (square canvas so FFmpeg can rotate seamlessly)
    g_size = 760
    globe = Image.new("RGBA", (g_size, g_size), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(globe)
    gc = g_size // 2
    rad = 290
    g_draw.ellipse([gc - rad, gc - rad, gc + rad, gc + rad], fill=(8, 18, 37, 85), outline=news_blue + (210,), width=4)
    # Outer orbital rings
    g_draw.ellipse([gc - rad - 36, gc - rad - 36, gc + rad + 36, gc + rad + 36], outline=breaking_red + (115,), width=2)
    g_draw.ellipse([gc - rad - 68, gc - rad - 68, gc + rad + 68, gc + rad + 68], outline=news_blue + (70,), width=2)
    # Latitude arcs
    for frac in (-0.72, -0.42, -0.14, 0.14, 0.42, 0.72):
        ly = int(gc + rad * frac)
        rx = int(rad * math.sqrt(max(0.05, 1.0 - frac * frac)))
        ry = max(14, int(rx * 0.22))
        g_draw.ellipse([gc - rx, ly - ry, gc + rx, ly + ry], outline=(148, 197, 255, 115), width=2)
    # Longitude ellipses
    for rx_mult in (0.18, 0.42, 0.68, 0.90):
        rx = int(rad * rx_mult)
        g_draw.ellipse([gc - rx, gc - rad, gc + rx, gc + rad], outline=(18, 89, 232, 130), width=2)
    # Subtle bright node dots across globe
    for ang_deg in range(0, 360, 30):
        ang = math.radians(ang_deg)
        nx = int(gc + math.cos(ang) * rad * 0.76)
        ny = int(gc + math.sin(ang) * rad * 0.56)
        dot_col = breaking_red + (220,) if ang_deg % 90 == 0 else (248, 250, 252, 190)
        g_draw.ellipse([nx - 5, ny - 5, nx + 5, ny + 5], fill=dot_col)
    globe.save(globe_path, format="PNG")

    # 3. Moving blue & red diagonal light streaks (wide strip for horizontal glide)
    s_w = width * 2
    streaks = Image.new("RGBA", (s_w, height), (0, 0, 0, 0))
    sd = ImageDraw.Draw(streaks)
    streak_specs = [
        (160, 520, 12, news_blue + (190,)),
        (320, 620, 6, breaking_red + (220,)),
        (640, 1080, 10, news_blue + (140,)),
        (860, 1240, 8, breaking_red + (180,)),
        (1240, 1520, 12, news_blue + (160,)),
    ]
    for sx_start, y_pos, thick, col in streak_specs:
        for offset_x in (0, width):
            x0 = sx_start + offset_x
            sd.line([(x0 - 260, y_pos + 110), (x0 + 420, y_pos - 110)], fill=col, width=thick)
            sd.line([(x0 - 180, y_pos + 135), (x0 + 360, y_pos - 45)], fill=col[:3] + (80,), width=max(2, thick // 2))
    streaks = streaks.filter(ImageFilter.GaussianBlur(radius=3))
    streaks.save(streaks_path, format="PNG")

    # 4. Centered IsmaNEWS logo reveal overlay
    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    logo_y = int(height * 0.36)
    if logo_path and logo_path.exists():
        _paste_rounded_logo(ov, logo_path, (cx - 108, logo_y), 216)
    else:
        _draw_brand_emblem(ov, od, (cx - 104, logo_y), 208, "IsmaNEWS", news_blue, white)

    title_y = logo_y + 258
    brand_display = (design.get("brand_name") or "IsmaNEWS").strip() or "IsmaNEWS"
    bw = _measure_text_width(od, brand_display, "en", 82, True)
    _draw_text(ov, od, (int(cx - bw / 2) + 2, title_y + 4), brand_display, language="en", size=82, bold=True, fill=(0, 0, 0, 175))
    _draw_text(ov, od, (int(cx - bw / 2), title_y), brand_display, language="en", size=82, bold=True, fill=white + (255,))

    bar_y = title_y + 106
    od.rounded_rectangle([cx - 140, bar_y, cx, bar_y + 8], radius=4, fill=news_blue + (255,))
    od.rounded_rectangle([cx, bar_y, cx + 140, bar_y + 8], radius=4, fill=breaking_red + (255,))

    tagline = "தமிழ் செய்திகள்" if language == "ta" else ("समाचार बुलेटिन" if language == "hi" else "TAMIL DIGITAL NEWSROOM")
    tw = _measure_text_width(od, tagline, language if language in ("ta", "hi") else "en", 36, True)
    _draw_text(
        ov,
        od,
        (int(cx - tw / 2), bar_y + 32),
        tagline,
        language=language if language in ("ta", "hi") else "en",
        size=36,
        bold=True,
        fill=(226, 232, 240, 245),
    )
    ov.save(logo_overlay_path, format="PNG")
    return bg_path, globe_path, streaks_path, logo_overlay_path


def render_headline_scene_layers(
    bg_path: Path,
    banner_path: Path,
    overlay_path: Path,
    *,
    headline: str,
    category_label: str,
    date_label: str,
    language: str,
    design: dict[str, Any],
    is_breaking: bool = False,
    logo_path: Path | None = None,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> tuple[Path, Path, Path]:
    """
    Generate Scene 2 (Headline Reveal, 2-5s) assets.
    Shows animated BREAKING NEWS banner ONLY when is_breaking=True; ordinary stories
    show category badge or NEWS UPDATE cleanly.
    """
    render_scene_background(bg_path, design=design, scene_index=0, background_image_path=None, width=width, height=height)
    navy = hex_to_rgb(design["primary_color"], (8, 18, 37))
    accent = (240, 24, 50) if is_breaking else hex_to_rgb(design["accent_color"], (18, 89, 232))
    white = (248, 250, 252)

    # Sliding top/mid banner layer
    banner = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bd = ImageDraw.Draw(banner)
    by0 = 560
    banner_text = (
        ("BREAKING NEWS" if language != "ta" else "முக்கிய செய்தி")
        if is_breaking
        else (category_label.strip() or ("செய்தி புதுப்பிப்பு" if language == "ta" else "NEWS UPDATE"))
    )
    b_lang = "ta" if any("\u0B80" <= ch <= "\u0BFF" for ch in banner_text) else "en"
    bw = int(_measure_text_width(bd, banner_text, b_lang, 36, True)) + 68
    bw = min(width - SAFE_MARGIN_LEFT * 2, max(280, bw))
    bx0 = SAFE_MARGIN_LEFT
    bd.rounded_rectangle([bx0, by0, bx0 + bw, by0 + 76], radius=12, fill=accent + (255,))
    bd.ellipse([bx0 + 22, by0 + 28, bx0 + 42, by0 + 48], fill=white + (255,))
    _draw_text(
        banner,
        bd,
        (bx0 + 56, by0 + 16),
        banner_text,
        language=b_lang,
        size=36,
        bold=True,
        fill=white + (255,),
    )
    banner.save(banner_path, format="PNG")

    # Main bold Tamil headline overlay
    ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rectangle([0, 0, width, 12], fill=accent + (255,))
    top_y = ZONE_TOP_BAR[0]
    brand_name = (design.get("brand_name") or "IsmaNEWS").strip() or "IsmaNEWS"
    if logo_path and logo_path.exists():
        _paste_rounded_logo(ov, logo_path, (SAFE_MARGIN_LEFT, top_y + 4), 84)
    else:
        _draw_brand_emblem(ov, od, (SAFE_MARGIN_LEFT, top_y + 4), 84, brand_name, accent, white)
    _draw_text(ov, od, (SAFE_MARGIN_LEFT + 108, top_y + 18), brand_name, language="en", size=44, bold=True, fill=white + (255,))
    if date_label:
        dw = _measure_text_width(od, date_label, "en", 26, True)
        _draw_text(ov, od, (int(width - SAFE_MARGIN_RIGHT - dw), top_y + 28), date_label, language="en", size=26, bold=True, fill=(203, 213, 225, 240))

    # Bold headline card directly below banner
    hy0 = 678
    od.rounded_rectangle(
        [SAFE_MARGIN_LEFT, hy0, width - SAFE_MARGIN_RIGHT, hy0 + 470],
        radius=20,
        fill=navy + (210,),
        outline=accent + (185,),
        width=3,
    )
    od.rounded_rectangle([SAFE_MARGIN_LEFT, hy0 + 28, SAFE_MARGIN_LEFT + 12, hy0 + 442], radius=6, fill=accent + (255,))
    h_size, h_lines, h_step = _fit_text_block(
        od,
        headline,
        language,
        CONTENT_WIDTH - 80,
        390,
        start_size=64,
        min_size=36,
        bold=True,
        line_spacing=1.38 if language in ("ta", "hi") else 1.24,
        max_lines=4,
    )
    cy = hy0 + max(42, (470 - len(h_lines) * h_step) // 2)
    for line in h_lines:
        _draw_text(ov, od, (SAFE_MARGIN_LEFT + 44, cy + 3), line, language=language, size=h_size, bold=True, fill=(0, 0, 0, 150))
        _draw_text(ov, od, (SAFE_MARGIN_LEFT + 42, cy), line, language=language, size=h_size, bold=True, fill=white + (255,))
        cy += h_step

    py0, py1 = ZONE_PROGRESS_BAR_V2 if bool(design.get("ticker_enabled", True)) else ZONE_PROGRESS_BAR
    od.rounded_rectangle([SAFE_MARGIN_LEFT, py0, width - SAFE_MARGIN_RIGHT, py1], radius=4, fill=(255, 255, 255, 70))
    ov.save(overlay_path, format="PNG")
    return bg_path, banner_path, overlay_path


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
    is_v2 = bool(design.get("is_broadcast_v2", False))
    brand_name = (design.get("brand_name") or ("IsmaNEWS" if is_v2 else DEFAULT_BRAND_NAME)).strip() or DEFAULT_BRAND_NAME
    handle = design.get("instagram_handle") or (DEFAULT_INSTAGRAM_HANDLE if is_v2 else "")
    if handle and not handle.startswith("@"):
        handle = f"@{handle}"
    cta_text = design.get("closing_cta_text") or (OUTRO_CTA_LINE1_TA if is_v2 else "Follow for daily news updates")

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

    bn_display = brand_name if is_v2 else (brand_name.upper() if brand_name.isascii() else brand_name)
    bn_size, bn_lines, bn_step = _fit_text_block(draw, bn_display, "en", CONTENT_WIDTH, 150, start_size=72, min_size=44, bold=True, max_lines=2)
    for line in bn_lines:
        lw = _measure_text_width(draw, line, "en", bn_size, True)
        _draw_text(layer, draw, (int(center_x - lw / 2), y), line, language="en", size=bn_size, bold=True, fill=text_rgb + (255,))
        y += bn_step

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

    follow_line = f"Follow {handle}" if (is_v2 and handle) else (handle or (OUTRO_CTA_LINE2 if is_v2 else ""))
    if follow_line:
        y += 20
        pill_w = int(_measure_text_width(draw, follow_line, "en", 36, True)) + 68
        pill_x0 = int(center_x - pill_w / 2)
        draw.rounded_rectangle([pill_x0, y, pill_x0 + pill_w, y + 68], radius=34, fill=(18, 89, 232, 240))
        hw = _measure_text_width(draw, follow_line, "en", 36, True)
        _draw_text(layer, draw, (int(center_x - hw / 2), y + 14), follow_line, language="en", size=36, bold=True, fill=(248, 250, 252, 255))

    if sources_text:
        s_line = f"Sources: {sources_text[:84]}"
        sw = _measure_text_width(draw, s_line, language, 28, False)
        _draw_text(layer, draw, (int(max(SAFE_MARGIN_LEFT, center_x - sw / 2)), 1598), s_line, language=language, size=28, bold=False, fill=muted_rgb + (245,))

    py0, py1 = ZONE_PROGRESS_BAR_V2 if (is_v2 and bool(design.get("ticker_enabled", True))) else ZONE_PROGRESS_BAR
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
    visual_label_ta: str = "",
    image_credit: str = "",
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

    # Always start from a fresh, opaque canvas so no prior text layers can ever ghost or stack.
    base = Image.new("RGBA", (width, height), primary_rgb + (255,))
    safe_bg_path = background_image_path if (background_image_path and background_image_path.exists() and not _is_rendered_image_path(background_image_path)) else None
    if safe_bg_path is not None:
        with Image.open(safe_bg_path) as raw_bg:
            bg_img = raw_bg.convert("RGBA")
        cropped = _cover_crop(bg_img, width, height, focus_y=0.38)
        base.paste(cropped, (0, 0))
        base = _apply_broadcast_scrims(base, primary_rgb, has_photo=True)
    else:
        backdrop = _draw_broadcast_backdrop(width, height, design, headline_number or 1)
        base.paste(backdrop.convert("RGBA"), (0, 0))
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

    # Draw optional Tamil visual disclosure badge first so the kicker width never collides with it.
    badge_right_limit = width - margin
    if visual_label_ta and visual_label_ta.strip():
        vl_text = visual_label_ta.strip()[:28]
        vl_lang = "ta" if any("\u0B80" <= ch <= "\u0BFF" for ch in vl_text) else "en"
        vl_w = int(_measure_text_width(draw, vl_text, vl_lang, 22, True)) + 30
        bx0 = max(margin_k + 140, width - margin - vl_w)
        draw.rounded_rectangle(
            [bx0, kicker_y - 4, width - margin, kicker_y + 42],
            radius=8,
            fill=(15, 23, 42, 215),
            outline=accent_rgb + (210,),
            width=2,
        )
        _draw_text(base, draw, (bx0 + 15, kicker_y + 6), vl_text, language=vl_lang, size=22, bold=True, fill=(248, 250, 252, 255))
        badge_right_limit = bx0 - 20

    draw.rectangle([margin_k, kicker_y + 52, margin_k + 120, kicker_y + 60], fill=accent_rgb + (255,))
    num_prefix = f"{headline_number:02d}  ·  " if headline_number else ""
    display_category = (
        localize_category_badge(category, language=language, template_id=design.get("template_id", "modern_news"))
        if language in {"ta", "hi"}
        else str(category or "News").upper()
    )
    max_kicker_w = max(120, badge_right_limit - margin_k)
    kicker_text = _truncate_to_width(
        draw,
        f"{num_prefix}{display_category}  ·  {date_label}",
        language,
        28,
        True,
        max_kicker_w,
    )
    _draw_text(
        base,
        draw,
        (margin_k, kicker_y),
        kicker_text,
        language=language,
        size=28,
        bold=True,
        fill=(148, 163, 184, 255),
    )

    is_tall = height >= 1900
    footer_y = height - 134
    footer_divider_y = footer_y - 24

    headline_top = int(height * (0.34 if is_tall else 0.28))
    headline_max_h = int(height * (0.24 if is_tall else 0.27))
    h_size, h_lines, h_step = _fit_text_block(
        draw, headline, language, max_text_w, headline_max_h, start_size=68 if is_tall else 64, min_size=36, bold=True, line_spacing=1.28
    )
    y = headline_top
    for line in h_lines:
        if y + h_step > footer_divider_y - 32:
            break
        _draw_text(base, draw, (margin, y), line, language=language, size=h_size, bold=True, fill=(248, 250, 252, 255))
        y += h_step

    y += 32
    summary_bottom_limit = (height - 360) if is_tall else (footer_divider_y - 28)
    summary_max_h = max(0, summary_bottom_limit - y)
    if summary and summary_max_h >= 28:
        s_size, s_lines, s_step = _fit_text_block(
            draw, summary, language, max_text_w, summary_max_h, start_size=36, min_size=24, bold=False, line_spacing=1.38
        )
        for line in s_lines:
            if y + s_step > summary_bottom_limit + 4:
                break
            _draw_text(base, draw, (margin, y), line, language=language, size=s_size, bold=False, fill=(203, 213, 225, 255))
            y += s_step

    draw.line([(margin, footer_divider_y), (width - margin, footer_divider_y)], fill=(148, 163, 184, 90), width=2)
    bw = _measure_text_width(draw, brand_name, "en", 26, True)
    footer_max_w = max(200, int(width - margin * 2 - bw - 32))
    label_suffix = ""
    if is_illustrative and not visual_label_ta:
        label_suffix = " (விளக்கப் படம்)" if language == "ta" else " (Editorial card)"
    src_line = f"Source: {source_label}{label_suffix}"
    if image_credit and image_credit.strip() not in src_line:
        safe_src = _truncate_to_width(draw, src_line, language, 22, False, footer_max_w)
        safe_credit = _truncate_to_width(draw, f"Credit: {image_credit.strip()}", "en", 19, False, footer_max_w)
        _draw_text(base, draw, (margin, footer_y - 4), safe_src, language=language, size=22, bold=False, fill=(203, 213, 225, 255))
        _draw_text(base, draw, (margin, footer_y + 28), safe_credit, language="en", size=19, bold=False, fill=(148, 163, 184, 240))
    else:
        safe_src = _truncate_to_width(draw, src_line, language, 23, False, footer_max_w)
        _draw_text(base, draw, (margin, footer_y), safe_src, language=language, size=23, bold=False, fill=(148, 163, 184, 255))
    _draw_text(base, draw, (int(width - margin - bw), footer_y), brand_name, language="en", size=26, bold=True, fill=accent_rgb + (255,))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(output_path, format="PNG", optimize=True)
    return output_path


# ---------------------------------------------------------------------------
# Full-Screen Cinematic News Mode (1080x1920 full-bleed photo composition)
# ---------------------------------------------------------------------------

_MANDATORY_LICENSE_TOKENS = (
    "cc-by",
    "cc by",
    "creative commons",
    "attribution",
    "by-sa",
    "by-nc",
    "by-nd",
    "©",
    "copyright",
    "wikimedia",
    "wikipedia",
    "reuters",
    "associated press",
    "ap photo",
    "afp",
    "pti",
    "ani",
    "getty",
    "epa",
    "shutterstock",
    "alamy",
)

_NON_MANDATORY_CREDIT_PREFIXES = (
    "open graph",
    "twitter card",
    "schema.org",
    "publisher meta",
    "verified source",
    "editorial",
)


def has_mandatory_license_attribution(
    *,
    image_license: str = "",
    image_credit: str = "",
    license_url: str = "",
    requires_attribution: bool = False,
) -> bool:
    """
    Return True when image licensing/copyright terms require visible on-screen credit.
    Plain publisher names (kept internally) and auto-extracted OpenGraph labels do not
    require plastering a source bar across the full-screen news photograph.
    """
    if requires_attribution:
        return True
    lic_low = f"{image_license or ''} {license_url or ''}".strip().lower()
    cred_low = str(image_credit or "").strip().lower()
    if any(tok in lic_low for tok in _MANDATORY_LICENSE_TOKENS):
        return True
    if lic_low and any(k in lic_low for k in ("creativecommons.org/licenses/by",)):
        return True
    if cred_low and not any(cred_low.startswith(p) for p in _NON_MANDATORY_CREDIT_PREFIXES):
        if any(tok in cred_low for tok in _MANDATORY_LICENSE_TOKENS):
            return True
    return False


def _feather_vertical_edges(img: Image.Image, feather_px: int = 34) -> Image.Image:
    """Softly feather the top and bottom edges of a foreground photo for seamless extension blending."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    eff = max(0, min(feather_px, h // 6))
    if eff <= 0:
        return rgba
    alpha = rgba.getchannel("A")
    px = alpha.load()
    if px is None:
        return rgba
    for y in range(eff):
        t = y / float(eff)
        # Smoothstep curve for natural vignette blend into blurred background extension
        factor = t * t * (3.0 - 2.0 * t)
        a_val = int(round(255 * factor))
        for x in range(w):
            px[x, y] = min(px[x, y], a_val)
        by = h - 1 - y
        for x in range(w):
            px[x, by] = min(px[x, by], a_val)
    rgba.putalpha(alpha)
    return rgba


def fit_photo_fullscreen_cinematic(
    img: Image.Image,
    target_w: int = TARGET_WIDTH,
    target_h: int = TARGET_HEIGHT,
    *,
    focus_y: float = 0.36,
    max_crop_ratio: float = 1.55,
) -> tuple[Image.Image, str]:
    """
    Fill a vertical 9:16 (1080x1920) frame with the news photograph while preserving
    proportions and important subjects:
      - Portrait / near-vertical images (ratio_mismatch <= max_crop_ratio): proportional
        subject-biased cover crop filling the entire canvas cleanly ('cover_crop').
      - Landscape / wide images where aggressive cover cropping would cut off subjects:
        full-bleed Gaussian-blurred, subtly darkened extension of the exact same photo
        behind the proportionally fitted sharp foreground photograph positioned in the
        upper visual window with softly feathered edges ('blurred_extension').
    """
    rgba = img.convert("RGBA")
    sw, sh = max(1, rgba.width), max(1, rgba.height)
    src_ratio = sw / sh
    target_ratio = target_w / max(1, target_h)
    ratio_mismatch = max(src_ratio / target_ratio, target_ratio / src_ratio)

    if ratio_mismatch <= max_crop_ratio:
        return _cover_crop(rgba, target_w, target_h, focus_y=focus_y), "cover_crop"

    # Full-bleed blurred background extension from the exact same image (no black bars or borders)
    bg_blur = _cover_crop(rgba, target_w, target_h, focus_y=0.42).filter(ImageFilter.GaussianBlur(radius=38))
    dim = Image.new("RGBA", (target_w, target_h), (6, 10, 18, 118))
    canvas = Image.alpha_composite(bg_blur, dim)

    # Fit sharp foreground proportionally spanning full width (never stretched or cropped off)
    fg_scale = min(target_w / sw, (target_h * 0.62) / sh)
    fg_w = max(1, int(round(sw * fg_scale)))
    fg_h = max(1, int(round(sh * fg_scale)))
    fg = rgba.resize((fg_w, fg_h), Image.Resampling.LANCZOS)
    fg = _feather_vertical_edges(fg, feather_px=34)

    # Anchor foreground slightly above midline so upper subject shines above the headline/subtitle scrim
    pos_x = (target_w - fg_w) // 2
    max_y = max(0, int(target_h * 0.50) - fg_h // 2)
    pos_y = max(int(target_h * 0.14), min(max_y, int(target_h * 0.18)))
    canvas.alpha_composite(fg, (pos_x, pos_y))
    return canvas, "blurred_extension"


def _apply_cinematic_gradient_scrims(overlay: Image.Image) -> None:
    """
    Paint smooth dark gradient scrims directly onto the transparent overlay layer:
      - Subtle top gradient (0..300px) for crisp top-left Isma NEWS logo contrast
      - Rich bottom cinematic gradient (40%..100%) for Tamil headline, subtitles & CTA
    """
    w, h = overlay.size
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = ImageDraw.Draw(grad)

    # Top scrim: gentle 0 -> 145 alpha fading out smoothly by y=310
    top_end = int(h * 0.165)
    for y in range(top_end):
        t = 1.0 - (y / float(max(1, top_end)))
        a = int(round(145 * (t * t)))
        if a > 0:
            px.line([(0, y), (w, y)], fill=(4, 8, 16, a))

    # Bottom scrim: smooth eased ramp from 40% height to bottom edge
    bot_start = int(h * 0.40)
    span = max(1, h - bot_start)
    for y in range(bot_start, h):
        t = (y - bot_start) / float(span)
        # Stronger hold through headline/subtitle/CTA band while keeping top half crystal clear
        eased = t * t * (3.0 - 2.0 * t)
        a = int(round(232 * min(1.0, 0.12 + 0.92 * eased) * min(1.0, t * 2.1)))
        px.line([(0, y), (w, y)], fill=(5, 9, 18, max(0, min(236, a))))

    overlay.alpha_composite(grad)


def render_cinematic_photo_layer(
    output_path: Path,
    *,
    design: dict[str, Any],
    scene_index: int = 1,
    background_image_path: Path | None = None,
    category_label: str = "",
    language: str = "ta",
    oversample: float = 1.08,
) -> tuple[Path, bool, tuple[int, int], str]:
    """
    Render a full-bleed vertical 1080x1920 (oversampled for smooth Ken Burns motion)
    photograph layer with zero boxed margins or borders.
    Returns (path, used_real_photo, source_dimensions, fit_mode).
    """
    os_scale = max(1.0, min(1.25, float(oversample)))
    out_w = max(TARGET_WIDTH, int(round(TARGET_WIDTH * os_scale)) // 2 * 2)
    out_h = max(TARGET_HEIGHT, int(round(TARGET_HEIGHT * os_scale)) // 2 * 2)

    used_real_photo = False
    src_dims = (0, 0)
    fit_mode = "editorial_backdrop"
    safe_path = (
        background_image_path
        if (background_image_path and background_image_path.exists() and not _is_rendered_image_path(background_image_path))
        else None
    )

    if safe_path is not None:
        try:
            with Image.open(safe_path) as raw_img:
                oriented = ImageOps.exif_transpose(raw_img)
                src_dims = (oriented.width, oriented.height)
                composed, fit_mode = fit_photo_fullscreen_cinematic(
                    oriented,
                    out_w,
                    out_h,
                    focus_y=0.36,
                    max_crop_ratio=1.55,
                )
            used_real_photo = True
            canvas = composed.convert("RGB")
        except Exception:
            canvas = _draw_broadcast_backdrop(out_w, out_h, design, scene_index).convert("RGB")
            used_real_photo = False
            fit_mode = "editorial_backdrop"
    else:
        canvas = _draw_broadcast_backdrop(out_w, out_h, design, scene_index).convert("RGB")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="PNG")
    return output_path, used_real_photo, src_dims, fit_mode


def render_cinematic_overlay_layer(
    output_path: Path,
    *,
    headline: str,
    supporting_text: str = "",
    language: str = "ta",
    design: dict[str, Any],
    logo_path: Path | None = None,
    category_label: str = "",
    mandatory_credit: str = "",
    visual_label_ta: str = "",
    is_breaking: bool = False,
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> Path:
    """
    Render the minimalist Full-Screen Cinematic News Mode transparent overlay:
      - Smooth top & bottom dark gradient scrims for readability
      - Compact Isma NEWS logo in the top-left corner (no wide header bar/borders)
      - Optional LIVE pill strictly for verified breaking news
      - Compact category tag + bold Tamil headline over the bottom scrim
      - Optional discreet mandatory copyright/licensing attribution (no unnecessary source banner)
      - Minimal thin progress bar track clearing Instagram Reels bottom chrome
    """
    accent = hex_to_rgb(design.get("accent_color", "#1259E8"), (18, 89, 232))
    text_rgb = hex_to_rgb(design.get("text_color", "#FFFFFF"), (255, 255, 255))
    muted_rgb = hex_to_rgb(design.get("muted_color", "#CBD5E1"), (203, 213, 225))
    brand_name = str(design.get("brand_name") or "Isma NEWS").strip() or "Isma NEWS"
    margin_x = SAFE_MARGIN_LEFT
    max_w = CONTENT_WIDTH_IG  # Clears Instagram right action rail safely

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    _apply_cinematic_gradient_scrims(layer)
    draw = ImageDraw.Draw(layer)

    # Top-left Isma NEWS brand mark (logo + compact wordmark, zero heavy box/border)
    logo_y = CINEMATIC_LOGO_TOP
    logo_size = CINEMATIC_LOGO_SIZE
    text_x = margin_x
    if logo_path and logo_path.exists():
        _paste_rounded_logo(layer, logo_path, (margin_x, logo_y), logo_size)
        text_x = margin_x + logo_size + 18
    brand_line = brand_name if len(brand_name) <= 18 else "Isma NEWS"
    _draw_text_shadow(
        layer,
        draw,
        (text_x + 2, logo_y + 18),
        brand_line,
        language="en",
        size=34,
        bold=True,
        fill=(255, 255, 255, 248),
    )

    # Top-right: LIVE badge strictly for confirmed breaking stories, or discreet visual label
    if is_breaking:
        pill_label = "LIVE"
        pill_w = 104
        px1 = width - margin_x
        px0 = px1 - pill_w
        py0 = logo_y + 14
        draw.rounded_rectangle([px0, py0, px1, py0 + 44], radius=10, fill=(220, 38, 38, 238))
        draw.ellipse([px0 + 16, py0 + 15, px0 + 28, py0 + 27], fill=(255, 255, 255, 255))
        _draw_text(layer, draw, (px0 + 36, py0 + 9), pill_label, language="en", size=22, bold=True, fill=(255, 255, 255, 255))
    elif visual_label_ta and visual_label_ta.strip():
        vl_text = visual_label_ta.strip()[:24]
        vl_lang = "ta" if any("\u0B80" <= ch <= "\u0BFF" for ch in vl_text) else "en"
        vl_w = int(_measure_text_width(draw, vl_text, vl_lang, 20, True)) + 26
        vx1 = width - margin_x
        vx0 = vx1 - vl_w
        vy0 = logo_y + 16
        draw.rounded_rectangle([vx0, vy0, vx1, vy0 + 38], radius=8, fill=(8, 12, 22, 165))
        _draw_text(layer, draw, (vx0 + 13, vy0 + 6), vl_text, language=vl_lang, size=20, bold=True, fill=(241, 245, 249, 238))

    # Compact category accent label right above bold headline
    cat_y = CINEMATIC_CATEGORY_TOP
    badge_text = (
        localize_category_badge(category_label, language=language, template_id=design.get("template_id", ""))
        if category_label
        else ""
    )
    if badge_text:
        accent_bar_fill = (220, 38, 38, 255) if is_breaking else accent + (255,)
        draw.rectangle([margin_x, cat_y + 4, margin_x + 6, cat_y + 34], fill=accent_bar_fill)
        cat_disp = _truncate_to_width(draw, badge_text.upper() if language == "en" else badge_text, language, 26, True, max_w - 28)
        _draw_text_shadow(
            layer,
            draw,
            (margin_x + 18, cat_y),
            cat_disp,
            language=language,
            size=26,
            bold=True,
            fill=(255, 255, 255, 240) if not is_breaking else (254, 202, 202, 255),
        )

    # Bold Tamil headline anchored cleanly over dark bottom gradient (no box border)
    hy0, hy1 = CINEMATIC_HEADLINE_ZONE
    h_start = min(64, int(design.get("headline_font_size", 58)))
    h_size, h_lines, h_step = _fit_text_block(
        draw,
        headline.strip(),
        language,
        max_w,
        hy1 - hy0,
        start_size=h_start,
        min_size=34,
        bold=True,
        line_spacing=1.28 if language in ("ta", "hi") else 1.18,
    )
    y = hy0
    for line in h_lines[:3]:
        if y + h_step > hy1 + 12:
            break
        _draw_text_shadow(
            layer,
            draw,
            (margin_x, y),
            line,
            language=language,
            size=h_size,
            bold=True,
            fill=text_rgb + (255,),
        )
        y += h_step

    # Optional concise supporting line only when distinct from headline
    sup_clean = supporting_text.strip()
    if sup_clean and sup_clean != headline.strip():
        sy0, sy1 = CINEMATIC_SUPPORT_ZONE
        s_y = max(y + 8, sy0)
        s_max_h = max(0, sy1 - s_y)
        if s_max_h >= 28:
            s_size, s_lines, _s_step = _fit_text_block(
                draw,
                sup_clean,
                language,
                max_w,
                s_max_h,
                start_size=30,
                min_size=24,
                bold=False,
                line_spacing=1.28,
            )
            if s_lines:
                _draw_text_shadow(
                    layer,
                    draw,
                    (margin_x, s_y),
                    s_lines[0],
                    language=language,
                    size=s_size,
                    bold=False,
                    fill=muted_rgb + (242,),
                )

    # Discreet mandatory copyright/license credit ONLY when legally required
    mc = str(mandatory_credit or "").strip()
    if mc:
        cy0, _cy1 = CINEMATIC_CREDIT_ZONE
        mc_lang = "ta" if any("\u0B80" <= ch <= "\u0BFF" for ch in mc) else "en"
        mc_disp = _truncate_to_width(draw, mc[:84], mc_lang, 20, False, max_w)
        _draw_text_shadow(
            layer,
            draw,
            (margin_x, cy0),
            mc_disp,
            language=mc_lang,
            size=20,
            bold=False,
            fill=(203, 213, 225, 210),
        )

    # Thin minimal progress bar background track clearing IG bottom chrome
    py0, py1 = CINEMATIC_PROGRESS_BAR
    draw.rounded_rectangle([margin_x, py0, width - SAFE_MARGIN_RIGHT, py1], radius=3, fill=(255, 255, 255, 58))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(output_path, format="PNG")
    return output_path


def render_cinematic_cta_overlay_layer(
    output_path: Path,
    *,
    language: str = "ta",
    design: dict[str, Any],
    width: int = TARGET_WIDTH,
    height: int = TARGET_HEIGHT,
) -> Path:
    """
    Render a clean translucent follow CTA pill directly over the live full-screen
    news photograph (replaces legacy text-only closing outro cards).
    """
    accent = hex_to_rgb(design.get("accent_color", "#1259E8"), (18, 89, 232))
    handle = str(design.get("instagram_handle") or DEFAULT_INSTAGRAM_HANDLE).strip() or DEFAULT_INSTAGRAM_HANDLE
    cta_prefix = (
        str(design.get("closing_cta_text") or OUTRO_CTA_LINE1_TA).strip()
        if language == "ta"
        else "Follow for more news"
    )
    cta_text = f"{cta_prefix} · {handle}" if handle not in cta_prefix else cta_prefix
    cta_lang = "ta" if any("\u0B80" <= ch <= "\u0BFF" for ch in cta_text) else "en"

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cy0, cy1 = CINEMATIC_CTA_ZONE
    pill_h = max(56, cy1 - cy0)
    font_sz = 28 if cta_lang == "ta" else 29
    text_w = _measure_text_width(draw, cta_text, cta_lang, font_sz, True)
    pill_w = min(CONTENT_WIDTH_IG, int(text_w) + 56)
    px0 = SAFE_MARGIN_LEFT
    px1 = px0 + pill_w

    draw.rounded_rectangle(
        [px0, cy0, px1, cy0 + pill_h],
        radius=pill_h // 2,
        fill=(accent[0], accent[1], accent[2], 232),
    )
    disp = _truncate_to_width(draw, cta_text, cta_lang, font_sz, True, pill_w - 40)
    tw = _measure_text_width(draw, disp, cta_lang, font_sz, True)
    _draw_text(
        layer,
        draw,
        (int(px0 + (pill_w - tw) / 2), cy0 + (pill_h - font_sz) // 2 - 4),
        disp,
        language=cta_lang,
        size=font_sz,
        bold=True,
        fill=(255, 255, 255, 255),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(output_path, format="PNG")
    return output_path


def _draw_text_shadow(
    layer: Image.Image,
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    *,
    language: str,
    size: int,
    bold: bool,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw crisp text with subtle dark offset shadow for legibility over full-screen photos."""
    x, y = xy
    _draw_text(layer, draw, (x + 2, y + 3), text, language=language, size=size, bold=bold, fill=(0, 0, 0, 175))
    _draw_text(layer, draw, (x, y), text, language=language, size=size, bold=bold, fill=fill)
