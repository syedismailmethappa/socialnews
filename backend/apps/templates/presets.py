"""
10 redesigned professional news graphic presets shared between Template Studio
and the server-side Pillow graphic renderer (1080x1350 Instagram portrait).
"""
from __future__ import annotations

from typing import Any

SAFE_MARGIN_PX = 68

SYSTEM_NEWS_PRESETS: list[dict[str, Any]] = [
    {
        "name": "Breaking News",
        "category": "breaking",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "breaking",
            "badgeText": "BREAKING NEWS",
            "kickerText": "DEVELOPING STORY",
            "accentColor": "#EF4444",
            "secondaryColor": "#7F1D1D",
            "bgColor": "#090D16",
            "bgGradientEnd": "#1F0A10",
            "textColor": "#FFFFFF",
            "mutedColor": "#FECACA",
            "headlineFontSize": 84,
            "summaryFontSize": 38,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Major development confirmed across multiple verified sources",
            "summarySample": "Key verified facts, official statement details, and regional impact summarized clearly for readers.",
        },
    },
    {
        "name": "Daily News Brief",
        "category": "daily_headline",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "daily_brief",
            "badgeText": "DAILY BRIEF",
            "kickerText": "TOP HEADLINE",
            "accentColor": "#3B82F6",
            "secondaryColor": "#1E3A8A",
            "bgColor": "#0A1020",
            "bgGradientEnd": "#12213F",
            "textColor": "#F8FAFC",
            "mutedColor": "#CBD5E1",
            "headlineFontSize": 80,
            "summaryFontSize": 37,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Today's top briefing across policy, economy, and technology",
            "summarySample": "Concise editorial context drawn from primary reporting and corroborated news sources.",
        },
    },
    {
        "name": "World News",
        "category": "world",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "world",
            "badgeText": "WORLD NEWS",
            "kickerText": "GLOBAL AFFAIRS",
            "accentColor": "#0EA5E9",
            "secondaryColor": "#0C4A6E",
            "bgColor": "#071324",
            "bgGradientEnd": "#0F2942",
            "textColor": "#F8FAFC",
            "mutedColor": "#BAE6FD",
            "headlineFontSize": 80,
            "summaryFontSize": 37,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Global leaders outline joint framework on energy and trade resilience",
            "summarySample": "International correspondents report on policy commitments and timelines announced at the summit.",
        },
    },
    {
        "name": "India News",
        "category": "india",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "india",
            "badgeText": "INDIA NEWS",
            "kickerText": "NATIONAL DESK",
            "accentColor": "#F97316",
            "secondaryColor": "#16A34A",
            "bgColor": "#0B1120",
            "bgGradientEnd": "#1A192D",
            "textColor": "#FFFFFF",
            "mutedColor": "#FED7AA",
            "headlineFontSize": 80,
            "summaryFontSize": 37,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "National infrastructure update announced for rail and digital corridors",
            "summarySample": "Key ministry highlights, state allocations, and implementation milestones explained clearly.",
        },
    },
    {
        "name": "Tamil Nadu News",
        "category": "tamil_nadu",
        "format": "1080x1350",
        "language": "ta",
        "canvas_json": {
            "layoutVariant": "tamil_nadu",
            "badgeText": "TAMIL NADU",
            "kickerText": "STATE DESK",
            "accentColor": "#14B8A6",
            "secondaryColor": "#0F766E",
            "bgColor": "#05191F",
            "bgGradientEnd": "#0B2F35",
            "textColor": "#F0FDFA",
            "mutedColor": "#99F6E4",
            "headlineFontSize": 70,
            "summaryFontSize": 35,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "தமிழ்நாடு செய்தி சுருக்கம்: முக்கிய அறிவிப்புகள் மற்றும் திட்டங்கள்",
            "summarySample": "மாநிலத்தின் முக்கிய வளர்ச்சிப் பணிகள், அதிகாரப்பூர்வ தகவல்கள் மற்றும் மக்களுக்கான பயன்கள்.",
        },
    },
    {
        "name": "Technology and AI",
        "category": "technology",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "technology",
            "badgeText": "TECH & AI",
            "kickerText": "INNOVATION DESK",
            "accentColor": "#8B5CF6",
            "secondaryColor": "#3B82F6",
            "bgColor": "#0A0B1A",
            "bgGradientEnd": "#1A1336",
            "textColor": "#F5F3FF",
            "mutedColor": "#DDD6FE",
            "headlineFontSize": 80,
            "summaryFontSize": 37,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Next-generation AI systems set new benchmarks in safety and speed",
            "summarySample": "What researchers and engineering teams announced, and how it changes real-world workflows.",
        },
    },
    {
        "name": "Business News",
        "category": "business",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "business",
            "badgeText": "BUSINESS",
            "kickerText": "MARKETS & ECONOMY",
            "accentColor": "#1D4ED8",
            "secondaryColor": "#0F172A",
            "bgColor": "#FFFFFF",
            "bgGradientEnd": "#E8EEF7",
            "textColor": "#0F172A",
            "mutedColor": "#475569",
            "headlineFontSize": 78,
            "summaryFontSize": 36,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Markets respond to quarterly earnings guidance and rate outlook",
            "summarySample": "Key sector movements, verified figures, and commentary from institutional analysts.",
        },
    },
    {
        "name": "Sports News",
        "category": "sports",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "sports",
            "badgeText": "SPORTS",
            "kickerText": "MATCH REPORT",
            "accentColor": "#DC2626",
            "secondaryColor": "#F59E0B",
            "bgColor": "#0F1218",
            "bgGradientEnd": "#211014",
            "textColor": "#FFFFFF",
            "mutedColor": "#FDE68A",
            "headlineFontSize": 84,
            "summaryFontSize": 37,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Thrilling final over seals decisive series victory before packed crowd",
            "summarySample": "Standout performances, turning points, and updated tournament standings.",
        },
    },
    {
        "name": "Science News",
        "category": "science",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "science",
            "badgeText": "SCIENCE",
            "kickerText": "RESEARCH & SPACE",
            "accentColor": "#06B6D4",
            "secondaryColor": "#0E7490",
            "bgColor": "#06101E",
            "bgGradientEnd": "#0A283A",
            "textColor": "#ECFEFF",
            "mutedColor": "#A5F3FC",
            "headlineFontSize": 78,
            "summaryFontSize": 37,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Mission team confirms key orbital milestone for deep-space observatory",
            "summarySample": "Instrument calibration details, data schedule, and scientific goals outlined.",
        },
    },
    {
        "name": "Minimal Editorial",
        "category": "editorial",
        "format": "1080x1350",
        "language": "en",
        "canvas_json": {
            "layoutVariant": "minimal_editorial",
            "badgeText": "EDITORIAL",
            "kickerText": "NEWSROOM NOTE",
            "accentColor": "#18181B",
            "secondaryColor": "#52525B",
            "bgColor": "#FDFBF7",
            "bgGradientEnd": "#F3EEE4",
            "textColor": "#0F172A",
            "mutedColor": "#475569",
            "headlineFontSize": 76,
            "summaryFontSize": 35,
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "Clarity over noise: why multi-source reporting matters more today",
            "summarySample": "A calm editorial format built for analysis, explainers, and long-form headlines.",
        },
    },
]


