"""
Pure-Python Tamil-only Reel narration normalization, pronunciation, and validation module.

Shared contract between backend/apps/videos/tamil_narration.py and workers/tamil_narration.py
(kept standalone in each deployable root because backend and workers deploy separately).

Guarantees:
- 100% Tamil Unicode script spoken output (zero English sentences or Roman-script words).
- Natural Tamil pronunciation for English names, acronyms, technical terms, percentages,
  currencies, and numbers (including years like 2026 -> இரண்டாயிரத்து இருபத்தாறு).
- Consistent Tamil news anchor intro and outro without duplicate lines or repeated headlines.
- Strict pre-TTS validation and Tamil voice ID enforcement (never falls back to English voices).
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

TAMIL_STANDARD_INTRO = "வணக்கம். இது இஸ்மா தமிழ் செய்திகள்."
TAMIL_BREAKING_INTRO = "முக்கியச் செய்தி."
TAMIL_OUTRO = "மேலும் செய்திகளுக்கு இஸ்மா தமிழ் செய்திகளைப் பின்தொடருங்கள்."

DEFAULT_TAMIL_FEMALE_VOICE = "ta-IN-PallaviNeural"
DEFAULT_TAMIL_MALE_VOICE = "ta-IN-ValluvarNeural"
DEFAULT_TAMIL_GOOGLE_FEMALE_VOICE = "ta-IN-Wavenet-A"
DEFAULT_TAMIL_GOOGLE_MALE_VOICE = "ta-IN-Wavenet-B"

_TAMIL_CHAR_RE = re.compile(r"[\u0B80-\u0BFF]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_HANDLE_RE = re.compile(r"(?<!\w)@[A-Za-z0-9_.-]+")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_NUMBER_PERCENT_RE = re.compile(r"(?<!\d)(\d{1,7}(?:\.\d{1,2})?)\s*%")
_CURRENCY_INR_RE = re.compile(r"(?:₹|Rs\.?|INR)\s*(\d{1,7}(?:,\d{2,3})*(?:\.\d{1,2})?)", re.IGNORECASE)
_CURRENCY_USD_RE = re.compile(r"(?:\$|USD)\s*(\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?)", re.IGNORECASE)
_ORDINAL_RE = re.compile(r"\b(\d{1,3})(st|nd|rd|th)\b", re.IGNORECASE)
_COMMA_NUMBER_RE = re.compile(r"(?<!\d)(\d{1,3}(?:,\d{2,3})+)(?!\d)")
_DECIMAL_RE = re.compile(r"(?<!\d)(\d{1,7})\.(\d{1,3})(?!\d)")
_INTEGER_RE = re.compile(r"(?<!\d)(\d{1,7})(?!\d)")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+")
_MULTISPACE_RE = re.compile(r"\s+")
_ALLOWED_KEEP_RE = re.compile(r"[^\u0B80-\u0BFF\s.,!?;:()\-–—]")

# Unexpected non-Tamil scripts (e.g., accidental Bengali/Devanagari hallucinations in Tamil output)
_FOREIGN_SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("Bengali", 0x0980, 0x09FF),
    ("Devanagari", 0x0900, 0x097F),
    ("Gurmukhi", 0x0A00, 0x0A7F),
    ("Gujarati", 0x0A80, 0x0AFF),
    ("Oriya", 0x0B00, 0x0B7F),
    ("Telugu", 0x0C00, 0x0C7F),
    ("Kannada", 0x0C80, 0x0CFF),
    ("Malayalam", 0x0D00, 0x0D7F),
    ("Sinhala", 0x0D80, 0x0DFF),
    ("Arabic", 0x0600, 0x06FF),
    ("Cyrillic", 0x0400, 0x04FF),
    ("Greek", 0x0370, 0x03FF),
    ("Hebrew", 0x0590, 0x05FF),
    ("Thai", 0x0E00, 0x0E7F),
    ("CJK", 0x4E00, 0x9FFF),
    ("Hiragana", 0x3040, 0x309F),
    ("Katakana", 0x30A0, 0x30FF),
    ("Hangul", 0xAC00, 0xD7AF),
)


def detect_foreign_scripts(text: str, expected_lang: str = "ta") -> list[dict[str, str]]:
    """
    Detect accidental non-Tamil script characters (Bengali, Devanagari/Hindi, Telugu,
    Malayalam, Kannada, Arabic, Cyrillic, CJK, etc.) inside Tamil content.
    Returns a deduplicated list of {"script", "char", "codepoint"} dicts.
    """
    if (expected_lang or "ta").strip().lower() != "ta":
        return []
    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for ch in str(text or ""):
        cp = ord(ch)
        for script_name, start, end in _FOREIGN_SCRIPT_RANGES:
            if start <= cp <= end:
                key = f"{script_name}:{cp:04X}"
                if key not in seen:
                    seen.add(key)
                    hits.append({"script": script_name, "char": ch, "codepoint": f"U+{cp:04X}"})
                break
    return hits


def format_foreign_script_error(hits: Sequence[Mapping[str, str]], limit: int = 6) -> str:
    """Format a human-readable diagnostic describing unexpected foreign script characters."""
    if not hits:
        return ""
    scripts = list(dict.fromkeys(str(h.get("script") or "Unknown") for h in hits))
    sample = ", ".join(
        f"{h.get('char', '')} ({h.get('script', 'Unknown')} {h.get('codepoint', '')})"
        for h in hits[:limit]
    )
    return f"Unexpected non-Tamil script detected ({', '.join(scripts)}): {sample}."

# Spoken phrases to strip before wrapping with canonical intro/outro (prevents duplication)
_KNOWN_INTRO_VARIANTS = (
    TAMIL_STANDARD_INTRO,
    "வணக்கம், இது இஸ்மா தமிழ் செய்திகள்.",
    "வணக்கம். இது இஸ்மா தமிழ் செய்திகள்",
    TAMIL_BREAKING_INTRO,
    "முக்கியச் செய்தி",
    "வணக்கம். முக்கியச் செய்தி.",
)
_KNOWN_OUTRO_VARIANTS = (
    TAMIL_OUTRO,
    "மேலும் செய்திகளுக்கு இஸ்மா தமிழ் செய்திகளைப் பின்தொடருங்கள்",
    "மேலும் செய்திகளுக்கு இஸ்மா செய்திகளைப் பின்தொடருங்கள்.",
    "மேலும் செய்திகளுக்கு எங்களைப் பின்தொடருங்கள்.",
)

# Multi-word phrases (matched longest-first, case-insensitive, word boundaries)
TAMIL_PHRASE_MAP: dict[str, str] = {
    "breaking news": "முக்கியச் செய்தி",
    "world news": "உலகச் செய்திகள்",
    "india news": "இந்தியச் செய்திகள்",
    "tamil nadu": "தமிழ்நாடு",
    "artificial intelligence": "செயற்கை நுண்ணறிவு",
    "machine learning": "இயந்திரக் கற்றல்",
    "climate change": "காலநிலை மாற்றம்",
    "united nations": "ஐக்கிய நாடுகள் சபை",
    "united states": "அமெரிக்கா",
    "united kingdom": "பிரிட்டன்",
    "new delhi": "புதுடெல்லி",
    "prime minister": "பிரதமர்",
    "chief minister": "முதலமைச்சர்",
    "foreign minister": "வெளியுறவு அமைச்சர்",
    "finance minister": "நிதியமைச்சர்",
    "defense minister": "பாதுகாப்பு அமைச்சர்",
    "defence minister": "பாதுகாப்பு அமைச்சர்",
    "supreme court": "உச்ச நீதிமன்றம்",
    "high court": "உயர் நீதிமன்றம்",
    "reserve bank": "ரிசர்வ் வங்கி",
    "world health organization": "உலக சுகாதார நிறுவனம்",
    "international monetary fund": "சர்வதேச நாணய நிதியம்",
    "space station": "விண்வெளி நிலையம்",
    "social media": "சமூக வலைதளம்",
    "press release": "செய்திக் குறிப்பு",
    "stock market": "பங்குச் சந்தை",
    "cyber security": "இணையப் பாதுகாப்பு",
    "renewable energy": "புதுப்பிக்கத்தக்க ஆற்றல்",
    "electric vehicle": "மின்சார வாகனம்",
    "electric vehicles": "மின்சார வாகனங்கள்",
    "isma tamil news": "இஸ்மா தமிழ் செய்திகள்",
    "isma news": "இஸ்மா தமிழ் செய்திகள்",
    "newspilot ai": "இஸ்மா தமிழ் செய்திகள்",
    "newspilot": "இஸ்மா தமிழ் செய்திகள்",
    "verified wire": "நம்பகமான செய்தி மூலம்",
    "verified source": "சரிபார்க்கப்பட்ட செய்தி மூலம்",
    "associated press": "அசோசியேட்டட் பிரஸ்",
    "the hindu": "தி இந்து",
    "times of india": "டைம்ஸ் ஆஃப் இந்தியா",
    "hindustan times": "ஹிந்துஸ்தான் டைம்ஸ்",
    "indian express": "இந்தியன் எக்ஸ்பிரஸ்",
    "the guardian": "தி கார்டியன்",
    "new york times": "நியூயார்க் டைம்ஸ்",
    "economic times": "எகனாமிக் டைம்ஸ்",
    "financial express": "ஃபைனான்சியல் எக்ஸ்பிரஸ்",
    "business standard": "பிசினஸ் ஸ்டாண்டர்ட்",
    "bbc news": "பி.பி.சி. செய்திகள்",
    "al jazeera": "அல் ஜசீரா",
    "south africa": "தென்னாப்பிரிக்கா",
    "north korea": "வட கொரியா",
    "south korea": "தென் கொரியா",
    "sri lanka": "இலங்கை",
    "saudi arabia": "சவூதி அரேபியா",
    "hong kong": "ஹாங்காங்",
    "new york": "நியூயார்க்",
    "san francisco": "சான் பிரான்சிஸ்கோ",
    "los angeles": "லாஸ் ஏஞ்சல்ஸ்",
    "middle east": "மத்திய கிழக்கு",
    "per cent": "சதவீதம்",
    "follow for more": "மேலும் செய்திகளுக்குப் பின்தொடருங்கள்",
    "follow us": "எங்களைப் பின்தொடருங்கள்",
    "stay tuned": "தொடர்ந்து இணைந்திருங்கள்",
    "good morning": "காலை வணக்கம்",
    "good evening": "மாலை வணக்கம்",
    "thank you": "நன்றி",
    "live update": "நேரலைச் செய்தி",
    "live updates": "நேரலைச் செய்திகள்",
    "top story": "முக்கியச் செய்தி",
    "latest news": "அண்மைச் செய்திகள்",
}

TAMIL_CATEGORY_LABELS: dict[str, str] = {
    "breaking": "முக்கியச் செய்தி",
    "breaking_news": "முக்கியச் செய்தி",
    "urgent_alert": "அவசரச் செய்தி",
    "tamil_nadu": "தமிழ்நாடு",
    "tamilnadu": "தமிழ்நாடு",
    "india": "இந்தியா",
    "national": "இந்தியா",
    "world": "உலகம்",
    "international": "உலகம்",
    "business": "வணிகம்",
    "economy": "பொருளாதாரம்",
    "finance": "நிதிச் செய்தி",
    "markets": "சந்தை",
    "technology": "தொழில்நுட்பம்",
    "tech": "தொழில்நுட்பம்",
    "science": "அறிவியல்",
    "sports": "விளையாட்டு",
    "cricket": "கிரிக்கெட்",
    "politics": "அரசியல்",
    "entertainment": "பொழுதுபோக்கு",
    "cinema": "சினிமா",
    "health": "நலம்",
    "education": "கல்வி",
    "weather": "வானிலை",
    "environment": "சுற்றுச்சூழல்",
    "general": "செய்திகள்",
    "news": "செய்திகள்",
    "daily_recap": "செய்தித் தொகுப்பு",
}


def localize_tamil_category(category: str | None) -> str:
    key = re.sub(r"[\s\-]+", "_", str(category or "").strip().lower())
    return TAMIL_CATEGORY_LABELS.get(key, "செய்திகள்")

# Single-word terms, acronyms, proper names, and technical words
TAMIL_WORD_MAP: dict[str, str] = {
    # Core required examples & news labels
    "breaking": "முக்கியம்",
    "news": "செய்திகள்",
    "world": "உலகம்",
    "india": "இந்தியா",
    "indian": "இந்திய",
    "technology": "தொழில்நுட்பம்",
    "tech": "தொழில்நுட்பம்",
    "science": "அறிவியல்",
    "ai": "செயற்கை நுண்ணறிவு",
    "ml": "இயந்திரக் கற்றல்",
    "nasa": "நாசா",
    "isro": "இஸ்ரோ",
    "instagram": "இன்ஸ்டாகிராம்",
    "bbc": "பி.பி.சி.",
    "cnn": "சி.என்.என்.",
    "cnbc": "சி.என்.பி.சி.",
    "ndtv": "என்.டி.டி.வி.",
    "bloomberg": "ப்ளூம்பெர்க்",
    "livemint": "லைவ்மின்ட்",
    "mint": "மின்ட்",
    "moneycontrol": "மணிகண்ட்ரோல்",
    "reuters": "ராய்ட்டர்ஸ்",
    "afp": "ஏ.எஃப்.பி.",
    "ap": "ஏ.பி.",
    "ani": "ஏ.என்.ஐ.",
    "pti": "பி.டி.ஐ.",
    "who": "உலக சுகாதார நிறுவனம்",
    "un": "ஐ.நா.",
    "unesco": "யுனெஸ்கோ",
    "unicef": "யுனிசெஃப்",
    "imf": "ஐ.எம்.எஃப்.",
    "nato": "நேட்டோ",
    "eu": "ஐரோப்பிய ஒன்றியம்",
    "g20": "ஜி இருபது",
    "g7": "ஜி ஏழு",
    "brics": "பிரிக்ஸ்",
    "rbi": "ஆர்.பி.ஐ.",
    "sbi": "எஸ்.பி.ஐ.",
    "sebi": "செபி",
    "bcci": "பி.சி.சி.ஐ.",
    "icc": "ஐ.சி.சி.",
    "ipl": "ஐ.பி.எல்.",
    "odi": "ஒரு நாள் போட்டி",
    "t20": "டி இருபது",
    "fifa": "ஃபிஃபா",
    "gdp": "மொத்த உள்நாட்டு உற்பத்தி",
    "gst": "ஜி.எஸ்.டி.",
    "upi": "யு.பி.ஐ.",
    "ev": "மின்சார வாகனம்",
    "it": "தகவல் தொழில்நுட்பம்",
    "ceo": "தலைமைச் செயல் அதிகாரி",
    "pm": "பிரதமர்",
    "cm": "முதலமைச்சர்",
    "mp": "நாடாளுமன்ற உறுப்பினர்",
    "mla": "சட்டமன்ற உறுப்பினர்",
    "usa": "அமெரிக்கா",
    "us": "அமெரிக்கா",
    "uk": "பிரிட்டன்",
    "uae": "ஐக்கிய அரபு அமீரகம்",
    # Platforms & brands
    "google": "கூகுள்",
    "meta": "மெட்டா",
    "facebook": "ஃபேஸ்புக்",
    "whatsapp": "வாட்ஸ்அப்",
    "youtube": "யூடியூப்",
    "twitter": "ட்விட்டர்",
    "telegram": "டெலிகிராம்",
    "apple": "ஆப்பிள்",
    "microsoft": "மைக்ரோசாப்ட்",
    "amazon": "அமேசான்",
    "tesla": "டெஸ்லா",
    "openai": "ஓபன்ஏஐ",
    "gemini": "ஜெமினி",
    "nvidia": "என்விடியா",
    "spacex": "ஸ்பேஸ்எக்ஸ்",
    "netflix": "நெட்ஃப்ளிக்ஸ்",
    "samsung": "சாம்சங்",
    "sony": "சோனி",
    "intel": "இன்டெல்",
    "amd": "ஏ.எம்.டி.",
    "reliance": "ரிலையன்ஸ்",
    "tata": "டாடா",
    "infosys": "இன்ஃபோசிஸ்",
    "tcs": "டி.சி.எஸ்.",
    "wipro": "விப்ரோ",
    "adani": "அதானி",
    "isma": "இஸ்மா",
    "ismanews": "இஸ்மா தமிழ் செய்திகள்",
    # Countries & cities
    "chennai": "சென்னை",
    "coimbatore": "கோவை",
    "madurai": "மதுரை",
    "trichy": "திருச்சி",
    "salem": "சேலம்",
    "delhi": "டெல்லி",
    "mumbai": "மும்பை",
    "bengaluru": "பெங்களூரு",
    "bangalore": "பெங்களூரு",
    "hyderabad": "ஹைதராபாத்",
    "kolkata": "கொல்கத்தா",
    "pune": "புனே",
    "kerala": "கேரளா",
    "karnataka": "கர்நாடகா",
    "america": "அமெரிக்கா",
    "china": "சீனா",
    "japan": "ஜப்பான்",
    "russia": "ரஷ்யா",
    "ukraine": "உக்ரைன்",
    "israel": "இஸ்ரேல்",
    "iran": "ஈரான்",
    "france": "பிரான்ஸ்",
    "germany": "ஜெர்மனி",
    "italy": "இத்தாலி",
    "spain": "ஸ்பெயின்",
    "australia": "ஆஸ்திரேலியா",
    "canada": "கனடா",
    "pakistan": "பாகிஸ்தான்",
    "bangladesh": "வங்கதேசம்",
    "nepal": "நேபாளம்",
    "singapore": "சிங்கப்பூர்",
    "malaysia": "மலேசியா",
    "dubai": "துபாய்",
    "london": "லண்டன்",
    "paris": "பாரிஸ்",
    "tokyo": "டோக்கியோ",
    "washington": "வாஷிங்டன்",
    "europe": "ஐரோப்பா",
    "asia": "ஆசியா",
    "africa": "ஆப்பிரிக்கா",
    "pakistan": "பாகிஸ்தான்",
    # Common broadcast / technical terms
    "update": "அப்டேட்",
    "updates": "அப்டேட்கள்",
    "report": "அறிக்கை",
    "reports": "அறிக்கைகள்",
    "percent": "சதவீதம்",
    "percentage": "சதவீதம்",
    "million": "மில்லியன்",
    "billion": "பில்லியன்",
    "trillion": "டிரில்லியன்",
    "crore": "கோடி",
    "crores": "கோடி",
    "lakh": "லட்சம்",
    "lakhs": "லட்சம்",
    "rupee": "ரூபாய்",
    "rupees": "ரூபாய்",
    "dollar": "டாலர்",
    "dollars": "டாலர்",
    "rocket": "ராக்கெட்",
    "satellite": "செயற்கைக்கோள்",
    "mission": "திட்டம்",
    "launch": "ஏவுதல்",
    "launched": "ஏவப்பட்டது",
    "data": "தரவு",
    "digital": "டிஜிட்டல்",
    "online": "ஆன்லைன்",
    "internet": "இணையம்",
    "app": "செயலி",
    "mobile": "கைபேசி",
    "smartphone": "ஸ்மார்ட்ஃபோன்",
    "video": "வீடியோ",
    "reel": "ரீல்",
    "reels": "ரீல்ஸ்",
    "photo": "புகைப்படம்",
    "image": "படம்",
    "live": "நேரலை",
    "climate": "காலநிலை",
    "cyclone": "புயல்",
    "monsoon": "பருவமழை",
    "rain": "மழை",
    "weather": "வானிலை",
    "earthquake": "நிலநடுக்கம்",
    "health": "சுகாதாரம்",
    "vaccine": "தடுப்பூசி",
    "economy": "பொருளாதாரம்",
    "market": "சந்தை",
    "bank": "வங்கி",
    "government": "அரசு",
    "parliament": "நாடாளுமன்றம்",
    "election": "தேர்தல்",
    "elections": "தேர்தல்கள்",
    "police": "காவல்துறை",
    "court": "நீதிமன்றம்",
    "sports": "விளையாட்டு",
    "cricket": "கிரிக்கெட்",
    "football": "கால்பந்து",
    "match": "போட்டி",
    "gold": "தங்கம்",
    "silver": "வெள்ளி",
    "petrol": "பெட்ரோல்",
    "diesel": "டீசல்",
    "source": "செய்தி மூலம்",
    "official": "அதிகாரப்பூர்வ",
    "verified": "சரிபார்க்கப்பட்ட",
    "today": "இன்று",
    "yesterday": "நேற்று",
    "tomorrow": "நாளை",
    "and": "மற்றும்",
    "or": "அல்லது",
    "the": "",
    "of": "",
    "in": "",
    "on": "",
    "for": "",
    "to": "",
    "by": "",
    "with": "",
    "from": "",
    "at": "",
    "via": "வழியாக",
    "vs": "எதிராக",
    "rs": "ரூபாய்",
    "inr": "ரூபாய்",
    "usd": "டாலர்",
    "km": "கிலோமீட்டர்",
    "kg": "கிலோகிராம்",
    "mw": "மெகாவாட்",
    "gw": "கிகாவாட்",
    "am": "காலை",
    "pm.": "மாலை",
    "ist": "இந்திய நேரப்படி",
    "utc": "உலக நேரப்படி",
}

# Tamil cardinal numbers
_TA_UNITS = [
    "பூஜ்ஜியம்",
    "ஒன்று",
    "இரண்டு",
    "மூன்று",
    "நான்கு",
    "ஐந்து",
    "ஆறு",
    "ஏழு",
    "எட்டு",
    "ஒன்பது",
]
_TA_TEENS = {
    10: "பத்து",
    11: "பதினொன்று",
    12: "பன்னிரண்டு",
    13: "பதின்மூன்று",
    14: "பதினான்கு",
    15: "பதினைந்து",
    16: "பதினாறு",
    17: "பதினேழு",
    18: "பதினெட்டு",
    19: "பத்தொன்பது",
}
_TA_TENS_EXACT = {
    20: "இருபது",
    30: "முப்பது",
    40: "நாற்பது",
    50: "ஐம்பது",
    60: "அறுபது",
    70: "எழுபது",
    80: "எண்பது",
    90: "தொண்ணூறு",
}
_TA_TENS_PREFIX = {
    20: "இருபத்து ",
    30: "முப்பத்து ",
    40: "நாற்பத்து ",
    50: "ஐம்பத்து ",
    60: "அறுபத்து ",
    70: "எழுபத்து ",
    80: "எண்பத்து ",
    90: "தொண்ணூற்று ",
}
_TA_TENS_COMBINED = {
    (20, 1): "இருபத்தொன்று",
    (20, 2): "இருபத்திரண்டு",
    (20, 3): "இருபத்து மூன்று",
    (20, 4): "இருபத்து நான்கு",
    (20, 5): "இருபத்தைந்து",
    (20, 6): "இருபத்தாறு",
    (20, 7): "இருபத்தேழு",
    (20, 8): "இருபத்தெட்டு",
    (20, 9): "இருபத்தொன்பது",
    (30, 1): "முப்பத்தொன்று",
    (30, 2): "முப்பத்திரண்டு",
    (30, 5): "முப்பத்தைந்து",
    (30, 6): "முப்பத்தாறு",
    (30, 7): "முப்பத்தேழு",
    (30, 8): "முப்பத்தெட்டு",
    (30, 9): "முப்பத்தொன்பது",
    (40, 1): "நாற்பத்தொன்று",
    (40, 2): "நாற்பத்திரண்டு",
    (40, 5): "நாற்பத்தைந்து",
    (40, 6): "நாற்பத்தாறு",
    (40, 7): "நாற்பத்தேழு",
    (40, 8): "நாற்பத்தெட்டு",
    (40, 9): "நாற்பத்தொன்பது",
    (50, 1): "ஐம்பத்தொன்று",
    (50, 2): "ஐம்பத்திரண்டு",
    (50, 5): "ஐம்பத்தைந்து",
    (50, 6): "ஐம்பத்தாறு",
    (50, 7): "ஐம்பத்தேழு",
    (50, 8): "ஐம்பத்தெட்டு",
    (50, 9): "ஐம்பத்தொன்பது",
    (60, 1): "அறுபத்தொன்று",
    (60, 2): "அறுபத்திரண்டு",
    (60, 5): "அறுபத்தைந்து",
    (60, 6): "அறுபத்தாறு",
    (60, 7): "அறுபத்தேழு",
    (60, 8): "அறுபத்தெட்டு",
    (60, 9): "அறுபத்தொன்பது",
    (70, 1): "எழுபத்தொன்று",
    (70, 2): "எழுபத்திரண்டு",
    (70, 5): "எழுபத்தைந்து",
    (70, 6): "எழுபத்தாறு",
    (70, 7): "எழுபத்தேழு",
    (70, 8): "எழுபத்தெட்டு",
    (70, 9): "எழுபத்தொன்பது",
    (80, 1): "எண்பத்தொன்று",
    (80, 2): "எண்பத்திரண்டு",
    (80, 5): "எண்பத்தைந்து",
    (80, 6): "எண்பத்தாறு",
    (80, 7): "எண்பத்தேழு",
    (80, 8): "எண்பத்தெட்டு",
    (80, 9): "எண்பத்தொன்பது",
    (90, 1): "தொண்ணூற்றொன்று",
    (90, 2): "தொண்ணூற்றிரண்டு",
    (90, 5): "தொண்ணூற்றைந்து",
    (90, 6): "தொண்ணூற்றாறு",
    (90, 7): "தொண்ணூற்றேழு",
    (90, 8): "தொண்ணூற்றெட்டு",
    (90, 9): "தொண்ணூற்றொன்பது",
}
_TA_HUNDREDS_EXACT = {
    1: "நூறு",
    2: "இருநூறு",
    3: "முந்நூறு",
    4: "நானூறு",
    5: "ஐநூறு",
    6: "அறுநூறு",
    7: "எழுநூறு",
    8: "எண்ணூறு",
    9: "தொள்ளாயிரம்",
}
_TA_HUNDREDS_PREFIX = {
    1: "நூற்று ",
    2: "இருநூற்று ",
    3: "முந்நூற்று ",
    4: "நானூற்று ",
    5: "ஐநூற்று ",
    6: "அறுநூற்று ",
    7: "எழுநூற்று ",
    8: "எண்ணூற்று ",
    9: "தொள்ளாயிரத்து ",
}
_TA_THOUSANDS_EXACT = {
    1: "ஆயிரம்",
    2: "இரண்டாயிரம்",
    3: "மூவாயிரம்",
    4: "நான்காயிரம்",
    5: "ஐயாயிரம்",
    6: "ஆறாயிரம்",
    7: "ஏழாயிரம்",
    8: "எட்டாயிரம்",
    9: "ஒன்பதாயிரம்",
}
_TA_THOUSANDS_PREFIX = {
    1: "ஆயிரத்து ",
    2: "இரண்டாயிரத்து ",
    3: "மூவாயிரத்து ",
    4: "நான்காயிரத்து ",
    5: "ஐயாயிரத்து ",
    6: "ஆறாயிரத்து ",
    7: "ஏழாயிரத்து ",
    8: "எட்டாயிரத்து ",
    9: "ஒன்பதாயிரத்து ",
}

_TA_ORDINALS = {
    1: "முதல்",
    2: "இரண்டாவது",
    3: "மூன்றாவது",
    4: "நான்காவது",
    5: "ஐந்தாவது",
    6: "ஆறாவது",
    7: "ஏழாவது",
    8: "எட்டாவது",
    9: "ஒன்பதாவது",
    10: "பத்தாவது",
}

_COMPILED_PHRASES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"(?<![A-Za-z0-9]){re.escape(src)}(?![A-Za-z0-9])", re.IGNORECASE), dst)
    for src, dst in sorted(TAMIL_PHRASE_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)
]
_COMPILED_WORDS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"(?<![A-Za-z0-9]){re.escape(src)}(?![A-Za-z0-9])", re.IGNORECASE), dst)
    for src, dst in sorted(TAMIL_WORD_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)
]


def is_valid_tamil_voice_id(voice_id: str | None) -> bool:
    """Return True only when voice_id explicitly targets Tamil speech synthesis."""
    vid = str(voice_id or "").strip()
    if not vid:
        return False
    lower = vid.lower()
    return lower.startswith("ta-") or lower.startswith("ta_")


def number_to_tamil_words(num: int) -> str:
    """Convert non-negative integers (0..9,99,99,999) to natural spoken Tamil words."""
    n = int(num)
    if n < 0:
        return f"மைனஸ் {number_to_tamil_words(-n)}"
    if n < 10:
        return _TA_UNITS[n]
    if n < 20:
        return _TA_TEENS[n]
    if n < 100:
        tens = (n // 10) * 10
        rem = n % 10
        if rem == 0:
            return _TA_TENS_EXACT[tens]
        if (tens, rem) in _TA_TENS_COMBINED:
            return _TA_TENS_COMBINED[(tens, rem)]
        return f"{_TA_TENS_PREFIX[tens]}{_TA_UNITS[rem]}"
    if n < 1000:
        hundreds = n // 100
        rem = n % 100
        if rem == 0:
            return _TA_HUNDREDS_EXACT[hundreds]
        return f"{_TA_HUNDREDS_PREFIX[hundreds]}{number_to_tamil_words(rem)}"
    if n < 100_000:
        thousands = n // 1000
        rem = n % 1000
        if thousands in _TA_THOUSANDS_EXACT:
            if rem == 0:
                return _TA_THOUSANDS_EXACT[thousands]
            return f"{_TA_THOUSANDS_PREFIX[thousands]}{number_to_tamil_words(rem)}"
        th_words = number_to_tamil_words(thousands)
        if rem == 0:
            return f"{th_words} ஆயிரம்"
        return f"{th_words} ஆயிரத்து {number_to_tamil_words(rem)}"
    if n < 10_000_000:
        lakhs = n // 100_000
        rem = n % 100_000
        lakh_prefix = "ஒரு" if lakhs == 1 else number_to_tamil_words(lakhs)
        if rem == 0:
            return f"{lakh_prefix} லட்சம்"
        return f"{lakh_prefix} லட்சத்து {number_to_tamil_words(rem)}"
    crores = n // 10_000_000
    rem = n % 10_000_000
    crore_prefix = "ஒரு" if crores == 1 else number_to_tamil_words(crores)
    if rem == 0:
        return f"{crore_prefix} கோடி"
    return f"{crore_prefix} கோடியே {number_to_tamil_words(rem)}"


def _decimal_to_tamil_words(whole_str: str, frac_str: str) -> str:
    whole_val = number_to_tamil_words(int(whole_str))
    frac_digits = " ".join(_TA_UNITS[int(ch)] for ch in frac_str if ch.isdigit())
    return f"{whole_val} புள்ளி {frac_digits}".strip()


def _replace_number_token(raw: str) -> str:
    cleaned = raw.replace(",", "").strip()
    if "." in cleaned:
        whole, frac = cleaned.split(".", 1)
        return _decimal_to_tamil_words(whole or "0", frac or "0")
    try:
        return number_to_tamil_words(int(cleaned))
    except ValueError:
        return ""


def _clean_whitespace_and_punctuation(text: str) -> str:
    cleaned = text.replace("।", ".")
    cleaned = cleaned.replace("&", " மற்றும் ")
    cleaned = cleaned.replace("+", " ")
    cleaned = cleaned.replace("#", "")
    cleaned = _ALLOWED_KEEP_RE.sub(" ", cleaned)
    # Collapse repeated punctuation and tidy spaces before punctuation
    cleaned = re.sub(r"\s+([.,!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"([.,!?;:]){2,}", r"\1", cleaned)
    # Only insert a space after sentence punctuation when followed by a non-space and not inside dotted acronyms like பி.பி.சி.
    cleaned = re.sub(r"([!?])([^\s])", r"\1 \2", cleaned)
    cleaned = re.sub(r"(\.)([^\s])", lambda m: m.group(0), cleaned)
    cleaned = re.sub(r"(,)([^\s])", r"\1 \2", cleaned)
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def normalize_tamil_narration(
    text: str,
    *,
    pronunciation_map: Mapping[str, Any] | None = None,
) -> str:
    """
    Convert English terms, names, abbreviations, percentages, currencies, and numbers
    into natural spoken Tamil script suitable for Tamil TTS synthesis.
    """
    out = str(text or "")
    if not out.strip():
        return ""

    # Strip markdown links keeping label, URLs, and @handles so TTS never reads links
    out = _MARKDOWN_LINK_RE.sub(r"\1", out)
    out = _URL_RE.sub(" ", out)
    out = _HANDLE_RE.sub(" ", out)

    # 1. Apply workspace-saved pronunciation overrides first (only string key/value pairs)
    if pronunciation_map and isinstance(pronunciation_map, Mapping):
        string_overrides = [
            (str(k).strip(), str(v).strip())
            for k, v in pronunciation_map.items()
            if isinstance(k, str)
            and isinstance(v, str)
            and str(k).strip()
            and not str(k).strip().startswith("_")
        ]
        for src, dst in sorted(string_overrides, key=lambda kv: len(kv[0]), reverse=True):
            pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(src)}(?![A-Za-z0-9])", re.IGNORECASE)
            out = pattern.sub(dst, out)

    # 2. Apply multi-word Tamil phrases before single words
    for pattern, dst in _COMPILED_PHRASES:
        out = pattern.sub(dst, out)

    # 3. Convert percentages, currencies, ordinals, comma-formatted numbers, decimals, integers
    out = _NUMBER_PERCENT_RE.sub(lambda m: f"{_replace_number_token(m.group(1))} சதவீதம்", out)
    out = _CURRENCY_INR_RE.sub(lambda m: f"{_replace_number_token(m.group(1))} ரூபாய்", out)
    out = _CURRENCY_USD_RE.sub(lambda m: f"{_replace_number_token(m.group(1))} டாலர்", out)
    out = _ORDINAL_RE.sub(
        lambda m: _TA_ORDINALS.get(int(m.group(1)), f"{number_to_tamil_words(int(m.group(1)))} ஆவது"),
        out,
    )
    out = _COMMA_NUMBER_RE.sub(lambda m: _replace_number_token(m.group(1)), out)
    out = _DECIMAL_RE.sub(lambda m: _decimal_to_tamil_words(m.group(1), m.group(2)), out)
    out = _INTEGER_RE.sub(lambda m: number_to_tamil_words(int(m.group(1))), out)

    # 4. Apply single-word news terms, proper nouns, and acronyms
    for pattern, dst in _COMPILED_WORDS:
        out = pattern.sub(dst, out)

    # 5. Preserve untranslated Latin words AND unexpected foreign Indic/other scripts
    # so strict validation rejects/rewrites them instead of silently dropping facts.
    foreign_chars = "".join(
        ch for ch in out
        if any(start <= ord(ch) <= end for _, start, end in _FOREIGN_SCRIPT_RANGES)
    )
    out = out.replace("।", ".").replace("&", " மற்றும் ").replace("#", "")
    out = _URL_RE.sub(" ", out)
    if foreign_chars:
        out = re.sub(
            r"[^\u0B80-\u0BFFA-Za-z\u0900-\u0DFF\u0600-\u06FF\u0400-\u04FF\u0370-\u03FF\u0590-\u05FF\u0E00-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\s.,!?;:()\-–—]",
            " ",
            out,
        )
    else:
        out = re.sub(r"[^\u0B80-\u0BFFA-Za-z\s.,!?;:()\-–—]", " ", out)
    out = re.sub(r"\s+([.,!?;:])", r"\1", out)
    out = re.sub(r"([.,!?;:]){2,}", r"\1", out)
    out = re.sub(r"([!?])([^\s])", r"\1 \2", out)
    out = _MULTISPACE_RE.sub(" ", out).strip()
    return out


def validate_tamil_narration(
    text: str,
    *,
    min_tamil_chars: int = 12,
) -> tuple[bool, list[str], list[str]]:
    """
    Strictly validate that a finalized Tamil Reel narration script contains meaningful
    Tamil Unicode speech and ZERO remaining untranslated English/Roman-script words.
    """
    cleaned = str(text or "").strip()
    reasons: list[str] = []
    if not cleaned:
        return False, ["Tamil narration script is empty."], []

    tamil_count = len(_TAMIL_CHAR_RE.findall(cleaned))
    if tamil_count < min_tamil_chars:
        reasons.append(
            f"Tamil narration has too few Tamil characters ({tamil_count} < {min_tamil_chars})."
        )

    offending = list(dict.fromkeys(_LATIN_WORD_RE.findall(cleaned)))
    if offending:
        sample = ", ".join(offending[:8])
        reasons.append(
            f"Untranslated English/Roman-script text remains in Tamil narration: {sample}."
        )

    foreign_hits = detect_foreign_scripts(cleaned, expected_lang="ta")
    if foreign_hits:
        reasons.append(format_foreign_script_error(foreign_hits))
        offending.extend(f"{h['char']}({h['codepoint']})" for h in foreign_hits[:8])

    return len(reasons) == 0, reasons, offending


_ASS_STYLE_LINE_RE = re.compile(r"^\s*(?:\[|Format:|Style:|ScriptType:|PlayRes|WrapStyle:|ScaledBorder|YCbCr)")
_ASS_DIALOGUE_PREFIX_RE = re.compile(r"^\s*Dialogue:\s*[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,", re.IGNORECASE)
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_SRT_TIMECODE_RE = re.compile(r"^\s*\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,\.]\d{3}.*$")
_HASHTAG_LATIN_RE = re.compile(r"(?<!\w)#[A-Za-z0-9_]+")
_SUBTITLE_BRAND_TOKEN_RE = re.compile(r"\b(?:BroadcastSub|IsmaNEWS)\b")


def strip_subtitle_markup(text: str) -> str:
    """Extract only displayed cue text from SRT or ASS v4+ subtitles without altering cue characters."""
    raw = str(text or "")
    if not raw.strip():
        return ""
    lines_out: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.isdigit() or _SRT_TIMECODE_RE.match(stripped):
            continue
        if _ASS_STYLE_LINE_RE.match(stripped):
            continue
        if stripped.lower().startswith("dialogue:"):
            stripped = _ASS_DIALOGUE_PREFIX_RE.sub("", stripped)
            stripped = _ASS_TAG_RE.sub("", stripped)
            stripped = stripped.replace(r"\N", " ").replace(r"\n", " ")
        stripped = stripped.strip()
        if stripped:
            lines_out.append(stripped)
    return _MULTISPACE_RE.sub(" ", " ".join(lines_out)).strip()


def validate_tamil_visual_text(
    text: str,
    *,
    field_name: str = "text",
    min_tamil_chars: int = 2,
    allow_empty: bool = False,
    allow_hashtags: bool = False,
    allow_brand_tokens: Sequence[str] = ("ismanews",),
) -> tuple[bool, list[str], list[str]]:
    """
    Validate a Tamil visual/editorial field (headline, on_screen_text, opening_hook,
    ticker, summary, caption).
    - Never strips foreign/Bengali/Devanagari characters; always inspects raw text.
    - Rejects any non-Tamil script characters (Bengali, Devanagari, Telugu, etc.).
    - Rejects missing Tamil script and untranslated English sentences/words.
    """
    cleaned = str(text or "").strip()
    if not cleaned:
        if allow_empty:
            return True, [], []
        return False, [f"Tamil {field_name} is empty."], []

    reasons: list[str] = []
    offending: list[str] = []

    foreign_hits = detect_foreign_scripts(cleaned, expected_lang="ta")
    if foreign_hits:
        reasons.append(f"{field_name}: {format_foreign_script_error(foreign_hits)}")
        offending.extend(f"{h['char']}({h['codepoint']})" for h in foreign_hits[:8])

    tamil_count = len(_TAMIL_CHAR_RE.findall(cleaned))
    if tamil_count < min_tamil_chars:
        reasons.append(
            f"{field_name}: Tamil text has too few Tamil characters ({tamil_count} < {min_tamil_chars})."
        )

    scan = _URL_RE.sub(" ", cleaned)
    if allow_hashtags:
        scan = _HASHTAG_LATIN_RE.sub(" ", scan)
    allowed_lower = {str(t).strip().lower() for t in allow_brand_tokens if str(t).strip()}
    latin_tokens = [
        tok for tok in dict.fromkeys(_LATIN_WORD_RE.findall(scan))
        if tok.lower() not in allowed_lower
    ]
    if latin_tokens:
        sample = ", ".join(latin_tokens[:8])
        reasons.append(
            f"{field_name}: Untranslated English/Roman-script text remains ({sample})."
        )
        offending.extend(latin_tokens[:8])

    return len(reasons) == 0, reasons, offending


def validate_tamil_video_bundle(
    *,
    scenes: Sequence[Mapping[str, Any]] = (),
    narration_script: str = "",
    opening_hook: str = "",
    closing_message: str = "",
    ticker: str = "",
    subtitles_srt: str = "",
    subtitles_ass: str = "",
    summary: str = "",
    caption: str = "",
    title: str = "",
    require_opening_hook: bool = False,
    require_narration_script: bool = True,
    min_narration_chars: int = 12,
    min_scene_narration_chars: int = 4,
    pronunciation_map: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Validate EVERY Tamil Reel field (visual + spoken + subtitles + summary/caption)
    before saving or rendering. Never strips characters or alters facts.
    """
    field_errors: dict[str, list[str]] = {}
    all_errors: list[str] = []
    foreign_hits_all: list[dict[str, str]] = []
    seen_foreign: set[str] = set()

    def _record(key: str, errs: list[str], raw_val: str) -> None:
        if errs:
            field_errors.setdefault(key, []).extend(errs)
            all_errors.extend(errs)
        for h in detect_foreign_scripts(raw_val, expected_lang="ta"):
            fkey = f"{h['script']}:{h['codepoint']}"
            if fkey not in seen_foreign:
                seen_foreign.add(fkey)
                foreign_hits_all.append(h)

    if title and str(title).strip():
        ok, errs, _ = validate_tamil_visual_text(
            title, field_name="title", min_tamil_chars=2, allow_empty=True
        )
        _record("title", [] if ok else errs, title)

    if opening_hook or require_opening_hook:
        ok, errs, _ = validate_tamil_visual_text(
            opening_hook,
            field_name="opening_hook",
            min_tamil_chars=2,
            allow_empty=not require_opening_hook,
        )
        _record("opening_hook", [] if ok else errs, opening_hook)

    if closing_message and str(closing_message).strip():
        ok, errs, _ = validate_tamil_visual_text(
            closing_message, field_name="closing_message", min_tamil_chars=4, allow_empty=True
        )
        _record("closing_message", [] if ok else errs, closing_message)

    if ticker and str(ticker).strip():
        ok, errs, _ = validate_tamil_visual_text(
            ticker, field_name="ticker", min_tamil_chars=2, allow_empty=True
        )
        _record("ticker", [] if ok else errs, ticker)

    if narration_script or require_narration_script:
        raw_ns = str(narration_script or "")
        foreign_ns = detect_foreign_scripts(raw_ns, expected_lang="ta")
        norm_ns = normalize_tamil_narration(raw_ns, pronunciation_map=pronunciation_map)
        ok, errs, _ = validate_tamil_narration(norm_ns, min_tamil_chars=min_narration_chars)
        ns_errs: list[str] = []
        if foreign_ns:
            ns_errs.append(f"narration_script: {format_foreign_script_error(foreign_ns)}")
        if not ok:
            ns_errs.extend(errs)
        _record("narration_script", ns_errs, raw_ns)

    if subtitles_srt and str(subtitles_srt).strip():
        cue_srt = strip_subtitle_markup(subtitles_srt)
        foreign_srt = detect_foreign_scripts(cue_srt, expected_lang="ta")
        ok, errs, _ = validate_tamil_narration(cue_srt, min_tamil_chars=min_narration_chars)
        srt_errs: list[str] = []
        if foreign_srt:
            srt_errs.append(f"subtitles_srt: {format_foreign_script_error(foreign_srt)}")
        if not ok:
            srt_errs.extend(f"subtitles_srt: {e}" for e in errs)
        _record("subtitles_srt", srt_errs, cue_srt)

    if subtitles_ass and str(subtitles_ass).strip():
        cue_ass = _SUBTITLE_BRAND_TOKEN_RE.sub(" ", strip_subtitle_markup(subtitles_ass)).strip()
        foreign_ass = detect_foreign_scripts(cue_ass, expected_lang="ta")
        ok, errs, _ = validate_tamil_narration(cue_ass, min_tamil_chars=min_narration_chars)
        ass_errs: list[str] = []
        if foreign_ass:
            ass_errs.append(f"subtitles_ass: {format_foreign_script_error(foreign_ass)}")
        if not ok:
            ass_errs.extend(f"subtitles_ass: {e}" for e in errs)
        _record("subtitles_ass", ass_errs, cue_ass)

    if summary and str(summary).strip():
        ok, errs, _ = validate_tamil_visual_text(
            summary, field_name="summary", min_tamil_chars=6, allow_empty=True
        )
        _record("summary", [] if ok else errs, summary)

    if caption and str(caption).strip():
        ok, errs, _ = validate_tamil_visual_text(
            caption, field_name="caption", min_tamil_chars=4, allow_empty=True, allow_hashtags=True
        )
        _record("caption", [] if ok else errs, caption)

    for idx, sc in enumerate(scenes, start=1):
        sc_head = str(sc.get("headline") or "")
        ok_h, errs_h, _ = validate_tamil_visual_text(
            sc_head,
            field_name=f"scene[{idx}].headline",
            min_tamil_chars=2,
            allow_empty=False,
        )
        _record(f"scene[{idx}].headline", [] if ok_h else errs_h, sc_head)

        sc_ost = str(sc.get("on_screen_text") or "")
        if sc_ost.strip():
            ok_o, errs_o, _ = validate_tamil_visual_text(
                sc_ost,
                field_name=f"scene[{idx}].on_screen_text",
                min_tamil_chars=2,
                allow_empty=True,
            )
            _record(f"scene[{idx}].on_screen_text", [] if ok_o else errs_o, sc_ost)

        sc_narr_raw = str(sc.get("narration_text") or "")
        foreign_sc_n = detect_foreign_scripts(sc_narr_raw, expected_lang="ta")
        norm_sc_n = normalize_tamil_narration(sc_narr_raw, pronunciation_map=pronunciation_map)
        ok_n, errs_n, _ = validate_tamil_narration(norm_sc_n, min_tamil_chars=min_scene_narration_chars)
        sc_n_errs: list[str] = []
        if foreign_sc_n:
            sc_n_errs.append(f"scene[{idx}].narration_text: {format_foreign_script_error(foreign_sc_n)}")
        if not ok_n:
            sc_n_errs.extend(f"scene[{idx}].narration_text: {e}" for e in errs_n)
        _record(f"scene[{idx}].narration_text", sc_n_errs, sc_narr_raw)

        sc_credit = str(sc.get("source_credit") or "")
        if sc_credit.strip():
            foreign_cr = detect_foreign_scripts(sc_credit, expected_lang="ta")
            if foreign_cr:
                _record(
                    f"scene[{idx}].source_credit",
                    [f"scene[{idx}].source_credit: {format_foreign_script_error(foreign_cr)}"],
                    sc_credit,
                )

    return {
        "is_valid": len(all_errors) == 0,
        "errors": list(dict.fromkeys(all_errors)),
        "field_errors": field_errors,
        "foreign_script_hits": foreign_hits_all,
    }


