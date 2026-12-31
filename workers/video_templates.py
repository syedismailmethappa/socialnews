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

DEFAULT_BRAND_NAME = "ISMA TAMIL NEWS"
DEFAULT_INSTAGRAM_HANDLE = "@news.isma"

# 4-scene television broadcast timing defaults (seconds)
INTRO_SCENE_DURATION = 2.0
HEADLINE_SCENE_DURATION = 3.0
OUTRO_SCENE_DURATION = 2.0
BROADCAST_AUDIO_DEFAULT_VOL = 0.07  # 5-9% subtle newsroom bed with speech ducking
BROADCAST_AUDIO_MIN_VOL = 0.05
BROADCAST_AUDIO_MAX_VOL = 0.09
OUTRO_CTA_LINE1_TA = "மேலும் செய்திகளுக்கு"
OUTRO_CTA_LINE2 = "Follow @news.isma"

# Explicit non-overlapping vertical bands on 1080x1920 (Instagram Reels safe margins)
# Top bar: y=76..176 (100px prominent channel logo + IsmaNEWS header)
# Badge row: y=194..252 (58px localized EN/TA/HI category badge + date)
# Visual media stage: y=268..958 (690px = 35.9% of canvas height, crisp 952x690 photo/visual frame!)
# Headline hook/body: y=986..1188 (tightly anchored right beneath media stage — zero empty void)
# Supporting text: y=1198..1278 (concise kicker/fact strictly above subtitle safe zone)
# Subtitle safe band: y=1296..1554 (preserved lower-middle 2-line ASS v4+ zone with word highlight)
# Source attribution: y=1592..1686 (94px high-contrast lower-third clearing IG right rail)
# News ticker strip (v2): y=1692..1738 (clean lower-third ticker) — progress bar shifts to y=1744..1752 on v2
# Progress bar (legacy): y=1712..1722 (10px animated left->right progress bar clearing IG bottom chrome)
ZONE_TOP_BAR = (76, 176)
ZONE_BADGE_ROW = (194, 252)
ZONE_MEDIA_STAGE = (268, 958)
ZONE_HEADLINE_HOOK = (986, 1188)
ZONE_HEADLINE_BODY = (986, 1170)
ZONE_SUPPORT_HOOK = (1198, 1278)
ZONE_SUPPORT_BODY = (1182, 1274)
ZONE_SUBTITLE_SAFE = (1296, 1554)
ZONE_ATTRIBUTION = (1592, 1686)
ZONE_TICKER_STRIP = (1692, 1736)
ZONE_PROGRESS_BAR = (1712, 1722)
ZONE_PROGRESS_BAR_V2 = (1742, 1750)

# Allowed subtitle vertical offsets (MarginV from bottom of 1920px frame)
SUBTITLE_POSITION_MARGIN_V = {
    "upper_safe": 510,   # bottom at y=1410, top around y~1300 (strictly below support y=1278)
    "middle_safe": 445,  # default lower-middle safe zone (bottom y=1475, top y~1355)
    "lower_safe": 366,   # bottom at y=1554, safely 38px above attribution at y=1592
}

ALLOWED_TRANSITIONS = ("crossfade", "slide", "fade", "cut")

# Layout modes: Full-Screen Cinematic News Mode is the default.
LAYOUT_MODE_CINEMATIC = "cinematic_fullscreen"
LAYOUT_MODE_LEGACY = "classic_boxed"
DEFAULT_LAYOUT_MODE = LAYOUT_MODE_CINEMATIC
ALLOWED_LAYOUT_MODES = (LAYOUT_MODE_CINEMATIC, LAYOUT_MODE_LEGACY)

# Full-Screen Cinematic News Mode safe-area geometry (1080x1920, 9:16)
# Upper half showcases the full-bleed animated news photograph unobstructed.
# Lower dark gradient scrim hosts headline, synchronized subtitles, follow CTA,
# and optional mandatory copyright/licensing credit.
CINEMATIC_LOGO_TOP = 64
CINEMATIC_LOGO_SIZE = 72
CINEMATIC_CATEGORY_TOP = 900
CINEMATIC_HEADLINE_ZONE = (956, 1254)
CINEMATIC_SUPPORT_ZONE = (1262, 1326)
CINEMATIC_SUBTITLE_MARGIN_V = 344  # Bottom edge at y=1576, clearing CTA at y=1602
CINEMATIC_CTA_ZONE = (1602, 1668)
CINEMATIC_CREDIT_ZONE = (1692, 1732)
CINEMATIC_PROGRESS_BAR = (1752, 1760)