CATEGORY_TO_PRESET_NAME: dict[str, str] = {
    "breaking": "Breaking News",
    "breaking_news": "Breaking News",
    "alert": "Breaking News",
    "daily": "Daily News Brief",
    "daily_headline": "Daily News Brief",
    "top_10": "Daily News Brief",
    "general": "Daily News Brief",
    "world": "World News",
    "international": "World News",
    "global": "World News",
    "africa": "World News",
    "south_africa": "World News",
    "europe": "World News",
    "americas": "World News",
    "middle_east": "World News",
    "asia_pacific": "World News",
    "india": "India News",
    "national": "India News",
    "tamil_nadu": "Tamil Nadu News",
    "tamilnadu": "Tamil Nadu News",
    "tamil": "Tamil Nadu News",
    "chennai": "Tamil Nadu News",
    "regional": "Tamil Nadu News",
    "tech": "Technology and AI",
    "technology": "Technology and AI",
    "ai": "Technology and AI",
    "software": "Technology and AI",
    "business": "Business News",
    "economy": "Business News",
    "finance": "Business News",
    "markets": "Business News",
    "sports": "Sports News",
    "cricket": "Sports News",
    "football": "Sports News",
    "science": "Science News",
    "space": "Science News",
    "isro": "Science News",
    "health": "Science News",
    "editorial": "Minimal Editorial",
    "opinion": "Minimal Editorial",
    "explainer": "Minimal Editorial",
}