def is_confirmed_breaking_news(
    *,
    template_id: str = "",
    video_type: str = "",
    category: str = "",
    is_breaking: bool = False,
    verification_status: str = "",
) -> bool:
    """
    Return True ONLY for confirmed breaking news.
    Never triggers breaking intro on unverified or pending stories.
    """
    ver = str(verification_status or "").strip().lower()
    if ver and ver not in {"verified", "fact_checked", "editorial_approved", "approved", "multiple_sources"}:
        return False
    tpl = str(template_id or "").strip().lower()
    vt = str(video_type or "").strip().lower()
    cat = str(category or "").strip().lower()
    if is_breaking:
        return True
    if tpl in {"breaking_news", "ta_breaking_news", "breaking"}:
        return True
    if vt == "breaking":
        return True
    if cat in {"breaking", "breaking_news"}:
        return True
    return False


def _strip_edge_phrase(text: str, variants: Sequence[str], *, at_start: bool) -> str:
    cleaned = text.strip()
    for phrase in variants:
        if at_start and cleaned.startswith(phrase):
            cleaned = cleaned[len(phrase):].lstrip(" .,-–—")
        elif not at_start and cleaned.endswith(phrase):
            cleaned = cleaned[:-len(phrase)].rstrip(" .,-–—")
    return cleaned


