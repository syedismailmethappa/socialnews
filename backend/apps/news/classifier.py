"""
Reliable article category, region, and verification status classifier for NewsPilot AI.
Fixes source-blind defaults (e.g., BBC World South Africa articles being tagged as India News)
and prevents displaying 'VERIFIED BRIEF' unless genuine corroboration requirements are met.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

# Specific region detectors ordered from most specific to broadest
REGION_PATTERNS: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "Tamil Nadu",
        "tamil_nadu",
        (
            "tamil nadu", "tamilnadu", "chennai", "coimbatore", "madurai", "tiruchirappalli",
            "trichy", "salem", "tirunelveli", "erode", "vellore", "thanjavur", "thoothukudi",
            "kanchipuram", "kanyakumari", "pondicherry", "puducherry", "தமிழ்நாடு", "சென்னை",
            "மதுரை", "கோவை", "திருச்சி",
        ),
    ),
    (
        "South Africa",
        "world",
        ("south africa", "johannesburg", "cape town", "pretoria", "durban", "soweto", "ramaphosa", "anc "),
    ),
    (
        "Africa",
        "world",
        (
            "africa", "nigeria", "kenya", "ethiopia", "ghana", "egypt", "sudan", "zimbabwe",
            "tanzania", "uganda", "morocco", "algeria", "senegal", "congo", "mozambique", "nairobi",
            "lagos", "cairo", "khartoum",
        ),
    ),
    (
        "United Kingdom",
        "world",
        ("united kingdom", " britain", "british", "london", "westminster", "downing street", "england", "scotland", "wales", "nhs "),
    ),
    (
        "United States",
        "world",
        ("united states", " u.s. ", "white house", "washington", "pentagon", "capitol hill", "new york", "california", "texas", "florida", "american"),
    ),
    (
        "Europe",
        "world",
        (
            "europe", "european union", " eu ", "france", "paris", "germany", "berlin", "italy",
            "rome", "spain", "madrid", "ukraine", "kyiv", "poland", "nato", "sweden", "norway",
            "netherlands", "brussels", "russia", "moscow",
        ),
    ),
    (
        "Middle East",
        "world",
        ("middle east", "israel", "gaza", "palestin", "iran", "tehran", "iraq", "syria", "lebanon", "saudi", "uae", "dubai", "qatar", "yemen", "jordan"),
    ),
    (
        "Asia-Pacific",
        "world",
        ("china", "beijing", "japan", "tokyo", "south korea", "seoul", "north korea", "taiwan", "australia", "sydney", "canberra", "indonesia", "singapore", "malaysia", "philippines", "thailand", "vietnam", "pakistan", "islamabad", "bangladesh", "dhaka", "sri lanka", "colombo", "nepal", "myanmar"),
    ),
    (
        "Americas",
        "world",
        ("canada", "ottawa", "toronto", "brazil", "mexico", "argentina", "chile", "colombia", "peru", "venezuela", "latin america"),
    ),
    (
        "India",
        "india",
        (
            "india", "indian", "new delhi", "delhi", "mumbai", "maharashtra", "bengaluru",
            "karnataka", "hyderabad", "telangana", "kerala", "kochi", "kolkata", "west bengal",
            "gujarat", "ahmedabad", "rajasthan", "jaipur", "uttar pradesh", "lucknow", "bihar",
            "punjab", "lok sabha", "rajya sabha", "parliament of india", "supreme court of india",
            "rbi", "sebi", "isro", "pib", "modi", "rupee", "भारत", "दिल्ली", "मुंबई", "இந்தியா",
        ),
    ),
]

TOPIC_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    (
        "breaking",
        ("breaking:", "breaking news", "just in:", "urgent:", "developing story"),
    ),
    (
        "sports",
        (
            "cricket", "cricketer", "odi", "odis", "t20", "t20i", "test match", "test series",
            "selector", "selectors", "opener", "innings", "batter", "batsman", "bowler",
            "batting", "bowling", "wicket", "wickets", "century", "half-century", "final over",
            "champions trophy", "ranji", "ashes", "jaiswal", "srikkanth",
            "football", "soccer", "tennis", "badminton", "hockey", "olympic", "olympics",
            "fifa", "ipl", "bcci", "icc", "world cup", "championship", "grand slam",
            "formula 1", "f1", "premier league", "nba", "rugby", "athlete", "match report",
            "goal", "tournament", "கிரிக்கெட்", "விளையாட்டு", "क्रिकेट",
        ),
    ),
    (
        "technology",
        (
            "artificial intelligence", "openai", "google", "microsoft", "apple", "meta",
            "nvidia", "semiconductor", "chip", "smartphone", "cybersecurity", "hacker",
            "ransomware", "software", "cloud computing", "robot", "llm", "chatbot",
            "quantum computing", "tech ", "technology", "startup", "data breach",
            "தொழில்நுட்பம்", "செயற்கை நுண்ணறிவு", "तकनीक", "एआई",
        ),
    ),
    (
        "science",
        (
            "isro", "nasa", "esa ", "spacecraft", "rocket", "satellite", "orbit", "moon",
            "mars", "asteroid", "telescope", "discovery", "researchers", "scientific",
            "study finds", "climate study", "vaccine", "genome", "biology", "physics",
            "chemistry", "observatory", "fossil", "archaeolog", "விண்வெளி", "அறிவியல்", "अंतरिक्ष",
        ),
    ),
    (
        "business",
        (
            "stock", "stocks", "market", "markets", "sensex", "nifty", "nasdaq", "dow jones",
            "ftse", "gdp", "inflation", "interest rate", "central bank", "reserve bank",
            "earnings", "quarterly profit", "revenue", "merger", "acquisition", "ipo",
            "currency", "tariff", "trade deal", "economy", "economic", "oil price",
            "recession", "banking", "finance", "shares", "வணிகம்", "பொருளாதாரம்", "व्यापार",
        ),
    ),
]

GLOBAL_SOURCE_HINTS = (
    "bbc world", "bbc.co.uk/news/world", "bbci.co.uk/news/world", "reuters.com/world",
    "apnews.com/world", "aljazeera.com", "theguardian.com/world", "cnn.com/world",
    "dw.com", "france24.com", "nytimes.com/section/world", "npr.org/sections/world",
)

URL_PATH_REGIONS: list[tuple[str, str, str]] = [
    ("/world/africa", "Africa", "world"),
    ("/world/asia/india", "India", "india"),
    ("/world/asia", "Asia-Pacific", "world"),
    ("/world/europe", "Europe", "world"),
    ("/world/middle_east", "Middle East", "world"),
    ("/world/middle-east", "Middle East", "world"),
    ("/world/us_and_canada", "Americas", "world"),
    ("/world/latin_america", "Americas", "world"),
    ("/world/australia", "Asia-Pacific", "world"),
    ("/news/uk", "United Kingdom", "world"),
    ("/news/world", "Global", "world"),
    ("/world/", "Global", "world"),
]

URL_PATH_TOPICS: list[tuple[str, str]] = [
    ("/cricket", "sports"),
    ("/sport", "sports"),
    ("/sports", "sports"),
    ("/business", "business"),
    ("/economy", "business"),
    ("/markets", "business"),
    ("/technology", "technology"),
    ("/tech/", "technology"),
    ("/science", "science"),
    ("/space", "science"),
]


def _word_match(haystack: str, needle: str) -> bool:
    n = needle.strip().lower()
    if not n:
        return False
    # Non-ASCII scripts don't always use ASCII word boundaries
    if any(ord(ch) > 127 for ch in n):
        return n in haystack
    if len(n) <= 4 and " " not in n:
        return bool(re.search(rf"\b{re.escape(n)}\b", haystack))
    return n in haystack


def _is_global_source(source_name: str, source_url: str, article_url: str) -> bool:
    blob = f"{source_name} {source_url} {article_url}".lower()
    return any(hint in blob for hint in GLOBAL_SOURCE_HINTS)


def classify_article(
    *,
    title: str,
    excerpt: str = "",
    canonical_url: str = "",
    source_name: str = "",
    source_url: str = "",
    source_category: str = "",
    source_region: str = "",
    entry_tags: list[str] | None = None,
) -> dict[str, str]:
    """
    Determine reliable (category, region) for an article without defaulting foreign news to India.
    """
    tags_text = " ".join(entry_tags or [])
    content_blob = f"{title} {excerpt} {tags_text}".lower()
    url_lower = (canonical_url or "").lower()
    source_blob = f"{source_name} {source_url}".lower()
    is_global_feed = _is_global_source(source_name, source_url, canonical_url)

    # 1. Detect Region (specific content cues take priority over generic feed defaults!)
    detected_region = ""
    region_suggested_category = ""

    for region_name, cat_hint, keywords in REGION_PATTERNS:
        if any(_word_match(content_blob, kw) for kw in keywords):
            detected_region = region_name
            region_suggested_category = cat_hint
            break

    # Check URL path hints if text didn't match a specific country/state
    if not detected_region:
        parsed_path = urlparse(url_lower).path
        for prefix, reg_name, cat_hint in URL_PATH_REGIONS:
            if prefix in parsed_path:
                detected_region = reg_name
                region_suggested_category = cat_hint
                break

    # Fall back to source metadata carefully — never force "India" on known global feeds!
    if not detected_region:
        if is_global_feed:
            detected_region = "Global"
            region_suggested_category = "world"
        elif source_region and source_region.strip().lower() not in {"", "global"}:
            detected_region = source_region.strip()
        else:
            detected_region = "Global"
            region_suggested_category = "world"

    # Override bogus inherited source_region="India" when a global feed explicitly points elsewhere
    if is_global_feed and detected_region == "India":
        # Only keep India if article text itself mentions India clearly
        india_keywords = next(kws for reg, _, kws in REGION_PATTERNS if reg == "India")
        if not any(_word_match(content_blob, kw) for kw in india_keywords):
            detected_region = "Global"
            region_suggested_category = "world"

    # 2. Detect Category (topics like sports/tech/science/business override region category)
    detected_category = ""
    for topic_cat, keywords in TOPIC_PATTERNS:
        if any(_word_match(content_blob, kw) for kw in keywords):
            detected_category = topic_cat
            break

    if not detected_category:
        parsed_path = urlparse(url_lower).path
        for prefix, topic_cat in URL_PATH_TOPICS:
            if prefix in parsed_path:
                detected_category = topic_cat
                break

    if not detected_category:
        if region_suggested_category:
            detected_category = region_suggested_category
        elif is_global_feed:
            detected_category = "world"
        elif source_category and source_category.strip():
            sc = source_category.strip().lower()
            # Guard against BBC World articles inheriting stale source_category='india'
            if sc == "india" and detected_region not in {"India", "Tamil Nadu"}:
                detected_category = "world"
            else:
                detected_category = sc
        else:
            detected_category = "world" if detected_region not in {"India", "Tamil Nadu"} else "india"

    # Final consistency guard: foreign region + stale 'india' category => 'world'
    if detected_category == "india" and detected_region not in {"India", "Tamil Nadu"}:
        detected_category = "world"

    return {
        "category": detected_category,
        "region": detected_region,
    }


def is_article_genuinely_verified(article: Any) -> bool:
    """
    Strictly enforce editorial truth before displaying a 'VERIFIED BRIEF' label.
    Requires either:
      - explicit human editor approval (with no conflicting/misleading/outdated flags), OR
      - >= 2 independent corroborating publishers with no conflicting/misleading/outdated/sensitive flags.
    """
    verification = getattr(article, "verification", None)
    if verification is not None:
        if getattr(verification, "outdated_flag", False):
            return False
        if getattr(verification, "misleading_headline_flag", False):
            return False
        if getattr(verification, "conflicting_claims", None):
            return False

    editorial_status = getattr(article, "editorial_status", "")
    verification_status = getattr(article, "verification_status", "")
    is_sensitive = bool(getattr(article, "is_sensitive", False))

    if verification_status in {"unverified", "single_source", "conflicting_reports", "needs_human_review"}:
        return False

    if is_sensitive and editorial_status != "approved":
        return False

    if editorial_status == "approved":
        return True

    if verification_status == "multiple_sources":
        indep_count = getattr(verification, "independent_source_count", 0) if verification is not None else 0
        if indep_count >= 2:
            return True
        # Fallback check against actual related corroborating_sources rows
        rel = getattr(article, "corroborating_sources", None)
        if rel is not None:
            try:
                publishers = {s.publisher_name.lower() for s in rel.all() if s.supports_primary_claim}
                return len(publishers) >= 2
            except Exception:
                return False
    return False


def get_verification_kicker(article: Any) -> str:
    """Return an honest editorial kicker label derived from real verification status."""
    if is_article_genuinely_verified(article):
        return "VERIFIED BRIEF"
    if getattr(article, "is_sensitive", False) and getattr(article, "editorial_status", "") != "approved":
        return "NEEDS REVIEW"
    vs = getattr(article, "verification_status", "")
    if vs == "conflicting_reports":
        return "DEVELOPING · CONFLICTING"
    if vs == "needs_human_review":
        return "NEEDS REVIEW"
    if vs == "single_source":
        return "SINGLE SOURCE"
    return "EDITORIAL DRAFT"