ALLOWED_LOGO_PLACEMENTS = ("top_left", "top_right", "top_center")
ALLOWED_PHOTO_CROPS = ("center", "top", "bottom", "face_bias")
ALLOWED_SUBTITLE_STYLES = ("clean_box", "minimal_shadow", "high_contrast")
ALLOWED_TRANSITION_STYLES = ("crossfade", "slide", "fade", "cut")
ALLOWED_INTRO_OUTRO_STYLES = ("broadcast_sting", "minimal_fade", "none")

ISMANEWS_V2_PRESETS: list[dict[str, Any]] = [
    {
        "name": "IsmaNEWS Breaking News (v2)",
        "category": "breaking",
        "format": "1080x1350",
        "language": "ta",
        "is_active": False,
        "canvas_json": {
            "templateSuite": "ismanews_broadcast_v2",
            "layoutVariant": "breaking",
            "badgeText": "BREAKING NEWS",
            "kickerText": "முக்கிய செய்தி",
            "showBreakingLabel": True,
            "accentColor": "#F01832",
            "secondaryColor": "#1259E8",
            "bgColor": "#081225",
            "bgGradientEnd": "#1A0A1A",
            "textColor": "#F8FAFC",
            "mutedColor": "#CBD5E1",
            "headlineFontSize": 72,
            "summaryFontSize": 34,
            "scrimStrength": 0.82,
            "logoPlacement": "top_left",
            "photoCrop": "center",
            "subtitleStyle": "high_contrast",
            "transitionStyle": "slide",
            "introOutroStyle": "broadcast_sting",
            "illustrativeLabelTa": "மாதிரிப் படம்",
            "footerAttribution": "IsmaNEWS · சரிபார்க்கப்பட்ட செய்தி",
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "சென்னையில் முக்கிய மெட்ரோ திட்டப் பணிகள் வேகமாக முன்னேற்றம்",
            "summarySample": "சரிபார்க்கப்பட்ட அதிகாரப்பூர்வ தகவல்கள் மற்றும் மக்களுக்கான முக்கிய பயன்கள் சுருக்கமாக.",
        },
    },
    {
        "name": "IsmaNEWS World News (v2)",
        "category": "world",
        "format": "1080x1350",
        "language": "ta",
        "is_active": False,
        "canvas_json": {
            "templateSuite": "ismanews_broadcast_v2",
            "layoutVariant": "world",
            "badgeText": "WORLD NEWS",
            "kickerText": "உலக செய்திகள்",
            "showBreakingLabel": False,
            "accentColor": "#1259E8",
            "secondaryColor": "#0D1B36",
            "bgColor": "#081225",
            "bgGradientEnd": "#0E2450",
            "textColor": "#F8FAFC",
            "mutedColor": "#CBD5E1",
            "headlineFontSize": 70,
            "summaryFontSize": 34,
            "scrimStrength": 0.78,
            "logoPlacement": "top_left",
            "photoCrop": "center",
            "subtitleStyle": "clean_box",
            "transitionStyle": "crossfade",
            "introOutroStyle": "broadcast_sting",
            "illustrativeLabelTa": "மாதிரிப் படம்",
            "footerAttribution": "IsmaNEWS · சர்வதேச செய்திப் பிரிவு",
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "உலக நாடுகளின் எரிசக்தி மற்றும் வர்த்தக உச்சிமாநாடு முக்கிய முடிவுகள்",
            "summarySample": "பன்னாட்டு ஒப்பந்தங்கள், கால அட்டவணை மற்றும் பொருளாதார தாக்கங்கள் பற்றிய தொகுப்பு.",
        },
    },
    {
        "name": "IsmaNEWS Tamil Nadu News (v2)",
        "category": "tamil_nadu",
        "format": "1080x1350",
        "language": "ta",
        "is_active": False,
        "canvas_json": {
            "templateSuite": "ismanews_broadcast_v2",
            "layoutVariant": "tamil_nadu",
            "badgeText": "TAMIL NADU",
            "kickerText": "தமிழ்நாடு செய்திகள்",
            "showBreakingLabel": False,
            "accentColor": "#0F9D8F",
            "secondaryColor": "#1259E8",
            "bgColor": "#081225",
            "bgGradientEnd": "#07262B",
            "textColor": "#F8FAFC",
            "mutedColor": "#CBD5E1",
            "headlineFontSize": 68,
            "summaryFontSize": 34,
            "scrimStrength": 0.80,
            "logoPlacement": "top_left",
            "photoCrop": "face_bias",
            "subtitleStyle": "clean_box",
            "transitionStyle": "crossfade",
            "introOutroStyle": "broadcast_sting",
            "illustrativeLabelTa": "மாதிரிப் படம்",
            "footerAttribution": "IsmaNEWS · தமிழ்நாடு செய்திப் பிரிவு",
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "தமிழ்நாடு முழுவதும் புதிய உள்கட்டமைப்பு மற்றும் கல்வி அறிவிப்புகள்",
            "summarySample": "மாநில அரசின் புதிய திட்டங்கள் மற்றும் மாவட்ட வாரியான விவரங்கள் தெளிவாக.",
        },
    },
    {
        "name": "IsmaNEWS India News (v2)",
        "category": "india",
        "format": "1080x1350",
        "language": "ta",
        "is_active": False,
        "canvas_json": {
            "templateSuite": "ismanews_broadcast_v2",
            "layoutVariant": "india",
            "badgeText": "INDIA NEWS",
            "kickerText": "இந்தியச் செய்திகள்",
            "showBreakingLabel": False,
            "accentColor": "#EA6A15",
            "secondaryColor": "#1259E8",
            "bgColor": "#081225",
            "bgGradientEnd": "#21181C",
            "textColor": "#F8FAFC",
            "mutedColor": "#CBD5E1",
            "headlineFontSize": 70,
            "summaryFontSize": 34,
            "scrimStrength": 0.78,
            "logoPlacement": "top_left",
            "photoCrop": "center",
            "subtitleStyle": "clean_box",
            "transitionStyle": "crossfade",
            "introOutroStyle": "broadcast_sting",
            "illustrativeLabelTa": "மாதிரிப் படம்",
            "footerAttribution": "IsmaNEWS · தேசிய செய்திப் பிரிவு",
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "இந்திய ரயில்வே மற்றும் டிஜிட்டல் இணைப்புத் திட்டங்களில் புதிய கட்டம்",
            "summarySample": "மத்திய அமைச்சக அறிவிப்புகள், நிதி ஒதுக்கீடு மற்றும் மாநிலங்களுக்கு ஏற்படும் மாற்றங்கள்.",
        },
    },
    {
        "name": "IsmaNEWS Technology and Business (v2)",
        "category": "technology",
        "format": "1080x1350",
        "language": "ta",
        "is_active": False,
        "canvas_json": {
            "templateSuite": "ismanews_broadcast_v2",
            "layoutVariant": "technology",
            "badgeText": "TECH & BUSINESS",
            "kickerText": "தொழில்நுட்பம் & வணிகம்",
            "showBreakingLabel": False,
            "accentColor": "#4F46E5",
            "secondaryColor": "#1259E8",
            "bgColor": "#081225",
            "bgGradientEnd": "#15193B",
            "textColor": "#F8FAFC",
            "mutedColor": "#CBD5E1",
            "headlineFontSize": 70,
            "summaryFontSize": 34,
            "scrimStrength": 0.78,
            "logoPlacement": "top_left",
            "photoCrop": "center",
            "subtitleStyle": "clean_box",
            "transitionStyle": "fade",
            "introOutroStyle": "minimal_fade",
            "illustrativeLabelTa": "மாதிரிப் படம்",
            "footerAttribution": "IsmaNEWS · தொழில்நுட்ப மற்றும் வணிகப் பிரிவு",
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "புதிய AI தொழில்நுட்பங்கள் மற்றும் சந்தை வளர்ச்சியில் முக்கிய மாற்றம்",
            "summarySample": "தொழில்நுட்ப நிறுவனங்களின் அறிவிப்புகள் மற்றும் வணிக முதலீட்டு போக்குகள் சுருக்கமாக.",
        },
    },
    {
        "name": "IsmaNEWS Sports News (v2)",
        "category": "sports",
        "format": "1080x1350",
        "language": "ta",
        "is_active": False,
        "canvas_json": {
            "templateSuite": "ismanews_broadcast_v2",
            "layoutVariant": "sports",
            "badgeText": "SPORTS NEWS",
            "kickerText": "விளையாட்டுச் செய்திகள்",
            "showBreakingLabel": False,
            "accentColor": "#D97706",
            "secondaryColor": "#F01832",
            "bgColor": "#081225",
            "bgGradientEnd": "#231410",
            "textColor": "#F8FAFC",
            "mutedColor": "#FDE68A",
            "headlineFontSize": 72,
            "summaryFontSize": 34,
            "scrimStrength": 0.80,
            "logoPlacement": "top_left",
            "photoCrop": "face_bias",
            "subtitleStyle": "high_contrast",
            "transitionStyle": "slide",
            "introOutroStyle": "broadcast_sting",
            "illustrativeLabelTa": "மாதிரிப் படம்",
            "footerAttribution": "IsmaNEWS · விளையாட்டுப் பிரிவு",
            "showLogo": True,
            "showDate": True,
            "showSource": True,
            "safeMargin": SAFE_MARGIN_PX,
            "headlineSample": "பரபரப்பான இறுதிப் போட்டியில் வரலாற்று வெற்றி பெற்ற அணி",
            "summarySample": "முக்கிய தருணங்கள், சிறந்த ஆட்டக்காரர்கள் மற்றும் புள்ளிப் பட்டியல் நிலவரம்.",
        },
    },
]