def _deduplicate_sentences(text: str) -> str:
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(text.strip()) if p.strip()]
    seen: set[str] = set()
    kept: list[str] = []
    for part in parts:
        key = re.sub(r"[\s.,!?;:()\-–—]+", "", part).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        if not part.endswith((".", "!", "?")):
            part = f"{part}."
        kept.append(part)
    return " ".join(kept)


_SPOKEN_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_SPOKEN_SOURCE_CLAUSE_RE = re.compile(
    r"(?:^|(?<=[\s.!?।]))"
    r"(?:ஆதாரம்|மூலம்|புகைப்படம்(?:\s*உபயம்|\s*நன்றி)?|பட\s*உபயம்|பட\s*நன்றி|"
    r"source|sources|verified\s+via|photo\s+credit|image\s+credit|image\s+courtesy|"
    r"photo\s+courtesy|credit|courtesy|via)"
    r"\s*[:\-–—]\s*[^.!?।]*[.!?।]?",
    re.IGNORECASE,
)
_SPOKEN_TRAILING_SOURCE_RE = re.compile(
    r"(?:^|(?<=[\s.!?।]))"
    r"(?:ஆதாரம்|verified\s+via|reported\s+by\s+source|photo\s+by|image\s+by)"
    r"\s+[^.!?।]{1,90}[.!?।]?\s*$",
    re.IGNORECASE,
)


