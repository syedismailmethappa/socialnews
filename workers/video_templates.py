"""
Shared broadcast video template configurations and safe-area layout geometry
for NewsPilot AI vertical Reels (1080x1920, 9:16, 30 FPS).

Used by:
  - workers/renderer_utils.py (Pillow layered news plate & closing card rendering)
  - workers/video_worker.py (FFmpeg motion overlays, progress bar, ASS subtitle styling)
  - workers/tts_provider.py (ASS subtitle safe-area formatting & word highlighting)
  - backend/apps/videos/urls.py (API template catalog & validation)

All coordinates are strictly validated against Instagram Reels safe zones so
branding, badges, headlines, supporting copy, subtitles, source attribution,
and progress indicators never overlap each other or platform UI controls.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
TARGET_FPS = 30

# Dedicated horizontal & vertical safe-area bounds (px on 1080x1920 canvas)
SAFE_MARGIN_LEFT = 64
SAFE_MARGIN_RIGHT = 64
SAFE_MARGIN_RIGHT_IG = 132  # Clears IG Reels like/comment/share rail below y=1100
CONTENT_WIDTH = TARGET_WIDTH - SAFE_MARGIN_LEFT - SAFE_MARGIN_RIGHT  # 952px
CONTENT_WIDTH_IG = TARGET_WIDTH - SAFE_MARGIN_LEFT - SAFE_MARGIN_RIGHT_IG  # 884px

# Explicit non-overlapping vertical bands on 1080x1920
ZONE_TOP_BAR = (84, 168)          # Channel logo + name + LIVE/date tag
ZONE_BADGE_ROW = (196, 258)       # Animated category badge + date
ZONE_HEADLINE_HOOK = (700, 1020)  # Opening hook main headline (56-76px)
ZONE_HEADLINE_BODY = (660, 960)   # Story scene headline (44-60px)
ZONE_SUPPORT_HOOK = (1044, 1216)  # Hook subheadline / teaser
ZONE_SUPPORT_BODY = (988, 1228)   # Story scene supporting text (32-44px)
ZONE_SUBTITLE_SAFE = (1288, 1548) # Dedicated 2-line subtitle box (never overlaps headline/lower-third)
ZONE_ATTRIBUTION = (1600, 1686)   # Lower-third source credit + photo credit
ZONE_PROGRESS_BAR = (1712, 1720)  # Animated horizontal progress bar (clears IG bottom chrome)

# Allowed subtitle vertical offsets (MarginV from bottom of 1920px frame)
SUBTITLE_POSITION_MARGIN_V = {
    "upper_safe": 560,   # top of subtitle around y~1260-1360
    "middle_safe": 430,  # default lower-middle safe zone (y~1360-1490)
    "lower_safe": 350,   # lower safe zone, still well above source attribution at y=1600
}

ALLOWED_TRANSITIONS = ("crossfade", "slide", "fade", "cut")

CLOSING_CTA_BY_LANG = {
    "en": "Follow for daily news updates",
    "ta": "தினசரி செய்தி புதுப்பிப்புகளுக்கு பின்தொடரவும்",
    "hi": "दैनिक समाचार अपडेट के लिए फ़ॉलो करें",
}

BADGE_DEFAULT_BY_LANG = {
    "en": "VERIFIED UPDATE",
    "ta": "சரிபார்க்கப்பட்ட செய்தி",
    "hi": "सत्यापित समाचार",
}

BREAKING_BADGE_BY_LANG = {
    "en": "BREAKING NEWS",
    "ta": "முக்கிய செய்தி",
    "hi": "ब्रेकिंग न्यूज़",
}


@dataclass(frozen=True)
class VideoTemplateConfig:
    id: str
    name: str
    description: str
    primary_color: str          # Main dark base / scrim tint
    secondary_color: str        # Gradient deep stop / panel surface
    accent_color: str           # Badge, progress bar, accent bars, keyword highlight
    text_color: str             # Primary headline & body color
    muted_color: str            # Date, metadata, source credit label
    badge_text_color: str       # Text rendered inside accent badge
    subtitle_bg_color: str      # Dark semi-transparent subtitle box
    subtitle_bg_alpha: int      # 0..255 Pillow / ASS background opacity
    gradient_style: str         # diagonal | vertical | vignette | editorial | tech_grid | finance
    default_badge: str
    headline_font_size: int     # Main hook headline (56-76px)
    scene_title_font_size: int  # Body scene headline (44-60px)
    supporting_font_size: int   # Body supporting copy (32-44px)
    subtitle_font_size: int     # Subtitles (42-54px)
    badge_font_size: int        # Category badge & labels (24-32px)
    line_spacing_mult: float    # Extra vertical breathing room for Indic scripts

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


VIDEO_TEMPLATES: dict[str, VideoTemplateConfig] = {
    "breaking_news": VideoTemplateConfig(
        id="breaking_news",
        name="Breaking News",
        description="Urgent red, crisp white, and obsidian broadcast look with high-contrast ticker accents.",
        primary_color="#0B0D12",
        secondary_color="#230A0D",
        accent_color="#DC2626",
        text_color="#FFFFFF",
        muted_color="#E2E8F0",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#090A0F",
        subtitle_bg_alpha=205,
        gradient_style="diagonal",
        default_badge="BREAKING NEWS",
        headline_font_size=70,
        scene_title_font_size=54,
        supporting_font_size=36,
        subtitle_font_size=48,
        badge_font_size=28,
        line_spacing_mult=1.24,
    ),
    "modern_news": VideoTemplateConfig(
        id="modern_news",
        name="Modern News",
        description="Clean broadcast navy blue, crisp white typography, and electric blue accents.",
        primary_color="#0B1933",
        secondary_color="#071022",
        accent_color="#3B82F6",
        text_color="#F8FAFC",
        muted_color="#CBD5E1",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#060D1B",
        subtitle_bg_alpha=198,
        gradient_style="vertical",
        default_badge="NEWS BRIEFING",
        headline_font_size=68,
        scene_title_font_size=52,
        supporting_font_size=36,
        subtitle_font_size=46,
        badge_font_size=26,
        line_spacing_mult=1.26,
    ),
    "tamil_news": VideoTemplateConfig(
        id="tamil_news",
        name="Tamil News",
        description="Deep royal blue and warm gold broadcast styling tuned for Tamil Unicode readability.",
        primary_color="#0A1E3F",
        secondary_color="#051126",
        accent_color="#F59E0B",
        text_color="#FFFBEB",
        muted_color="#FDE68A",
        badge_text_color="#0A1E3F",
        subtitle_bg_color="#050F21",
        subtitle_bg_alpha=210,
        gradient_style="editorial",
        default_badge="தமிழ் செய்தி",
        headline_font_size=62,
        scene_title_font_size=48,
        supporting_font_size=34,
        subtitle_font_size=44,
        badge_font_size=26,
        line_spacing_mult=1.38,
    ),
    "cinematic_news": VideoTemplateConfig(
        id="cinematic_news",
        name="Cinematic News",
        description="Charcoal and pure white editorial documentary look with soft atmospheric vignette.",
        primary_color="#141619",
        secondary_color="#0B0C0E",
        accent_color="#E2E8F0",
        text_color="#FFFFFF",
        muted_color="#94A3B8",
        badge_text_color="#0F1115",
        subtitle_bg_color="#0C0D10",
        subtitle_bg_alpha=200,
        gradient_style="vignette",
        default_badge="SPECIAL REPORT",
        headline_font_size=68,
        scene_title_font_size=52,
        supporting_font_size=36,
        subtitle_font_size=46,
        badge_font_size=26,
        line_spacing_mult=1.26,
    ),
    "technology_news": VideoTemplateConfig(
        id="technology_news",
        name="Technology News",
        description="Dark slate blue and luminous cyan framing with subtle geometric grid accents.",
        primary_color="#061426",
        secondary_color="#030A14",
        accent_color="#06B6D4",
        text_color="#F0F9FF",
        muted_color="#7DD3FC",
        badge_text_color="#041322",
        subtitle_bg_color="#030A16",
        subtitle_bg_alpha=205,
        gradient_style="tech_grid",
        default_badge="TECH UPDATE",
        headline_font_size=66,
        scene_title_font_size=50,
        supporting_font_size=36,
        subtitle_font_size=46,
        badge_font_size=26,
        line_spacing_mult=1.26,
    ),
    "business_news": VideoTemplateConfig(
        id="business_news",
        name="Business News",
        description="Executive deep navy and emerald green market-desk layout with clean ruled lines.",
        primary_color="#071A24",
        secondary_color="#041016",
        accent_color="#10B981",
        text_color="#F8FAFC",
        muted_color="#A7F3D0",
        badge_text_color="#041712",
        subtitle_bg_color="#040E13",
        subtitle_bg_alpha=205,
        gradient_style="finance",
        default_badge="MARKETS & BUSINESS",
        headline_font_size=66,
        scene_title_font_size=50,
        supporting_font_size=36,
        subtitle_font_size=46,
        badge_font_size=26,
        line_spacing_mult=1.26,
    ),
}

DEFAULT_TEMPLATE_ID = "modern_news"


def list_video_templates() -> list[dict[str, Any]]:
    return [tpl.to_dict() for tpl in VIDEO_TEMPLATES.values()]


def resolve_video_template(template_id: str | None = None, language: str = "en") -> VideoTemplateConfig:
    cleaned = (template_id or "").strip().lower()
    if cleaned in VIDEO_TEMPLATES:
        return VIDEO_TEMPLATES[cleaned]
    if (language or "").lower() == "ta":
        return VIDEO_TEMPLATES["tamil_news"]
    return VIDEO_TEMPLATES[DEFAULT_TEMPLATE_ID]


def hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (11, 25, 51)) -> tuple[int, int, int]:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        return fallback
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return fallback


def rgb_to_ass_color(rgb: tuple[int, int, int], alpha_byte: int = 0) -> str:
    """Convert (R, G, B) + ASS transparency byte (0x00 opaque .. 0xFF transparent) to &HAABBGGRR."""
    r, g, b = [max(0, min(255, int(c))) for c in rgb]
    a = max(0, min(255, int(alpha_byte)))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def hex_to_ass_bgr(hex_color: str, fallback: tuple[int, int, int] = (59, 130, 246)) -> str:
    """Return ASS inline override color tag value &HBBGGRR&."""
    r, g, b = hex_to_rgb(hex_color, fallback)
    return f"&H{b:02X}{g:02X}{r:02X}&"


def resolve_effective_design(
    template_id: str | None,
    design_settings: dict[str, Any] | None,
    brand_kit: dict[str, Any] | None,
    language: str = "en",
) -> dict[str, Any]:
    """Merge template defaults + optional workspace Brand Kit + per-project design overrides safely."""
    tpl = resolve_video_template(template_id, language=language)
    ds = design_settings or {}
    bk = brand_kit or {}
    lang = (language or "en").lower()

    def _clamp_int(val: Any, low: int, high: int, default: int) -> int:
        try:
            return max(low, min(high, int(round(float(val)))))
        except (TypeError, ValueError):
            return default

    def _clamp_float(val: Any, low: float, high: float, default: float) -> float:
        try:
            return max(low, min(high, float(val)))
        except (TypeError, ValueError):
            return default

    def _valid_hex(val: Any, fallback: str) -> str:
        raw = str(val or "").strip()
        if raw.startswith("#") and len(raw) in (4, 7):
            try:
                int(raw[1:], 16)
                return raw.upper()
            except ValueError:
                pass
        return fallback

    subtitle_pos = str(ds.get("subtitle_position") or "middle_safe").strip().lower()
    if subtitle_pos not in SUBTITLE_POSITION_MARGIN_V:
        subtitle_pos = "middle_safe"
    default_margin_v = SUBTITLE_POSITION_MARGIN_V[subtitle_pos]
    margin_v = _clamp_int(ds.get("subtitle_margin_v"), 330, 620, default_margin_v)

    transition_style = str(ds.get("transition_style") or "crossfade").strip().lower()
    if transition_style not in ALLOWED_TRANSITIONS:
        transition_style = "crossfade"

    # Keep Indic default font sizes slightly compact so Tamil/Hindi wrap elegantly
    indic_scale = 0.92 if lang in ("ta", "hi") else 1.0
    default_headline = int(round(tpl.headline_font_size * indic_scale))
    default_scene_title = int(round(tpl.scene_title_font_size * indic_scale))
    default_support = int(round(tpl.supporting_font_size * indic_scale))
    default_sub = int(round(tpl.subtitle_font_size * (0.94 if lang in ("ta", "hi") else 1.0)))

    return {
        "template_id": tpl.id,
        "template_name": tpl.name,
        "gradient_style": tpl.gradient_style,
        "primary_color": _valid_hex(ds.get("primary_color"), tpl.primary_color),
        "secondary_color": _valid_hex(ds.get("secondary_color"), tpl.secondary_color),
        "accent_color": _valid_hex(ds.get("accent_color"), tpl.accent_color),
        "text_color": _valid_hex(ds.get("text_color"), tpl.text_color),
        "muted_color": _valid_hex(ds.get("muted_color"), tpl.muted_color),
        "badge_text_color": tpl.badge_text_color,
        "subtitle_bg_color": tpl.subtitle_bg_color,
        "subtitle_bg_alpha": tpl.subtitle_bg_alpha,
        "default_badge": BREAKING_BADGE_BY_LANG.get(lang, tpl.default_badge) if tpl.id == "breaking_news" else (
            tpl.default_badge if tpl.id == "tamil_news" and lang == "ta" else BADGE_DEFAULT_BY_LANG.get(lang, tpl.default_badge)
        ),
        "brand_name": str(ds.get("brand_name") or bk.get("brand_name") or "NewsPilot AI").strip()[:48],
        "instagram_handle": str(ds.get("instagram_handle") or bk.get("instagram_username") or "").strip()[:48],
        "brand_logo_url": str(ds.get("brand_logo_url") or bk.get("logo_url") or "").strip(),
        "headline_font_size": _clamp_int(ds.get("headline_font_size"), 52, 76, default_headline),
        "scene_title_font_size": _clamp_int(ds.get("scene_title_font_size"), 44, 60, default_scene_title),
        "supporting_font_size": _clamp_int(ds.get("supporting_font_size"), 30, 44, default_support),
        "subtitle_font_size": _clamp_int(ds.get("subtitle_font_size"), 38, 54, default_sub),
        "badge_font_size": _clamp_int(ds.get("badge_font_size"), 24, 32, tpl.badge_font_size),
        "line_spacing_mult": max(tpl.line_spacing_mult, 1.38 if lang in ("ta", "hi") else 1.24),
        "subtitle_position": subtitle_pos,
        "subtitle_margin_v": margin_v,
        "subtitle_highlight_enabled": bool(ds.get("subtitle_highlight_enabled", True)),
        "transition_style": transition_style,
        "narration_speed": _clamp_float(ds.get("narration_speed"), 0.8, 1.25, 1.0),
        "background_music_url": str(ds.get("background_music_url") or "").strip(),
        "background_music_volume": _clamp_float(ds.get("background_music_volume"), 0.0, 0.30, 0.09),
        "background_image_url": str(ds.get("background_image_url") or "").strip(),
        "include_closing_card": bool(ds.get("include_closing_card", True)),
        "closing_cta_text": str(ds.get("closing_cta_text") or CLOSING_CTA_BY_LANG.get(lang, CLOSING_CTA_BY_LANG["en"])).strip()[:80],
        "scene_image_overrides": ds.get("scene_image_overrides") if isinstance(ds.get("scene_image_overrides"), dict) else {},
    }