CLOSING_CTA_BY_LANG = {
    "en": f"For more updates · {OUTRO_CTA_LINE2}",
    "ta": OUTRO_CTA_LINE1_TA,
    "hi": "अधिक समाचारों के लिए फ़ॉलो करें",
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
    "international": {"en": "WORLD NEWS", "ta": "உலக செய்திகள்", "hi": "विश्व समाचार"},
    "india": {"en": "INDIA NEWS", "ta": "இந்தியச் செய்திகள்", "hi": "भारत समाचार"},
    "national": {"en": "NATIONAL", "ta": "தேசியச் செய்திகள்", "hi": "राष्ट्रीय"},
    "tamil_nadu": {"en": "TAMIL NADU", "ta": "தமிழ்நாடு", "hi": "तमिलनाडु"},
    "tamilnadu": {"en": "TAMIL NADU", "ta": "தமிழ்நாடு", "hi": "तमिलनाडु"},
    "regional": {"en": "REGIONAL", "ta": "மாநிலச் செய்திகள்", "hi": "क्षेत्रीय"},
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
    "environment": {"en": "CLIMATE", "ta": "சுற்றுச்சூழல்", "hi": "पर्यावरण"},
    "crime": {"en": "CRIME", "ta": "குற்றச் செய்தி", "hi": "अपराध"},
    "auto": {"en": "AUTO", "ta": "ஆட்டோமொபைல்", "hi": "ऑटो"},
    "lifestyle": {"en": "LIFESTYLE", "ta": "வாழ்க்கை முறை", "hi": "लाइफस्टाइल"},
}