def strip_spoken_source_credits(
    text: str,
    *,
    publisher_names: Sequence[str] = (),
) -> str:
    """
    Remove URLs, image credits, and standalone/trailing 'Source:' / 'ஆதாரம்:' readouts
    from spoken narration text without stripping genuine factual reporting attribution
    embedded inside news sentences (e.g. 'ஐ.நா. அறிக்கையின்படி...').
    """
    if not text:
        return ""
    cleaned = _SPOKEN_URL_RE.sub(" ", str(text))
    cleaned = _SPOKEN_SOURCE_CLAUSE_RE.sub(" ", cleaned)
    cleaned = _SPOKEN_TRAILING_SOURCE_RE.sub(" ", cleaned)

    pub_norms = {
        re.sub(r"[\s.,:;!?\-–—]+", "", str(p or "")).lower()
        for p in (publisher_names or ())
        if str(p or "").strip()
    }
    if pub_norms:
        parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
        kept_parts: list[str] = []
        for part in parts:
            norm_part = re.sub(r"[\s.,:;!?\-–—]+", "", part).lower()
            is_bare_pub = norm_part in pub_norms
            is_prefixed_pub = any(
                norm_part == f"ஆதாரம்{pn}" or norm_part == f"source{pn}" or norm_part == f"verifiedvia{pn}"
                for pn in pub_norms
            )
            if is_bare_pub or is_prefixed_pub:
                continue
            kept_parts.append(part)
        cleaned = " ".join(kept_parts)

    return _MULTISPACE_RE.sub(" ", cleaned).strip(" ,;:-–—")


