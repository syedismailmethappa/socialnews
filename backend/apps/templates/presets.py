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
    """Idempotently ensure and refresh the 10 built-in news template presets."""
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
    return ensured


def select_preset_for_category(category: str | None):
    """Return the best matching system ContentTemplate preset for an article category."""
    from .models import ContentTemplate

    ensure_system_presets()
    target_name = resolve_preset_name_for_category(category)
    return (
        ContentTemplate.objects.filter(is_system_preset=True, name=target_name).first()
        or ContentTemplate.objects.filter(is_system_preset=True, name="Daily News Brief").first()
        or ContentTemplate.objects.filter(is_system_preset=True).first()
    )