def localize_category_badge(category: str | None, language: str = "en", template_id: str = "modern_news") -> str:
    """Return a crisp, localized EN/TA/HI category badge label."""
    lang = (language or "en").lower()
    if lang not in ("en", "ta", "hi"):
        lang = "en"
    raw = (category or "").strip()
    key = raw.lower().replace("-", "_").replace("&", "").replace("  ", " ").replace(" ", "_")
    if template_id in ("breaking_news", "ismanews_breaking") and (not key or key in {"news", "general", "daily_recap", "top_story"}):
        return BREAKING_BADGE_BY_LANG[lang]
    if key in CATEGORY_BADGES_BY_LANG:
        return CATEGORY_BADGES_BY_LANG[key][lang]
    for dict_key, labels in CATEGORY_BADGES_BY_LANG.items():
        if dict_key in key and len(dict_key) >= 4:
            return labels[lang]
    if raw:
        # Never leak raw English category IDs into Tamil or Hindi broadcast badges
        if lang == "en":
            return raw.replace("_", " ").upper()
        if not raw.isascii():
            return raw.replace("_", " ")
    if template_id in ("breaking_news", "ismanews_breaking"):
        return BREAKING_BADGE_BY_LANG[lang]
    if template_id == "ismanews_tamil_nadu":
        return {"en": "TAMIL NADU", "ta": "தமிழ்நாடு", "hi": "तमिलनाडु"}[lang]
    if template_id == "ismanews_india":
        return {"en": "INDIA NEWS", "ta": "இந்தியச் செய்திகள்", "hi": "भारत समाचार"}[lang]
    if template_id == "ismanews_world":
        return {"en": "WORLD NEWS", "ta": "உலக செய்திகள்", "hi": "विश्व समाचार"}[lang]
    if template_id == "ismanews_tech_business":
        return {"en": "TECH & BUSINESS", "ta": "தொழில்நுட்பம் & வணிகம்", "hi": "टेक & व्यापार"}[lang]
    if template_id == "ismanews_sports":
        return {"en": "SPORTS", "ta": "விளையாட்டு", "hi": "खेल"}[lang]
    if template_id == "tamil_news" and lang == "ta":
        return "தமிழ் செய்தி"
    return BADGE_DEFAULT_BY_LANG[lang]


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
    # --- IsmaNEWS Broadcast v2 Styles (6 category-matched TV-style templates) ---
    "ismanews_breaking": VideoTemplateConfig(
        id="ismanews_breaking",
        name="IsmaNEWS Breaking News",
        description="High-urgency IsmaNEWS TV broadcast style strictly for verified breaking news alerts.",
        primary_color="#081225",
        secondary_color="#1A0912",
        accent_color="#F01832",
        text_color="#F8FAFC",
        muted_color="#CBD5E1",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#081225",
        subtitle_bg_alpha=215,
        gradient_style="diagonal",
        default_badge="BREAKING NEWS",
        headline_font_size=64,
        scene_title_font_size=50,
        supporting_font_size=34,
        subtitle_font_size=44,
        badge_font_size=26,
        line_spacing_mult=1.38,
    ),
    "ismanews_tamil_nadu": VideoTemplateConfig(
        id="ismanews_tamil_nadu",
        name="IsmaNEWS Tamil Nadu",
        description="Authoritative midnight navy and news blue broadcast look tailored for Tamil Nadu stories.",
        primary_color="#081225",
        secondary_color="#0B1D3E",
        accent_color="#1259E8",
        text_color="#F8FAFC",
        muted_color="#CBD5E1",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#081225",
        subtitle_bg_alpha=212,
        gradient_style="editorial",
        default_badge="தமிழ்நாடு",
        headline_font_size=62,
        scene_title_font_size=48,
        supporting_font_size=34,
        subtitle_font_size=44,
        badge_font_size=26,
        line_spacing_mult=1.38,
    ),
    "ismanews_india": VideoTemplateConfig(
        id="ismanews_india",
        name="IsmaNEWS India",
        description="Balanced national newsroom styling with midnight navy, crisp blue, and clean red accent line.",
        primary_color="#081225",
        secondary_color="#0D1E3F",
        accent_color="#1259E8",
        text_color="#F8FAFC",
        muted_color="#CBD5E1",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#081225",
        subtitle_bg_alpha=212,
        gradient_style="vertical",
        default_badge="இந்தியச் செய்திகள்",
        headline_font_size=62,
        scene_title_font_size=48,
        supporting_font_size=34,
        subtitle_font_size=44,
        badge_font_size=26,
        line_spacing_mult=1.38,
    ),
    "ismanews_world": VideoTemplateConfig(
        id="ismanews_world",
        name="IsmaNEWS World",
        description="Global desk television layout with rotating globe opening, deep navy, and electric news blue.",
        primary_color="#081225",
        secondary_color="#092149",
        accent_color="#1259E8",
        text_color="#F8FAFC",
        muted_color="#BFDBFE",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#081225",
        subtitle_bg_alpha=215,
        gradient_style="vignette",
        default_badge="உலக செய்திகள்",
        headline_font_size=62,
        scene_title_font_size=48,
        supporting_font_size=34,
        subtitle_font_size=44,
        badge_font_size=26,
        line_spacing_mult=1.38,
    ),
    "ismanews_tech_business": VideoTemplateConfig(
        id="ismanews_tech_business",
        name="IsmaNEWS Tech & Business",
        description="Modern precision broadcast styling with subtle grid geometry for tech, science, and markets.",
        primary_color="#081225",
        secondary_color="#081C3A",
        accent_color="#1259E8",
        text_color="#F8FAFC",
        muted_color="#CBD5E1",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#081225",
        subtitle_bg_alpha=215,
        gradient_style="tech_grid",
        default_badge="தொழில்நுட்பம் & வணிகம்",
        headline_font_size=62,
        scene_title_font_size=48,
        supporting_font_size=34,
        subtitle_font_size=44,
        badge_font_size=26,
        line_spacing_mult=1.38,
    ),
    "ismanews_sports": VideoTemplateConfig(
        id="ismanews_sports",
        name="IsmaNEWS Sports",
        description="Dynamic high-energy sports broadcast frame pairing midnight navy with crisp red motion accents.",
        primary_color="#081225",
        secondary_color="#111C38",
        accent_color="#F01832",
        text_color="#F8FAFC",
        muted_color="#E2E8F0",
        badge_text_color="#FFFFFF",
        subtitle_bg_color="#081225",
        subtitle_bg_alpha=215,
        gradient_style="diagonal",
        default_badge="விளையாட்டு",
        headline_font_size=64,
        scene_title_font_size=50,
        supporting_font_size=34,
        subtitle_font_size=44,
        badge_font_size=26,
        line_spacing_mult=1.38,
    ),
}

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

DEFAULT_TEMPLATE_ID = "modern_news"


def is_broadcast_v2_template(template_id: str | None) -> bool:
    return (template_id or "").strip().lower() in BROADCAST_V2_TEMPLATE_IDS