CATEGORY_TO_V2_PRESET_NAME: dict[str, str] = {
    "breaking": "IsmaNEWS Breaking News (v2)",
    "breaking_news": "IsmaNEWS Breaking News (v2)",
    "world": "IsmaNEWS World News (v2)",
    "international": "IsmaNEWS World News (v2)",
    "tamil_nadu": "IsmaNEWS Tamil Nadu News (v2)",
    "tamilnadu": "IsmaNEWS Tamil Nadu News (v2)",
    "chennai": "IsmaNEWS Tamil Nadu News (v2)",
    "india": "IsmaNEWS India News (v2)",
    "national": "IsmaNEWS India News (v2)",
    "technology": "IsmaNEWS Technology and Business (v2)",
    "tech": "IsmaNEWS Technology and Business (v2)",
    "ai": "IsmaNEWS Technology and Business (v2)",
    "business": "IsmaNEWS Technology and Business (v2)",
    "economy": "IsmaNEWS Technology and Business (v2)",
    "finance": "IsmaNEWS Technology and Business (v2)",
    "markets": "IsmaNEWS Technology and Business (v2)",
    "sports": "IsmaNEWS Sports News (v2)",
    "cricket": "IsmaNEWS Sports News (v2)",
    "football": "IsmaNEWS Sports News (v2)",
}