def prepare_tamil_reel_narration(
    body_text: str,
    *,
    headline: str = "",
    is_breaking: bool = False,
    pronunciation_map: Mapping[str, Any] | None = None,
    publisher_names: Sequence[str] = (),
    include_intro: bool = True,
    include_outro: bool = True,
    min_tamil_chars: int = 12,
) -> dict[str, Any]:
    """
    Normalize, deduplicate, strip spoken source/credit/URL readouts, wrap with natural
    Tamil anchor outro (and optional intro), and validate a complete spoken Reel narration
    script before TTS generation.
    """
    intro = TAMIL_BREAKING_INTRO if is_breaking else TAMIL_STANDARD_INTRO
    outro = TAMIL_OUTRO

    cleaned_body = strip_spoken_source_credits(body_text, publisher_names=publisher_names)
    cleaned_headline = strip_spoken_source_credits(headline, publisher_names=publisher_names) if headline else ""

    norm_body = normalize_tamil_narration(cleaned_body, pronunciation_map=pronunciation_map)
    norm_body = _strip_edge_phrase(norm_body, _KNOWN_INTRO_VARIANTS, at_start=True)
    norm_body = _strip_edge_phrase(norm_body, _KNOWN_OUTRO_VARIANTS, at_start=False)

    # Remove standalone repeated intro/outro occurrences inside body text
    for variant in (*_KNOWN_INTRO_VARIANTS, *_KNOWN_OUTRO_VARIANTS):
        if variant and variant in norm_body:
            norm_body = norm_body.replace(variant, " ")

    norm_body = strip_spoken_source_credits(norm_body, publisher_names=publisher_names)

    norm_headline = normalize_tamil_narration(cleaned_headline, pronunciation_map=pronunciation_map) if cleaned_headline else ""
    if norm_headline:
        norm_headline = _strip_edge_phrase(norm_headline, _KNOWN_INTRO_VARIANTS, at_start=True)
        norm_headline = _strip_edge_phrase(norm_headline, _KNOWN_OUTRO_VARIANTS, at_start=False)
        norm_headline = strip_spoken_source_credits(norm_headline, publisher_names=publisher_names)
        norm_body = f"{norm_headline}. {norm_body}".strip() if norm_body else f"{norm_headline}."

    norm_body = _clean_whitespace_and_punctuation(norm_body) if not _LATIN_WORD_RE.search(norm_body) else _MULTISPACE_RE.sub(" ", norm_body).strip()
    norm_body = _deduplicate_sentences(norm_body)

    segments: list[str] = []
    if include_intro:
        segments.append(intro)
    if norm_body:
        segments.append(norm_body)
    if include_outro:
        segments.append(outro)

    final_script = _MULTISPACE_RE.sub(" ", " ".join(segments)).strip()
    is_valid, reasons, offending = validate_tamil_narration(final_script, min_tamil_chars=min_tamil_chars)
    return {
        "script": final_script,
        "intro": intro if include_intro else "",
        "body": norm_body,
        "outro": outro if include_outro else "",
        "is_valid": is_valid,
        "reasons": reasons,
        "offending_tokens": offending,
    }