def is_genuinely_breaking(
    category: str | None = "",
    *,
    video_type: str | None = "",
    is_breaking: bool = False,
) -> bool:
    """Strictly verify whether a story qualifies for the BREAKING NEWS treatment."""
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

    raw_layout = str(ds.get("layout_mode") or "").strip().lower()
    if raw_layout in ALLOWED_LAYOUT_MODES:
        layout_mode = raw_layout
    elif "cinematic_fullscreen" in ds:
        layout_mode = LAYOUT_MODE_CINEMATIC if bool(ds.get("cinematic_fullscreen")) else LAYOUT_MODE_LEGACY
    else:
        layout_mode = DEFAULT_LAYOUT_MODE
    cinematic_fullscreen = layout_mode == LAYOUT_MODE_CINEMATIC

    subtitle_pos = str(ds.get("subtitle_position") or "middle_safe").strip().lower()
    if subtitle_pos not in SUBTITLE_POSITION_MARGIN_V:
        subtitle_pos = "middle_safe"
    default_margin_v = (
        CINEMATIC_SUBTITLE_MARGIN_V
        if (cinematic_fullscreen and "subtitle_position" not in ds)
        else SUBTITLE_POSITION_MARGIN_V[subtitle_pos]
    )
    margin_v = _clamp_int(ds.get("subtitle_margin_v"), 300, 620, default_margin_v)

    transition_style = str(ds.get("transition_style") or "crossfade").strip().lower()
    if transition_style not in ALLOWED_TRANSITIONS:
        transition_style = "crossfade"

    default_sub_style = "minimal_shadow" if cinematic_fullscreen else "clean_box"
    subtitle_style = str(ds.get("subtitle_style") or default_sub_style).strip().lower()
    if subtitle_style not in ("clean_box", "minimal_shadow", "high_contrast"):
        subtitle_style = default_sub_style

    intro_outro_style = str(ds.get("intro_outro_style") or "broadcast_sting").strip().lower()
    if intro_outro_style not in ("broadcast_sting", "minimal_fade", "none"):
        intro_outro_style = "broadcast_sting"

    # Keep Indic default font sizes slightly compact so Tamil/Hindi wrap elegantly
    indic_scale = 0.92 if lang in ("ta", "hi") else 1.0
    default_headline = int(round(tpl.headline_font_size * indic_scale))
    default_scene_title = int(round(tpl.scene_title_font_size * indic_scale))
    default_support = int(round(tpl.supporting_font_size * indic_scale))
    default_sub = int(round(tpl.subtitle_font_size * (0.94 if lang in ("ta", "hi") else 1.0)))

    is_v2 = is_broadcast_v2_template(tpl.id)
    if cinematic_fullscreen:
        # Full-Screen Cinematic News Mode removes text-only intro, headline card, and outro scenes.
        broadcast_sequence_enabled = False
        intro_enabled = False
        outro_enabled = False
        intro_sound_enabled = False
        follow_cta_overlay_enabled = bool(ds.get("follow_cta_overlay_enabled", True))
        show_source_label = bool(ds.get("show_source_label", False))
        ken_burns_enabled = bool(ds.get("ken_burns_enabled", True))
    else:
        broadcast_sequence_enabled = bool(ds.get("broadcast_sequence_enabled", is_v2))
        intro_enabled = bool(ds.get("intro_enabled", False)) and intro_outro_style != "none"
        outro_enabled = bool(ds.get("outro_enabled", ds.get("include_closing_card", True))) and intro_outro_style != "none"
        intro_sound_enabled = bool(ds.get("intro_sound_enabled", False)) and intro_outro_style != "none"
        follow_cta_overlay_enabled = bool(ds.get("follow_cta_overlay_enabled", False))
        show_source_label = bool(ds.get("show_source_label", True))
        ken_burns_enabled = bool(ds.get("ken_burns_enabled", True))

    background_audio_enabled = bool(ds.get("background_audio_enabled", True))
    ticker_enabled = False if cinematic_fullscreen else bool(ds.get("ticker_enabled", is_v2))
    is_breaking_story = bool(ds.get("is_breaking_story", False))
    intro_dur = _clamp_float(ds.get("intro_duration_seconds"), 1.0, 3.0, INTRO_SCENE_DURATION)
    outro_dur = _clamp_float(ds.get("outro_duration_seconds"), 1.5, 3.5, OUTRO_SCENE_DURATION)
    default_bgm_vol = BROADCAST_AUDIO_DEFAULT_VOL if is_v2 else 0.09
    raw_bgm_vol = _clamp_float(ds.get("background_music_volume"), 0.0, 0.30, default_bgm_vol)
    # Keep IsmaNEWS v2 background bed subtle (5-9%) when enabled
    if is_v2 and "background_music_volume" not in ds:
        raw_bgm_vol = BROADCAST_AUDIO_DEFAULT_VOL

    default_badge_val = (
        BREAKING_BADGE_BY_LANG.get(lang, tpl.default_badge)
        if tpl.id in ("breaking_news", "ismanews_breaking")
        else (
            tpl.default_badge
            if (is_v2 or (tpl.id == "tamil_news" and lang == "ta"))
            else BADGE_DEFAULT_BY_LANG.get(lang, tpl.default_badge)
        )
    )
    default_handle = DEFAULT_INSTAGRAM_HANDLE if (is_v2 or cinematic_fullscreen) else ""
    default_cta = (
        OUTRO_CTA_LINE1_TA
        if ((is_v2 or cinematic_fullscreen) and lang == "ta")
        else CLOSING_CTA_BY_LANG.get(lang, CLOSING_CTA_BY_LANG["en"])
    )

    return {
        "template_id": tpl.id,
        "template_name": tpl.name,
        "layout_mode": layout_mode,
        "cinematic_fullscreen": cinematic_fullscreen,
        "is_broadcast_v2": is_v2,
        "gradient_style": tpl.gradient_style,
        "primary_color": _valid_hex(ds.get("primary_color"), tpl.primary_color),
        "secondary_color": _valid_hex(ds.get("secondary_color"), tpl.secondary_color),
        "accent_color": _valid_hex(ds.get("accent_color"), tpl.accent_color),
        "text_color": _valid_hex(ds.get("text_color"), tpl.text_color),
        "muted_color": _valid_hex(ds.get("muted_color"), tpl.muted_color),
        "badge_text_color": tpl.badge_text_color,
        "subtitle_bg_color": tpl.subtitle_bg_color,
        "subtitle_bg_alpha": (
            225
            if subtitle_style == "high_contrast"
            else ((96 if cinematic_fullscreen else 110) if subtitle_style == "minimal_shadow" else tpl.subtitle_bg_alpha)
        ),
        "subtitle_style": subtitle_style,
        "intro_outro_style": intro_outro_style,
        "default_badge": default_badge_val,
        "brand_name": str(ds.get("brand_name") or bk.get("brand_name") or ("IsmaNEWS" if (is_v2 or cinematic_fullscreen) else DEFAULT_BRAND_NAME)).strip()[:48] or DEFAULT_BRAND_NAME,
        "instagram_handle": str(ds.get("instagram_handle") or bk.get("instagram_username") or default_handle).strip()[:48],
        "brand_logo_url": str(ds.get("brand_logo_url") or bk.get("logo_url") or "").strip(),
        "headline_font_size": _clamp_int(ds.get("headline_font_size"), 48, 72, min(default_headline, 64)),
        "scene_title_font_size": _clamp_int(ds.get("scene_title_font_size"), 40, 58, min(default_scene_title, 52)),
        "supporting_font_size": _clamp_int(ds.get("supporting_font_size"), 28, 40, min(default_support, 34)),
        "subtitle_font_size": _clamp_int(ds.get("subtitle_font_size"), 38, 54, default_sub),
        "badge_font_size": _clamp_int(ds.get("badge_font_size"), 24, 34, max(26, tpl.badge_font_size)),
        "line_spacing_mult": max(tpl.line_spacing_mult, 1.36 if lang in ("ta", "hi") else 1.20),
        "subtitle_position": subtitle_pos,
        "subtitle_margin_v": margin_v,
        "subtitle_highlight_enabled": bool(ds.get("subtitle_highlight_enabled", True)),
        "transition_style": transition_style,
        "narration_speed": _clamp_float(ds.get("narration_speed"), 0.8, 1.25, 1.0),
        "background_music_url": str(ds.get("background_music_url") or "").strip(),
        "background_music_volume": raw_bgm_vol,
        "background_image_url": str(ds.get("background_image_url") or "").strip(),
        "broadcast_sequence_enabled": broadcast_sequence_enabled,
        "intro_enabled": intro_enabled,
        "intro_sound_enabled": intro_sound_enabled,
        "background_audio_enabled": background_audio_enabled,
        "outro_enabled": outro_enabled,
        "outro_card_enabled": outro_enabled,
        "follow_cta_overlay_enabled": follow_cta_overlay_enabled,
        "show_source_label": show_source_label,
        "preserve_mandatory_credit": True,
        "ken_burns_enabled": ken_burns_enabled,
        "ticker_enabled": ticker_enabled,
        "intro_duration_seconds": intro_dur,
        "outro_duration_seconds": outro_dur,
        "is_breaking_story": is_breaking_story,
        "include_closing_card": outro_enabled,
        "closing_cta_text": str(ds.get("closing_cta_text") or default_cta).strip()[:80],
        "scene_image_overrides": ds.get("scene_image_overrides") if isinstance(ds.get("scene_image_overrides"), dict) else {},
    }
