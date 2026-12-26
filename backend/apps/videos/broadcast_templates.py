"""
Broadcast video template catalog and design-settings sanitizer for Django APIs.
Mirrors workers/video_templates.py so backend Docker builds stay self-contained.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

ALLOWED_TRANSITIONS = {"crossfade", "slide", "fade", "cut"}
ALLOWED_SUBTITLE_POSITIONS = {"upper_safe", "middle_safe", "lower_safe"}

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
]

BROADCAST_TEMPLATE_MAP = {t["id"]: t for t in BROADCAST_TEMPLATES}


def pick_default_template_id(language: str, video_type: str = "single", category: str = "") -> str:
    vt = (video_type or "").lower()
    cat = (category or "").lower()
    if vt == "breaking":
        return "breaking_news"
    if (language or "").lower() == "ta":
        return "tamil_news"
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
        ("headline_font_size", 52, 76),
        ("scene_title_font_size", 44, 60),
        ("supporting_font_size", 30, 44),
        ("subtitle_font_size", 38, 54),
        ("badge_font_size", 24, 32),
        ("subtitle_margin_v", 330, 620),
    ):
        if int_key in raw and raw.get(int_key) is not None:
            v = _clamp_int(raw[int_key], lo, hi)
            if v is not None:
                clean[int_key] = v

    if "subtitle_position" in raw:
        pos = str(raw.get("subtitle_position") or "").strip().lower()
        if pos in ALLOWED_SUBTITLE_POSITIONS:
            clean["subtitle_position"] = pos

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

    for bool_key in ("subtitle_highlight_enabled", "include_closing_card"):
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
