"""
Broadcast video template catalog and design-settings sanitizer for Django APIs.
Mirrors workers/video_templates.py so backend Docker builds stay self-contained.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

DEFAULT_BRAND_NAME = "ISMA TAMIL NEWS"
ALLOWED_TRANSITIONS = {"crossfade", "slide", "fade", "cut"}
ALLOWED_SUBTITLE_POSITIONS = {"upper_safe", "middle_safe", "lower_safe"}
ALLOWED_SUBTITLE_STYLES = {"clean_box", "minimal_shadow", "high_contrast"}
ALLOWED_INTRO_OUTRO_STYLES = {"broadcast_sting", "minimal_fade", "none"}
LAYOUT_MODE_CINEMATIC = "cinematic_fullscreen"
LAYOUT_MODE_LEGACY = "classic_boxed"
DEFAULT_LAYOUT_MODE = LAYOUT_MODE_CINEMATIC
ALLOWED_LAYOUT_MODES = {LAYOUT_MODE_CINEMATIC, LAYOUT_MODE_LEGACY}

CATEGORY_BADGES_BY_LANG: dict[str, dict[str, str]] = {
    "breaking": {"en": "BREAKING NEWS", "ta": "முக்கிய செய்தி", "hi": "ब्रेकिंग न्यूज़"},
    "news": {"en": "NEWS UPDATE", "ta": "செய்தி புதுப்பிப்பு", "hi": "समाचार अपडेट"},
    "daily_recap": {"en": "DAILY RECAP", "ta": "இன்றைய முக்கிய செய்திகள்", "hi": "दैनिक समाचार सार"},
    "general": {"en": "TOP STORY", "ta": "முதன்மைச் செய்தி", "hi": "प्रमुख खबर"},
    "technology": {"en": "TECH UPDATE", "ta": "தொழில்நுட்பம்", "hi": "टेक अपडेट"},
    "tech": {"en": "TECH UPDATE", "ta": "தொழில்நுட்பம்", "hi": "टेक अपडेट"},
    "ai": {"en": "AI & TECH", "ta": "செயற்கை நுண்ணறிவு", "hi": "एआई और टेक"},
    "science": {"en": "SCIENCE", "ta": "அறிவியல்", "hi": "विज्ञान"},
    "business": {"en": "BUSINESS", "ta": "வணிகம்", "hi": "व्यापार"},
    "finance": {"en": "FINANCE", "ta": "நிதிச் செய்திகள்", "hi": "वित्त समाचार"},
    "economy": {"en": "ECONOMY", "ta": "பொருளாதாரம்", "hi": "अर्थव्यवस्था"},
    "markets": {"en": "MARKETS", "ta": "பங்குச் சந்தை", "hi": "बाज़ार"},
    "politics": {"en": "POLITICS", "ta": "அரசியல்", "hi": "राजनीति"},
    "world": {"en": "WORLD NEWS", "ta": "உலக செய்திகள்", "hi": "विश्व समाचार"},
    "india": {"en": "INDIA NEWS", "ta": "இந்தியச் செய்திகள்", "hi": "भारत समाचार"},
    "national": {"en": "NATIONAL", "ta": "தேசியச் செய்திகள்", "hi": "राष्ट्रीय"},
    "tamil_nadu": {"en": "TAMIL NADU", "ta": "தமிழ்நாடு", "hi": "तमिलनाडु"},
    "tamilnadu": {"en": "TAMIL NADU", "ta": "தமிழ்நாடு", "hi": "तमिलनाडु"},
    "sports": {"en": "SPORTS", "ta": "விளையாட்டு", "hi": "खेल"},
    "cricket": {"en": "SPORTS", "ta": "விளையாட்டு", "hi": "खेल"},
    "odi": {"en": "SPORTS", "ta": "விளையாட்டு", "hi": "खेल"},
    "t20": {"en": "SPORTS", "ta": "விளையாட்டு", "hi": "खेल"},
    "ipl": {"en": "SPORTS", "ta": "விளையாட்டு", "hi": "खेल"},
    "football": {"en": "SPORTS", "ta": "விளையாட்டு", "hi": "खेल"},
    "entertainment": {"en": "ENTERTAINMENT", "ta": "பொழுதுபோக்கு", "hi": "मनोरंजन"},
    "health": {"en": "HEALTH", "ta": "சுகாதாரம்", "hi": "स्वास्थ्य"},
    "education": {"en": "EDUCATION", "ta": "கல்வி", "hi": "शिक्षा"},
    "weather": {"en": "WEATHER", "ta": "வானிலை", "hi": "मौसम"},
}

BROADCAST_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "breaking_news",
        "name": "Breaking News",
        "description": "Urgent red, crisp white, and obsidian broadcast look with high-contrast ticker accents.",
        "primary_color": "#0B0D12",
        "secondary_color": "#230A0D",
        "accent_color": "#DC2626",
        "text_color": "#FFFFFF",
        "muted_color": "#E2E8F0",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#090A0F",
        "gradient_style": "diagonal",
        "default_badge": "BREAKING NEWS",
        "headline_font_size": 70,
        "scene_title_font_size": 54,
        "supporting_font_size": 36,
        "subtitle_font_size": 48,
        "badge_font_size": 28,
    },
    {
        "id": "modern_news",
        "name": "Modern News",
        "description": "Clean broadcast navy blue, crisp white typography, and electric blue accents.",
        "primary_color": "#0B1933",
        "secondary_color": "#071022",
        "accent_color": "#3B82F6",
        "text_color": "#F8FAFC",
        "muted_color": "#CBD5E1",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#060D1B",
        "gradient_style": "vertical",
        "default_badge": "NEWS BRIEFING",
        "headline_font_size": 68,
        "scene_title_font_size": 52,
        "supporting_font_size": 36,
        "subtitle_font_size": 46,
        "badge_font_size": 26,
    },
    {
        "id": "tamil_news",
        "name": "Tamil News",
        "description": "Deep royal blue and warm gold broadcast styling tuned for Tamil Unicode readability.",
        "primary_color": "#0A1E3F",
        "secondary_color": "#051126",
        "accent_color": "#F59E0B",
        "text_color": "#FFFBEB",
        "muted_color": "#FDE68A",
        "badge_text_color": "#0A1E3F",
        "subtitle_bg_color": "#050F21",
        "gradient_style": "editorial",
        "default_badge": "தமிழ் செய்தி",
        "headline_font_size": 62,
        "scene_title_font_size": 48,
        "supporting_font_size": 34,
        "subtitle_font_size": 44,
        "badge_font_size": 26,
    },
    {
        "id": "cinematic_news",
        "name": "Cinematic News",
        "description": "Charcoal and pure white editorial documentary look with soft atmospheric vignette.",
        "primary_color": "#141619",
        "secondary_color": "#0B0C0E",
        "accent_color": "#E2E8F0",
        "text_color": "#FFFFFF",
        "muted_color": "#94A3B8",
        "badge_text_color": "#0F1115",
        "subtitle_bg_color": "#0C0D10",
        "gradient_style": "vignette",
        "default_badge": "SPECIAL REPORT",
        "headline_font_size": 68,
        "scene_title_font_size": 52,
        "supporting_font_size": 36,
        "subtitle_font_size": 46,
        "badge_font_size": 26,
    },
    {
        "id": "technology_news",
        "name": "Technology News",
        "description": "Dark slate blue and luminous cyan framing with subtle geometric grid accents.",
        "primary_color": "#061426",
        "secondary_color": "#030A14",
        "accent_color": "#06B6D4",
        "text_color": "#F0F9FF",
        "muted_color": "#7DD3FC",
        "badge_text_color": "#041322",
        "subtitle_bg_color": "#030A16",
        "gradient_style": "tech_grid",
        "default_badge": "TECH UPDATE",
        "headline_font_size": 66,
        "scene_title_font_size": 50,
        "supporting_font_size": 36,
        "subtitle_font_size": 46,
        "badge_font_size": 26,
    },
    {
        "id": "business_news",
        "name": "Business News",
        "description": "Executive deep navy and emerald green market-desk layout with clean ruled lines.",
        "primary_color": "#071A24",
        "secondary_color": "#041016",
        "accent_color": "#10B981",
        "text_color": "#F8FAFC",
        "muted_color": "#A7F3D0",
        "badge_text_color": "#041712",
        "subtitle_bg_color": "#040E13",
        "gradient_style": "finance",
        "default_badge": "MARKETS & BUSINESS",
        "headline_font_size": 66,
        "scene_title_font_size": 50,
        "supporting_font_size": 36,
        "subtitle_font_size": 46,
        "badge_font_size": 26,
    },
    # --- IsmaNEWS Broadcast v2 Styles (6 category-matched TV-style templates) ---
    {
        "id": "ismanews_breaking",
        "name": "IsmaNEWS Breaking News",
        "description": "High-urgency IsmaNEWS TV broadcast style strictly for verified breaking news alerts.",
        "primary_color": "#081225",
        "secondary_color": "#1A0912",
        "accent_color": "#F01832",
        "text_color": "#F8FAFC",
        "muted_color": "#CBD5E1",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#081225",
        "gradient_style": "diagonal",
        "default_badge": "BREAKING NEWS",
        "headline_font_size": 64,
        "scene_title_font_size": 50,
        "supporting_font_size": 34,
        "subtitle_font_size": 44,
        "badge_font_size": 26,
        "is_broadcast_v2": True,
    },
    {
        "id": "ismanews_tamil_nadu",
        "name": "IsmaNEWS Tamil Nadu",
        "description": "Authoritative midnight navy and news blue broadcast look tailored for Tamil Nadu stories.",
        "primary_color": "#081225",
        "secondary_color": "#0B1D3E",
        "accent_color": "#1259E8",
        "text_color": "#F8FAFC",
        "muted_color": "#CBD5E1",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#081225",
        "gradient_style": "editorial",
        "default_badge": "தமிழ்நாடு",
        "headline_font_size": 62,
        "scene_title_font_size": 48,
        "supporting_font_size": 34,
        "subtitle_font_size": 44,
        "badge_font_size": 26,
        "is_broadcast_v2": True,
    },
    {
        "id": "ismanews_india",
        "name": "IsmaNEWS India",
        "description": "Balanced national newsroom styling with midnight navy, crisp blue, and clean red accent line.",
        "primary_color": "#081225",
        "secondary_color": "#0D1E3F",
        "accent_color": "#1259E8",
        "text_color": "#F8FAFC",
        "muted_color": "#CBD5E1",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#081225",
        "gradient_style": "vertical",
        "default_badge": "இந்தியச் செய்திகள்",
        "headline_font_size": 62,
        "scene_title_font_size": 48,
        "supporting_font_size": 34,
        "subtitle_font_size": 44,
        "badge_font_size": 26,
        "is_broadcast_v2": True,
    },
    {
        "id": "ismanews_world",
        "name": "IsmaNEWS World",
        "description": "Global desk television layout with rotating globe opening, deep navy, and electric news blue.",
        "primary_color": "#081225",
        "secondary_color": "#092149",
        "accent_color": "#1259E8",
        "text_color": "#F8FAFC",
        "muted_color": "#BFDBFE",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#081225",
        "gradient_style": "vignette",
        "default_badge": "உலக செய்திகள்",
        "headline_font_size": 62,
        "scene_title_font_size": 48,
        "supporting_font_size": 34,
        "subtitle_font_size": 44,
        "badge_font_size": 26,
        "is_broadcast_v2": True,
    },
    {
        "id": "ismanews_tech_business",
        "name": "IsmaNEWS Tech & Business",
        "description": "Modern precision broadcast styling with subtle grid geometry for tech, science, and markets.",
        "primary_color": "#081225",
        "secondary_color": "#081C3A",
        "accent_color": "#1259E8",
        "text_color": "#F8FAFC",
        "muted_color": "#CBD5E1",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#081225",
        "gradient_style": "tech_grid",
        "default_badge": "தொழில்நுட்பம் & வணிகம்",
        "headline_font_size": 62,
        "scene_title_font_size": 48,
        "supporting_font_size": 34,
        "subtitle_font_size": 44,
        "badge_font_size": 26,
        "is_broadcast_v2": True,
    },
    {
        "id": "ismanews_sports",
        "name": "IsmaNEWS Sports",
        "description": "Dynamic high-energy sports broadcast frame pairing midnight navy with crisp red motion accents.",
        "primary_color": "#081225",
        "secondary_color": "#111C38",
        "accent_color": "#F01832",
        "text_color": "#F8FAFC",
        "muted_color": "#E2E8F0",
        "badge_text_color": "#FFFFFF",
        "subtitle_bg_color": "#081225",
        "gradient_style": "diagonal",
        "default_badge": "விளையாட்டு",
        "headline_font_size": 64,
        "scene_title_font_size": 50,
        "supporting_font_size": 34,
        "subtitle_font_size": 44,
        "badge_font_size": 26,
        "is_broadcast_v2": True,
    },
]

LEGACY_TEMPLATE_IDS = (
    "breaking_news",
    "modern_news",
    "tamil_news",
    "cinematic_news",
    "technology_news",
    "business_news",
)

BROADCAST_V2_TEMPLATE_IDS = (
    "ismanews_breaking",
    "ismanews_tamil_nadu",
    "ismanews_india",
    "ismanews_world",
    "ismanews_tech_business",
    "ismanews_sports",
)

BROADCAST_TEMPLATE_MAP = {t["id"]: t for t in BROADCAST_TEMPLATES}


def is_genuinely_breaking(
    category: str | None = "",
    *,
    video_type: str | None = "",
    is_breaking: bool = False,
) -> bool:
    """Strictly verify whether a story qualifies for the BREAKING NEWS style."""
    if bool(is_breaking):
        return True
    vt = (video_type or "").strip().lower()
    if vt == "breaking":
        return True
    cat = (category or "").strip().lower().replace("-", "_").replace(" ", "_")
    return cat in {"breaking", "breaking_news", "urgent_alert"}


def pick_ismanews_reel_style(
    category: str | None = "",
    *,
    is_breaking: bool = False,
    video_type: str = "single",
) -> str:
    """Automatically map a news category to one of the 6 IsmaNEWS Broadcast v2 styles."""
    if is_genuinely_breaking(category, video_type=video_type, is_breaking=is_breaking):
        return "ismanews_breaking"
    cat = (category or "").strip().lower().replace("-", "_").replace("&", " ").replace("  ", " ")
    tokens = set(cat.replace("_", " ").split())
    if tokens & {"sports", "sport", "cricket", "odi", "t20", "t20i", "ipl", "football", "soccer", "tennis", "badminton", "hockey", "athletics"}:
        return "ismanews_sports"
    if tokens & {"technology", "tech", "ai", "science", "space", "startup", "business", "finance", "economy", "markets", "market", "corporate", "auto"}:
        return "ismanews_tech_business"
    if tokens & {"world", "international", "global", "foreign", "geopolitics"}:
        return "ismanews_world"
    if "tamil_nadu" in cat.replace(" ", "_") or (tokens & {"tamil", "nadu", "chennai", "coimbatore", "madurai", "regional", "state"}):
        return "ismanews_tamil_nadu"
    if tokens & {"india", "national", "delhi", "parliament", "politics", "economy"}:
        return "ismanews_india"
    return "ismanews_tamil_nadu"


def pick_default_template_id(
    language: str,
    video_type: str = "single",
    category: str = "",
    *,
    is_breaking: bool = False,
    use_broadcast_v2: bool | None = None,
) -> str:
    import os

    if use_broadcast_v2 is None:
        env_flag = os.getenv("ISMANEWS_BROADCAST_V2_ENABLED", "").strip().lower()
        use_broadcast_v2 = env_flag in {"1", "true", "yes", "on"}
    if use_broadcast_v2:
        return pick_ismanews_reel_style(category, is_breaking=is_breaking, video_type=video_type)
    vt = (video_type or "").lower()
    cat = (category or "").lower()
    if vt == "breaking" or is_breaking:
        return "breaking_news"
    if (language or "").lower() == "ta":
        return "tamil_news"
    if cat in {"sports", "sport", "cricket", "odi", "t20", "ipl", "football", "tennis"}:
        return "modern_news"
    if cat in {"technology", "tech", "ai", "science"}:
        return "technology_news"
    if cat in {"business", "finance", "economy", "markets"}:
        return "business_news"
    return "modern_news"


def _is_safe_https_url(val: Any) -> bool:
    s = str(val or "").strip()
    if not s:
        return False
    parsed = urlparse(s)
    return parsed.scheme == "https" and bool(parsed.netloc)


def _clean_hex(val: Any) -> str | None:
    s = str(val or "").strip()
    if s.startswith("#") and len(s) in (4, 7):
        try:
            int(s[1:], 16)
            return s.upper()
        except ValueError:
            return None
    return None


def _clamp_int(val: Any, low: int, high: int) -> int | None:
    try:
        return max(low, min(high, int(round(float(val)))))
    except (TypeError, ValueError):
        return None


def _clamp_float(val: Any, low: float, high: float) -> float | None:
    try:
        return round(max(low, min(high, float(val))), 3)
    except (TypeError, ValueError):
        return None


def sanitize_design_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Allow-list and clamp Reel design overrides before saving to Django DB."""
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, Any] = {}

    for color_key in ("primary_color", "secondary_color", "accent_color", "text_color", "muted_color"):
        if color_key in raw:
            hx = _clean_hex(raw.get(color_key))
            if hx:
                clean[color_key] = hx

    for text_key, max_len in (("brand_name", 48), ("instagram_handle", 48), ("closing_cta_text", 80)):
        if text_key in raw and raw.get(text_key) is not None:
            clean[text_key] = str(raw[text_key]).strip()[:max_len]

    for url_key in ("brand_logo_url", "background_image_url", "background_music_url"):
        if url_key in raw:
            val = str(raw.get(url_key) or "").strip()
            if not val:
                clean[url_key] = ""
            elif _is_safe_https_url(val):
                clean[url_key] = val[:500]

    for int_key, lo, hi in (
        ("headline_font_size", 48, 76),
        ("scene_title_font_size", 40, 60),
        ("supporting_font_size", 28, 44),
        ("subtitle_font_size", 38, 54),
        ("badge_font_size", 24, 34),
        ("subtitle_margin_v", 300, 620),
    ):
        if int_key in raw and raw.get(int_key) is not None:
            v = _clamp_int(raw[int_key], lo, hi)
            if v is not None:
                clean[int_key] = v

    if "subtitle_position" in raw:
        pos = str(raw.get("subtitle_position") or "").strip().lower()
        if pos in ALLOWED_SUBTITLE_POSITIONS:
            clean["subtitle_position"] = pos

    if "subtitle_style" in raw:
        st = str(raw.get("subtitle_style") or "").strip().lower()
        if st in ALLOWED_SUBTITLE_STYLES:
            clean["subtitle_style"] = st

    if "intro_outro_style" in raw:
        ios = str(raw.get("intro_outro_style") or "").strip().lower()
        if ios in ALLOWED_INTRO_OUTRO_STYLES:
            clean["intro_outro_style"] = ios

    if "transition_style" in raw:
        tr = str(raw.get("transition_style") or "").strip().lower()
        if tr in ALLOWED_TRANSITIONS:
            clean["transition_style"] = tr

    if "narration_speed" in raw and raw.get("narration_speed") is not None:
        sp = _clamp_float(raw["narration_speed"], 0.8, 1.25)
        if sp is not None:
            clean["narration_speed"] = sp

    if "background_music_volume" in raw and raw.get("background_music_volume") is not None:
        vol = _clamp_float(raw["background_music_volume"], 0.0, 0.30)
        if vol is not None:
            clean["background_music_volume"] = vol

    for float_key, lo, hi in (
        ("intro_duration_seconds", 1.0, 3.0),
        ("outro_duration_seconds", 1.5, 3.5),
    ):
        if float_key in raw and raw.get(float_key) is not None:
            fv = _clamp_float(raw[float_key], lo, hi)
            if fv is not None:
                clean[float_key] = fv

    if "layout_mode" in raw:
        lm = str(raw.get("layout_mode") or "").strip().lower()
        if lm in ALLOWED_LAYOUT_MODES:
            clean["layout_mode"] = lm

    for bool_key in (
        "subtitle_highlight_enabled",
        "include_closing_card",
        "text_only_approved",
        "broadcast_sequence_enabled",
        "cinematic_fullscreen",
        "follow_cta_overlay_enabled",
        "show_source_label",
        "ken_burns_enabled",
        "intro_enabled",
        "intro_sound_enabled",
        "background_audio_enabled",
        "outro_enabled",
        "ticker_enabled",
        "is_breaking_story",
    ):
        if bool_key in raw:
            clean[bool_key] = bool(raw[bool_key])

    if isinstance(raw.get("scene_image_overrides"), dict):
        overrides: dict[str, str] = {}
        for k, v in raw["scene_image_overrides"].items():
            key_str = str(k).strip()[:64]
            if not v:
                continue
            if _is_safe_https_url(v):
                overrides[key_str] = str(v).strip()[:500]
        clean["scene_image_overrides"] = overrides

    return clean