def _is_valid_hex_color(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    raw = value.strip()
    if not raw.startswith("#") or len(raw) not in (4, 7):
        return False
    try:
        int(raw[1:], 16)
        return True
    except ValueError:
        return False


def validate_template_canvas_customization(canvas_json: dict[str, Any]) -> dict[str, Any]:
    """Validate and sanitize editable IsmaNEWS template design parameters."""
    if not isinstance(canvas_json, dict):
        raise ValueError("canvas_json must be a JSON object.")

    cleaned = dict(canvas_json)
    for color_key in ("accentColor", "secondaryColor", "bgColor", "bgGradientEnd", "textColor", "mutedColor"):
        if color_key in cleaned and cleaned[color_key] not in (None, ""):
            if not _is_valid_hex_color(cleaned[color_key]):
                raise ValueError(f"Invalid hex color for {color_key}.")
            cleaned[color_key] = cleaned[color_key].strip().upper()

    if "headlineFontSize" in cleaned and cleaned["headlineFontSize"] is not None:
        try:
            sz = int(cleaned["headlineFontSize"])
        except (TypeError, ValueError) as exc:
            raise ValueError("headlineFontSize must be an integer.") from exc
        if not (40 <= sz <= 108):
            raise ValueError("headlineFontSize must be between 40 and 108.")
        cleaned["headlineFontSize"] = sz

    if "summaryFontSize" in cleaned and cleaned["summaryFontSize"] is not None:
        try:
            sz = int(cleaned["summaryFontSize"])
        except (TypeError, ValueError) as exc:
            raise ValueError("summaryFontSize must be an integer.") from exc
        if not (22 <= sz <= 56):
            raise ValueError("summaryFontSize must be between 22 and 56.")
        cleaned["summaryFontSize"] = sz

    if "logoPlacement" in cleaned and cleaned["logoPlacement"] is not None:
        lp = str(cleaned["logoPlacement"]).strip().lower()
        if lp not in ALLOWED_LOGO_PLACEMENTS:
            raise ValueError(f"logoPlacement must be one of {ALLOWED_LOGO_PLACEMENTS}.")
        cleaned["logoPlacement"] = lp

    if "photoCrop" in cleaned and cleaned["photoCrop"] is not None:
        pc = str(cleaned["photoCrop"]).strip().lower()
        if pc not in ALLOWED_PHOTO_CROPS:
            raise ValueError(f"photoCrop must be one of {ALLOWED_PHOTO_CROPS}.")
        cleaned["photoCrop"] = pc

    if "subtitleStyle" in cleaned and cleaned["subtitleStyle"] is not None:
        ss = str(cleaned["subtitleStyle"]).strip().lower()
        if ss not in ALLOWED_SUBTITLE_STYLES:
            raise ValueError(f"subtitleStyle must be one of {ALLOWED_SUBTITLE_STYLES}.")
        cleaned["subtitleStyle"] = ss

    if "transitionStyle" in cleaned and cleaned["transitionStyle"] is not None:
        ts = str(cleaned["transitionStyle"]).strip().lower()
        if ts not in ALLOWED_TRANSITION_STYLES:
            raise ValueError(f"transitionStyle must be one of {ALLOWED_TRANSITION_STYLES}.")
        cleaned["transitionStyle"] = ts

    if "introOutroStyle" in cleaned and cleaned["introOutroStyle"] is not None:
        io = str(cleaned["introOutroStyle"]).strip().lower()
        if io not in ALLOWED_INTRO_OUTRO_STYLES:
            raise ValueError(f"introOutroStyle must be one of {ALLOWED_INTRO_OUTRO_STYLES}.")
        cleaned["introOutroStyle"] = io

    if "footerAttribution" in cleaned and cleaned["footerAttribution"] is not None:
        cleaned["footerAttribution"] = str(cleaned["footerAttribution"]).strip()[:140]

    if "illustrativeLabelTa" in cleaned and cleaned["illustrativeLabelTa"] is not None:
        cleaned["illustrativeLabelTa"] = str(cleaned["illustrativeLabelTa"]).strip()[:60]

    if "showBreakingLabel" in cleaned:
        cleaned["showBreakingLabel"] = bool(cleaned["showBreakingLabel"])

    return cleaned


def resolve_preset_name_for_category(category: str | None) -> str:
    if not category:
        return "World News"
    normalized = category.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized in CATEGORY_TO_PRESET_NAME:
        return CATEGORY_TO_PRESET_NAME[normalized]
    for key, preset_name in CATEGORY_TO_PRESET_NAME.items():
        if key in normalized:
            return preset_name
    return "Daily News Brief"


def ensure_system_presets() -> list:
    """Idempotently ensure legacy 10 presets and 6 inactive-by-default IsmaNEWS v2 presets."""
    from .models import ContentTemplate

    ensured = []
    for preset in SYSTEM_NEWS_PRESETS:
        obj, created = ContentTemplate.objects.get_or_create(
            is_system_preset=True,
            name=preset["name"],
            defaults={
                "workspace": None,
                "category": preset["category"],
                "format": preset["format"],
                "language": preset["language"],
                "canvas_json": preset["canvas_json"],
                "is_active": True,
                "version": 1,
            },
        )
        if not created:
            cj = obj.canvas_json or {}
            # Upgrade older v1 presets lacking gradient/new typography scale without touching user copies
            if not cj.get("bgGradientEnd") or int(cj.get("headlineFontSize") or 0) < 68:
                obj.canvas_json = preset["canvas_json"]
                obj.category = preset["category"]
                obj.format = preset["format"]
                obj.save(update_fields=["canvas_json", "category", "format", "updated_at"])
        ensured.append(obj)

    # New IsmaNEWS Broadcast v2 templates remain inactive until explicitly activated by Owner/Admin.
    for preset in ISMANEWS_V2_PRESETS:
        obj, _created = ContentTemplate.objects.get_or_create(
            is_system_preset=True,
            name=preset["name"],
            defaults={
                "workspace": None,
                "category": preset["category"],
                "format": preset["format"],
                "language": preset["language"],
                "canvas_json": preset["canvas_json"],
                "is_active": False,
                "version": 1,
            },
        )
        ensured.append(obj)
    return ensured


def select_preset_for_category(category: str | None):
    """Return the best matching active system ContentTemplate preset for an article category.

    Prefers an explicitly activated IsmaNEWS v2 preset when an Owner/Admin activates it;
    otherwise preserves the existing active legacy preset.
    """
    from .models import ContentTemplate

    ensure_system_presets()
    normalized = (category or "").strip().lower().replace("-", "_").replace(" ", "_")
    v2_name = CATEGORY_TO_V2_PRESET_NAME.get(normalized)
    if v2_name:
        active_v2 = ContentTemplate.objects.filter(
            is_system_preset=True,
            name=v2_name,
            is_active=True,
        ).first()
        if active_v2:
            return active_v2

    target_name = resolve_preset_name_for_category(category)
    return (
        ContentTemplate.objects.filter(is_system_preset=True, name=target_name, is_active=True).first()
        or ContentTemplate.objects.filter(is_system_preset=True, name=target_name).first()
        or ContentTemplate.objects.filter(is_system_preset=True, name="Daily News Brief").first()
        or ContentTemplate.objects.filter(is_system_preset=True).first()
    )