def pick_preferred_tamil_voice_entry(voices: Sequence[Any]) -> Any | None:
    """
    Choose the saved Tamil voice preference for a workspace without ever picking an English voice.
    Priority:
      1. Saved Tamil voice flagged as default/preferred inside pronunciation_map metadata
         (e.g. {"is_default": True} or {"preferred": True} or {"default": True}).
      2. Default ta-IN-ValluvarNeural (natural Tamil male voice — never silently falls back to Pallavi).
      3. First valid ta-* voice ONLY if ta-IN-ValluvarNeural is not present and no explicit default exists.
    """
    valid_tamil = [
        v for v in voices
        if str(getattr(v, "language", "") or "").lower() == "ta"
        and is_valid_tamil_voice_id(getattr(v, "voice_id", None))
    ]
    if not valid_tamil:
        return None

    for v in valid_tamil:
        pmap = getattr(v, "pronunciation_map", None)
        if isinstance(pmap, Mapping) and (
            pmap.get("is_default") is True
            or pmap.get("default") is True
            or pmap.get("preferred") is True
            or pmap.get("auto_reel_default") is True
        ):
            return v

    for v in valid_tamil:
        if str(getattr(v, "voice_id", "") or "").strip() == DEFAULT_TAMIL_MALE_VOICE:
            return v

    for v in valid_tamil:
        if str(getattr(v, "voice_id", "") or "").strip() != DEFAULT_TAMIL_FEMALE_VOICE:
            return v

    return valid_tamil[0]
