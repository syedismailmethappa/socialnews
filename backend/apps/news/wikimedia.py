"""
Free, SSRF-safe Wikimedia Commons licensed news image discovery and verification.

Safety contract:
- Uses ONLY the official free Wikimedia Commons MediaWiki API (no paid APIs).
- Verifies EVERY candidate individually against file-level extmetadata:
  * Supported licenses ONLY: CC0, Public Domain, and CC BY (rejects NC, ND, SA, fair use, non-free).
  * Rejects BBC, Reuters, AP, AFP, Getty, Shutterstock, Alamy, Google Images, and other agency/publisher photos.
  * Rejects logos, maps, flags, diagrams, paintings, illustrations, screenshots, and restricted/trademarked media.
  * Rejects historical/outdated archive photos when covering a current event.
  * Requires verified photographer attribution and valid HTTPS license URL for CC BY.
- Never auto-approves unless the workspace explicitly opted in via
  `workspace.auto_approve_verified_cc_images = True`.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone as dt_timezone
from typing import Any
from urllib.parse import urlparse

from django.utils import timezone

WIKIMEDIA_API_URL = "https://commons.wikimedia.org/w/api.php"
WIKIMEDIA_SOURCE_NAME = "wikimedia_commons"
WIKIMEDIA_USER_AGENT = "NewsPilotAI-LicensedMediaDiscovery/1.0 (+https://newspilot.ai; editorial-rights-check)"

AUTO_APPROVABLE_LICENSE_TYPES = frozenset({"cc0", "public_domain", "cc_by"})

_ALLOWED_MIME_TYPES = frozenset({"image/jpeg", "image/jpg", "image/png", "image/webp"})
_BLOCKED_EXTENSIONS = (".svg", ".pdf", ".tif", ".tiff", ".gif", ".djvu", ".webm", ".ogg", ".ogv", ".mp4", ".mp3", ".wav")

_MIN_WIDTH = 640
_MIN_HEIGHT = 360
_MAX_ASPECT_RATIO = 3.0

_BLOCKED_PUBLISHERS_RE = re.compile(
    r"\b("
    r"bbc|reuters|associated\s+press|ap\s+photo|ap\s+images|afp|agence\s+france|"
    r"getty\s*images?|getty|shutterstock|alamy|istock(?:photo)?|depositphotos|"
    r"dreamstime|123rf|corbis|google\s+images?|pti|press\s+trust\s+of\s+india|"
    r"ani\s+photo|asian\s+news\s+international|epa\s+photo|upi\s+photo|"
    r"bloomberg|nytimes|new\s+york\s+times|washington\s+post|guardian\s+news"
    r")\b",
    re.IGNORECASE,
)

_BLOCKED_RESTRICTION_TOKENS = (
    "trademark",
    "personality",
    "insignia",
    "coat of arms",
    "currency",
    "logo",
    "watermark",
    "copyrighted character",
    "freedom of panorama",
    "restricted",
    "non-free",
)

_NON_PHOTO_TERMS_RE = re.compile(
    r"\b("
    r"logo|wordmark|emblem|coat\s+of\s+arms|flag\s+of|map\s+of|diagram|chart|graph|"
    r"infographic|screenshot|screencap|illustration|engraving|etching|painting|"
    r"drawing|sketch|caricature|cartoon|comic|poster|flyer|book\s+cover|"
    r"album\s+cover|magazine\s+cover|stamp|postage\s+stamp|coin|banknote|"
    r"icon|badge|seal\s+of|plaque|locator\s+map|vector|svg"
    r")\b",
    re.IGNORECASE,
)

_HISTORICAL_TERMS_RE = re.compile(
    r"\b("
    r"historical|historic\s+photo|archive\s+photo|archival|vintage|retro|"
    r"black\s+and\s+white|b&w|monochrome|sepia|circa|c\.\s*\d{4}|"
    r"19\d{2}s?|18\d{2}s?|old\s+photograph|former\s+building|demolished"
    r")\b",
    re.IGNORECASE,
)

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "into", "over", "after",
        "before", "about", "against", "between", "under", "during", "without", "within",
        "near", "amid", "says", "said", "say", "new", "news", "latest", "breaking",
        "live", "watch", "video", "photo", "photos", "image", "report", "reports",
        "reported", "update", "updates", "today", "yesterday", "tomorrow", "week",
        "month", "year", "years", "will", "would", "could", "should", "may", "might",
        "have", "has", "had", "been", "being", "are", "was", "were", "not", "but",
        "its", "his", "her", "their", "our", "your", "who", "what", "when", "where",
        "why", "how", "more", "most", "less", "just", "only", "also", "than", "then",
        "now", "out", "off", "all", "any", "one", "two", "three", "first", "second",
        "third", "explained", "here", "know", "need", "gets", "get", "got", "makes",
        "make", "made", "takes", "take", "took", "india", "world", "state", "city",
    }
)

_YEAR_RE = re.compile(r"\b(18\d{2}|19\d{2}|20[0-3]\d)\b")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: object) -> str:
    text = str(raw or "")
    if not text:
        return ""
    cleaned = _HTML_TAG_RE.sub(" ", html.unescape(text))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _ext_value(extmetadata: dict[str, Any], key: str) -> str:
    node = extmetadata.get(key)
    if isinstance(node, dict):
        return _strip_html(node.get("value", ""))
    return _strip_html(node)


def _extract_year(raw: str) -> int | None:
    if not raw:
        return None
    matches = [int(y) for y in _YEAR_RE.findall(raw)]
    if not matches:
        return None
    current_max = timezone.now().year + 1
    plausible = [y for y in matches if 1850 <= y <= current_max]
    return min(plausible) if plausible else None


def _tokenize(text: str) -> list[str]:
    raw_tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]{1,}", (text or ""))
    out: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        low = tok.lower().strip("'-")
        if len(low) < 3 or low in _STOPWORDS or low.isdigit():
            continue
        if low not in seen:
            seen.add(low)
            out.append(low)
    return out


def _extract_proper_noun_phrases(text: str) -> list[str]:
    """Extract capitalized multi-word entity phrases (people, places, organizations, events)."""
    if not text:
        return []
    cleaned = re.sub(r"\s+", " ", text).strip()
    pattern = re.compile(r"\b([A-Z][A-Za-z0-9]+(?:\s+(?:of|the|for|and)?\s*[A-Z][A-Za-z0-9]+){1,3})\b")
    phrases: list[str] = []
    seen: set[str] = set()
    for match in pattern.finditer(cleaned):
        phrase = match.group(1).strip()
        key = phrase.lower()
        if len(phrase) < 5 or key in seen:
            continue
        if key in {"breaking news", "live updates", "top stories", "read more"}:
            continue
        seen.add(key)
        phrases.append(phrase)
    return phrases[:6]


def build_wikimedia_search_queries(
    *,
    title: str,
    excerpt: str = "",
    category: str = "",
    region: str = "",
    explicit_query: str = "",
) -> list[str]:
    """
    Build up to 4 prioritized Wikimedia Commons search queries using article title,
    named people/places/events, and optional explicit editor query.
    """
    queries: list[str] = []
    seen: set[str] = set()

    def _add(q: str) -> None:
        cleaned = re.sub(r"\s+", " ", (q or "")).strip()[:120]
        if len(cleaned) < 4:
            return
        low = cleaned.lower()
        if low not in seen:
            seen.add(low)
            queries.append(cleaned)

    if explicit_query.strip():
        _add(explicit_query.strip())
        return queries

    title_clean = re.sub(r"['\"“”‘’|–—:;,!?()\[\]{}]", " ", title or "")
    combined = f"{title_clean} {re.sub(r'<[^>]+>', ' ', excerpt or '')[:240]}"

    # 1. Exact named-entity phrases from title (best signal for people/places/events)
    title_phrases = _extract_proper_noun_phrases(title_clean)
    for phrase in title_phrases[:2]:
        _add(phrase)

    # 2. High-signal content tokens from title (+ region if not already present)
    title_tokens = _tokenize(title_clean)
    if len(title_tokens) >= 2:
        _add(" ".join(title_tokens[:5]))
    if len(title_tokens) >= 3 and region:
        region_clean = re.split(r"[/,|]", region)[0].strip()
        if region_clean and region_clean.lower() not in {"global", "world", "international", "general"}:
            if region_clean.lower() not in {t.lower() for t in title_tokens}:
                _add(f"{' '.join(title_tokens[:3])} {region_clean}")

    # 3. Named entities from excerpt fallback (helpful when title is non-Latin with Latin entities in excerpt)
    for phrase in _extract_proper_noun_phrases(combined):
        if len(queries) >= 4:
            break
        _add(phrase)

    # 4. If still empty (e.g. purely Tamil/Hindi title with no Latin tokens), try raw title snippet
    if not queries and title_clean.strip():
        words = [w for w in title_clean.split() if len(w) >= 2][:6]
        if words:
            _add(" ".join(words))

    return queries[:4]


def _is_valid_commons_page_url(url: str) -> bool:
    try:
        parsed = urlparse((url or "").strip())
    except Exception:
        return False
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() == "commons.wikimedia.org"
        and "/wiki/" in parsed.path
    )


def _is_valid_cc_by_license_url(url: str) -> bool:
    try:
        parsed = urlparse((url or "").strip())
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if host != "creativecommons.org":
        return False
    if not path.startswith("/licenses/by/"):
        return False
    # Explicitly ensure no NC, ND, or SA segments
    if any(seg in path for seg in ("-nc", "-nd", "-sa")):
        return False
    return True


def _is_valid_cc0_license_url(url: str) -> bool:
    try:
        parsed = urlparse((url or "").strip())
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    return host == "creativecommons.org" and path.startswith("/publicdomain/zero/")


def verify_wikimedia_license(file_page: dict[str, Any]) -> dict[str, Any]:
    """
    Strictly verify an individual Wikimedia Commons file's license metadata.

    Returns dict with:
      - ok (bool)
      - license_type ('cc0' | 'public_domain' | 'cc_by' | '')
      - license_short_name (str)
      - license_url (str)
      - artist (str)
      - credit_raw (str)
      - attribution (str)
      - source_page_url (str)
      - image_url (str)
      - mime (str)
      - width (int), height (int)
      - upload_date (str)
      - restrictions (str)
      - reject_reason (str)
    """
    title = str(file_page.get("title") or "").strip()
    page_id = file_page.get("pageid")
    info_list = file_page.get("imageinfo") or []
    info = info_list[0] if (isinstance(info_list, list) and info_list and isinstance(info_list[0], dict)) else {}
    ext = info.get("extmetadata") if isinstance(info.get("extmetadata"), dict) else {}

    image_url = str(info.get("url") or "").strip()
    source_page_url = str(info.get("descriptionurl") or "").strip()
    mime = str(info.get("mime") or "").split(";")[0].strip().lower()
    try:
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
    except (TypeError, ValueError):
        width, height = 0, 0

    license_short = _ext_value(ext, "LicenseShortName")
    license_code = _ext_value(ext, "License").lower()
    usage_terms = _ext_value(ext, "UsageTerms")
    license_url = _ext_value(ext, "LicenseUrl")
    copyrighted = _ext_value(ext, "Copyrighted").lower()
    restrictions = _ext_value(ext, "Restrictions")
    artist = _ext_value(ext, "Artist")
    credit_raw = _ext_value(ext, "Credit")
    description = _ext_value(ext, "ImageDescription")
    object_name = _ext_value(ext, "ObjectName")
    categories_raw = _ext_value(ext, "Categories")
    date_original = _ext_value(ext, "DateTimeOriginal")
    date_uploaded = str(info.get("timestamp") or _ext_value(ext, "DateTime") or "").strip()

    base = {
        "ok": False,
        "page_id": page_id,
        "file_title": title,
        "license_type": "",
        "license_code": license_code,
        "license_short_name": license_short,
        "usage_terms": usage_terms,
        "license_url": license_url,
        "artist": artist[:140],
        "credit_raw": credit_raw[:240],
        "attribution": "",
        "source_page_url": source_page_url,
        "image_url": image_url,
        "mime": mime,
        "width": width,
        "height": height,
        "description": description[:400],
        "object_name": object_name[:200],
        "categories": categories_raw[:400],
        "date_original": date_original[:80],
        "upload_date": date_uploaded[:40],
        "restrictions": restrictions[:200],
        "reject_reason": "",
    }

    if not image_url.startswith("https://") or not urlparse(image_url).hostname:
        base["reject_reason"] = "Missing valid HTTPS Wikimedia file URL."
        return base
    img_host = (urlparse(image_url).hostname or "").lower()
    if img_host != "upload.wikimedia.org":
        base["reject_reason"] = f"Unexpected image host '{img_host}' (expected upload.wikimedia.org)."
        return base
    if not _is_valid_commons_page_url(source_page_url):
        base["reject_reason"] = "Missing valid Wikimedia Commons File description URL."
        return base

    low_title = title.lower()
    if low_title.endswith(_BLOCKED_EXTENSIONS):
        base["reject_reason"] = f"Unsupported non-photographic file extension: {title[:60]}."
        return base
    if mime not in _ALLOWED_MIME_TYPES:
        base["reject_reason"] = f"Unsupported MIME type '{mime}'."
        return base
    if width < _MIN_WIDTH or height < _MIN_HEIGHT:
        base["reject_reason"] = f"Image resolution too low ({width}x{height}; min {_MIN_WIDTH}x{_MIN_HEIGHT})."
        return base
    ratio = max(width / max(1, height), height / max(1, width))
    if ratio > _MAX_ASPECT_RATIO:
        base["reject_reason"] = f"Image aspect ratio too extreme ({width}x{height})."
        return base

    # Reject any non-free/third-party news agency or stock photo mentions
    rights_blob = " ".join([artist, credit_raw, license_short, usage_terms, description, title])
    pub_match = _BLOCKED_PUBLISHERS_RE.search(rights_blob)
    if pub_match:
        base["reject_reason"] = f"Blocked third-party publisher/agency reference: '{pub_match.group(0)}'."
        return base

    # Reject files flagged with trademark, personality, insignia, watermark, or other restrictions
    restr_low = restrictions.lower()
    if restr_low:
        for tok in _BLOCKED_RESTRICTION_TOKENS:
            if tok in restr_low:
                base["reject_reason"] = f"Wikimedia file carries restriction '{tok}'."
                return base

    # Check license strictly (ONLY CC0, Public Domain, and CC BY — never NC, ND, SA, fair use)
    lic_text = f"{license_short} {license_code} {usage_terms}".lower()
    if any(bad in lic_text for bad in ("fair use", "non-free", "all rights reserved", "copyrighted free use", "gfdl")):
        base["reject_reason"] = f"Disallowed license terms: '{license_short or license_code}'."
        return base
    if re.search(r"\b(nc|nd|by-nc|by-nd|noncommercial|noderivs|no\s*derivatives|non-commercial)\b", lic_text):
        base["reject_reason"] = f"Restricted Creative Commons license (NC/ND): '{license_short or license_code}'."
        return base
    if re.search(r"\b(by-sa|cc-by-sa|sharealike|share-alike)\b", lic_text) or "-sa" in license_url.lower():
        base["reject_reason"] = f"ShareAlike license requires manual review (not auto-approved): '{license_short or license_code}'."
        return base

    detected_type = ""
    if (
        re.search(r"\bcc0\b|\bcc-0\b|creative\s+commons\s+zero|public\s+domain\s+dedication", lic_text)
        or _is_valid_cc0_license_url(license_url)
    ):
        detected_type = "cc0"
        if not license_url:
            license_url = "https://creativecommons.org/publicdomain/zero/1.0/"
            base["license_url"] = license_url
        if not _is_valid_cc0_license_url(license_url):
            base["reject_reason"] = f"CC0 license URL could not be verified: '{license_url}'."
            return base
    elif (
        re.search(r"\bpublic\s+domain\b|\bpd\b|\bpd-[a-z0-9-]+", lic_text)
        or "creativecommons.org/publicdomain/mark/" in license_url.lower()
    ):
        # Ensure it's not contradicted by copyrighted=true without a PD dedication/mark
        if copyrighted == "true" and "public domain" not in lic_text and "publicdomain/" not in license_url.lower():
            base["reject_reason"] = "Conflicting Copyrighted=true flag on public domain candidate."
            return base
        detected_type = "public_domain"
        if not license_url:
            license_url = "https://creativecommons.org/publicdomain/mark/1.0/"
            base["license_url"] = license_url
        elif not license_url.startswith("https://"):
            base["reject_reason"] = f"Invalid non-HTTPS license URL for public domain file: '{license_url}'."
            return base
    elif re.search(r"\bcc[\s_-]?by[\s_-]?[1-4](?:\.[05])?\b|\bcc-by\b", lic_text):
        if not _is_valid_cc_by_license_url(license_url):
            base["reject_reason"] = f"CC BY requires a verified HTTPS creativecommons.org/licenses/by/ URL (got '{license_url}')."
            return base
        detected_type = "cc_by"
    else:
        base["reject_reason"] = f"Unsupported or unverified license: '{license_short or license_code or 'missing'}'."
        return base

    # Attribution check: mandatory non-anonymous photographer for CC BY
    cleaned_artist = re.sub(r"\s+", " ", artist).strip()
    is_anonymous = not cleaned_artist or cleaned_artist.lower() in {
        "unknown", "unknown author", "anonymous", "n/a", "none", "wikimedia commons",
    }
    if detected_type == "cc_by" and is_anonymous:
        base["reject_reason"] = "CC BY photo is missing identifiable photographer/author attribution."
        return base

    author_display = cleaned_artist[:85] if not is_anonymous else "Public Domain / Wikimedia Commons"
    lic_display = (license_short or detected_type.upper().replace("_", " "))[:48]
    if is_anonymous and detected_type in {"cc0", "public_domain"}:
        attribution = f"Photo: Wikimedia Commons ({lic_display})"
    else:
        attribution = f"Photo: {author_display} / Wikimedia Commons ({lic_display})"

    base["ok"] = True
    base["license_type"] = detected_type
    base["attribution"] = attribution[:180]
    return base


def evaluate_wikimedia_candidate_relevance(
    verified: dict[str, Any],
    *,
    article_title: str,
    article_excerpt: str = "",
    article_published_at: datetime | None = None,
    query_used: str = "",
) -> dict[str, Any]:
    """
    Evaluate whether a license-verified Wikimedia Commons photo is genuinely relevant
    to the article and safe against presenting historical/non-photo graphics as current news.
    """
    file_title = str(verified.get("file_title") or "").replace("File:", "").replace("_", " ")
    desc = str(verified.get("description") or "")
    obj_name = str(verified.get("object_name") or "")
    categories = str(verified.get("categories") or "")
    date_original = str(verified.get("date_original") or "")

    meta_blob = f"{file_title} {obj_name} {desc} {categories}"
    meta_low = meta_blob.lower()

    # 1. Reject non-photographic media (logos, flags, maps, diagrams, paintings, cartoons, screenshots)
    non_photo_match = _NON_PHOTO_TERMS_RE.search(f"{file_title} {obj_name} {categories}")
    if non_photo_match:
        return {
            "relevant": False,
            "current_event_safe": False,
            "score": 0.0,
            "matched_terms": [],
            "reject_reason": f"Non-photographic or graphic media rejected ('{non_photo_match.group(0)}').",
        }

    # 2. Historical / archive photo guard for current events
    ref_dt = article_published_at or timezone.now()
    if not timezone.is_aware(ref_dt):
        ref_dt = timezone.make_aware(ref_dt, dt_timezone.utc)
    is_recent_article = ref_dt >= (timezone.now() - timezone.timedelta(days=45))
    article_year = ref_dt.year

    hist_match = _HISTORICAL_TERMS_RE.search(f"{file_title} {desc} {categories}")
    capture_year = _extract_year(date_original) or _extract_year(file_title)
    if is_recent_article:
        if hist_match:
            return {
                "relevant": False,
                "current_event_safe": False,
                "score": 0.0,
                "matched_terms": [],
                "reject_reason": f"Historical/archival image rejected for current news ('{hist_match.group(0)}').",
            }
        if capture_year is not None and capture_year < (article_year - 3):
            return {
                "relevant": False,
                "current_event_safe": False,
                "score": 0.0,
                "matched_terms": [],
                "reject_reason": f"Outdated photograph from {capture_year} rejected for {article_year} news event.",
            }

    # 3. Token & named-entity phrase relevance scoring
    article_tokens = _tokenize(f"{article_title} {query_used}")
    if not article_tokens:
        article_tokens = _tokenize(article_excerpt[:240])
    if not article_tokens:
        return {
            "relevant": False,
            "current_event_safe": False,
            "score": 0.0,
            "matched_terms": [],
            "reject_reason": "No verifiable search keywords extracted from article.",
        }

    meta_tokens = set(_tokenize(meta_blob))
    matched_terms = [tok for tok in article_tokens if tok in meta_tokens]
    phrases = _extract_proper_noun_phrases(f"{article_title} {query_used}")
    matched_phrases = [p for p in phrases if p.lower() in meta_low]

    coverage = len(matched_terms) / max(1, min(len(article_tokens), 5))
    phrase_bonus = 0.25 if matched_phrases else 0.0
    title_tok_bonus = 0.1 if any(t in _tokenize(file_title) for t in matched_terms) else 0.0
    score = round(min(1.0, coverage + phrase_bonus + title_tok_bonus), 3)

    if matched_phrases and len(matched_terms) >= 2 and score >= 0.45:
        return {
            "relevant": True,
            "current_event_safe": True,
            "score": score,
            "matched_terms": matched_terms[:8],
            "matched_phrases": matched_phrases[:4],
            "capture_year": capture_year,
            "reject_reason": "",
        }
    if len(matched_terms) >= 2 and score >= 0.45:
        return {
            "relevant": True,
            "current_event_safe": True,
            "score": score,
            "matched_terms": matched_terms[:8],
            "matched_phrases": [],
            "capture_year": capture_year,
            "reject_reason": "",
        }

    return {
        "relevant": False,
        "current_event_safe": True,
        "score": score,
        "matched_terms": matched_terms[:8],
        "matched_phrases": matched_phrases[:4],
        "capture_year": capture_year,
        "reject_reason": f"Insufficient relevance to article (matched={len(matched_terms)}, score={score}).",
    }


def search_wikimedia_commons(
    query: str,
    *,
    limit: int = 8,
    timeout: int = 10,
) -> tuple[list[dict[str, Any]], str]:
    """
    Search Wikimedia Commons files via the free MediaWiki API using SSRF-safe HTTP GET.
    Returns (file_pages_list, error_message).
    """
    from urllib.parse import urlencode
    from apps.core.security import safe_http_get

    cleaned = (query or "").strip()
    if not cleaned:
        return [], "Empty search query."

    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "generator": "search",
        "gsrnamespace": "6",  # File: namespace only
        "gsrsearch": f"{cleaned} filetype:bitmap",
        "gsrlimit": str(max(1, min(15, limit))),
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata|timestamp",
        "iiextmetadatafilter": (
            "LicenseShortName|License|LicenseUrl|UsageTerms|Copyrighted|"
            "Restrictions|AttributionRequired|Artist|Credit|ImageDescription|"
            "ObjectName|Categories|DateTimeOriginal|DateTime"
        ),
    }
    url = f"{WIKIMEDIA_API_URL}?{urlencode(params)}"
    try:
        resp = safe_http_get(
            url,
            timeout=timeout,
            headers={
                "User-Agent": WIKIMEDIA_USER_AGENT,
                "Accept": "application/json",
            },
            max_bytes=1 * 1024 * 1024,
        )
    except Exception as exc:
        return [], f"Wikimedia Commons API request failed: {str(exc)[:160]}"

    try:
        if resp.status_code != 200:
            return [], f"Wikimedia Commons API returned HTTP {resp.status_code}."
        data = resp.json()
        pages = ((data.get("query") or {}).get("pages")) or []
        if not isinstance(pages, list):
            return [], ""
        return [p for p in pages if isinstance(p, dict)], ""
    except Exception as exc:
        return [], f"Invalid Wikimedia Commons API response: {str(exc)[:140]}"
    finally:
        resp.close()


def discover_licensed_wikimedia_image(
    *,
    title: str,
    excerpt: str = "",
    category: str = "",
    region: str = "",
    published_at: datetime | None = None,
    explicit_query: str = "",
    timeout: int = 10,
    validate_remote_bytes: bool = True,
) -> dict[str, Any]:
    """
    Search Wikimedia Commons for a relevant, current-event-safe photograph with a
    verified CC0, public domain, or CC BY license.

    Returns a structured diagnostic result dict (never mutates DB).
    """
    from apps.ai_agents.services import validate_and_inspect_remote_image

    queries = build_wikimedia_search_queries(
        title=title,
        excerpt=excerpt,
        category=category,
        region=region,
        explicit_query=explicit_query,
    )
    if not queries:
        return {
            "status": "not_found",
            "candidate": None,
            "evidence": {
                "provider": WIKIMEDIA_SOURCE_NAME,
                "queries_tried": [],
                "checked_count": 0,
                "rejected_reasons": [],
                "reason": "Unable to build meaningful Wikimedia Commons search queries from article.",
            },
            "reason": "Unable to build meaningful Wikimedia Commons search queries from article.",
        }

    checked_titles: set[str] = set()
    rejected_reasons: list[str] = []
    valid_candidates: list[tuple[tuple[float, int, int], dict[str, Any], dict[str, Any]]] = []
    api_errors: list[str] = []

    for q in queries:
        pages, err = search_wikimedia_commons(q, limit=8, timeout=timeout)
        if err:
            api_errors.append(err)
            continue
        for page in pages:
            page_title = str(page.get("title") or "").strip()
            if not page_title or page_title in checked_titles:
                continue
            checked_titles.add(page_title)

            lic = verify_wikimedia_license(page)
            if not lic["ok"]:
                if len(rejected_reasons) < 12:
                    rejected_reasons.append(f"{page_title[:50]}: {lic['reject_reason']}")
                continue

            rel = evaluate_wikimedia_candidate_relevance(
                lic,
                article_title=title,
                article_excerpt=excerpt,
                article_published_at=published_at,
                query_used=q,
            )
            if not rel["relevant"] or not rel["current_event_safe"]:
                if len(rejected_reasons) < 12:
                    rejected_reasons.append(f"{page_title[:50]}: {rel['reject_reason']}")
                continue

            # Prefer higher relevance score, CC0/PD/CC BY with strong resolution
            lic_pref = 2 if lic["license_type"] in {"cc0", "public_domain"} else 1
            area = int(lic["width"] or 0) * int(lic["height"] or 0)
            valid_candidates.append(((float(rel["score"]), lic_pref, area), lic, rel | {"query_used": q}))

        # Stop searching once we have a strong verified match
        if any(item[0][0] >= 0.75 for item in valid_candidates):
            break

    if not valid_candidates:
        reason = (
            api_errors[0]
            if (api_errors and not checked_titles)
            else "No relevant Wikimedia Commons photograph with verified CC0, public domain, or CC BY license found."
        )
        return {
            "status": "error" if (api_errors and not checked_titles) else "not_found",
            "candidate": None,
            "evidence": {
                "provider": WIKIMEDIA_SOURCE_NAME,
                "queries_tried": queries,
                "checked_count": len(checked_titles),
                "rejected_reasons": rejected_reasons[:10],
                "api_errors": api_errors[:3],
                "verified_at": timezone.now().isoformat(),
                "reason": reason,
            },
            "reason": reason,
        }

    valid_candidates.sort(key=lambda item: item[0], reverse=True)
    for _rank, lic, rel in valid_candidates[:4]:
        final_url = lic["image_url"]
        dims = f"{lic['width']}x{lic['height']}"
        content_type = lic["mime"]
        file_bytes = 0
        if validate_remote_bytes:
            ok, meta, _raw_bytes, val_err = validate_and_inspect_remote_image(final_url, timeout=timeout)
            if not ok:
                rejected_reasons.append(f"{lic['file_title'][:50]}: Remote validation failed ({val_err})")
                continue
            final_url = str(meta.get("final_url") or final_url)
            if meta.get("width") and meta.get("height"):
                dims = f"{meta['width']}x{meta['height']}"
            content_type = str(meta.get("content_type") or content_type)
            file_bytes = int(meta.get("size_bytes") or 0)

        now_iso = timezone.now().isoformat()
        evidence = {
            "provider": WIKIMEDIA_SOURCE_NAME,
            "page_id": lic.get("page_id"),
            "file_title": lic["file_title"],
            "source_page_url": lic["source_page_url"],
            "image_url": final_url,
            "license_type": lic["license_type"],
            "license_code": lic["license_code"],
            "license_short_name": lic["license_short_name"],
            "license_url": lic["license_url"],
            "usage_terms": lic["usage_terms"],
            "artist": lic["artist"],
            "credit_raw": lic["credit_raw"],
            "attribution": lic["attribution"],
            "date_original": lic["date_original"],
            "upload_date": lic["upload_date"],
            "restrictions": lic["restrictions"],
            "capture_year": rel.get("capture_year"),
            "relevance_score": rel["score"],
            "relevance_matched_terms": rel["matched_terms"],
            "relevance_matched_phrases": rel.get("matched_phrases", []),
            "query_used": rel["query_used"],
            "queries_tried": queries,
            "checked_count": len(checked_titles),
            "dimensions": dims,
            "content_type": content_type,
            "file_bytes": file_bytes,
            "license_verified": True,
            "relevance_verified": True,
            "current_event_safe": True,
            "attribution_verified": True,
            "verified_at": now_iso,
        }
        return {
            "status": "found",
            "candidate": {
                "image_url": final_url[:600],
                "image_source": WIKIMEDIA_SOURCE_NAME,
                "image_source_page_url": lic["source_page_url"][:700],
                "image_credit": lic["attribution"][:180],
                "image_license_type": lic["license_type"],
                "image_license_url": lic["license_url"][:500],
                "image_license": f"Verified {lic['license_short_name'] or lic['license_type'].upper()} — {lic['attribution']}"[:160],
                "image_permission_evidence": lic["source_page_url"][:1000],
                "evidence": evidence,
            },
            "evidence": evidence,
            "reason": "",
        }

    reason = "Matching Wikimedia Commons candidates failed remote image validation."
    return {
        "status": "not_found",
        "candidate": None,
        "evidence": {
            "provider": WIKIMEDIA_SOURCE_NAME,
            "queries_tried": queries,
            "checked_count": len(checked_titles),
            "rejected_reasons": rejected_reasons[:10],
            "verified_at": timezone.now().isoformat(),
            "reason": reason,
        },
        "reason": reason,
    }


def discover_and_apply_licensed_image(
    article: Any,
    *,
    actor: Any = None,
    explicit_query: str = "",
    force_replace: bool = False,
    timeout: int = 10,
    validate_remote_bytes: bool = True,
    request: Any = None,
) -> dict[str, Any]:
    """
    Discover a verified Wikimedia Commons licensed photograph for a NewsArticle,
    persist full attribution & verification evidence, sync VideoProjects, and
    auto-approve ONLY if the workspace explicitly opted in via
    `auto_approve_verified_cc_images = True`.

    Never overwrites:
    - Articles explicitly approved for text-only coverage.
    - Articles with human-approved image rights (unless `force_replace=True`).
    """
    from apps.news.rights import (
        IMAGE_LICENSE_TYPES,
        get_article_effective_rights_status,
        record_image_audit,
        sync_article_to_video_projects,
    )

    if bool(getattr(article, "text_only_approved", False)):
        return {
            "status": "skipped_text_only",
            "auto_approved": False,
            "rights_status": get_article_effective_rights_status(article),
            "reason": "Article is explicitly approved for text-only coverage.",
        }

    current_rights = get_article_effective_rights_status(article)
    is_human_approved = (
        current_rights == "authorized"
        and getattr(article, "image_rights_approved_by_id", None) is not None
        and not bool(getattr(article, "image_auto_approved", False))
    )
    if is_human_approved and not force_replace:
        return {
            "status": "skipped_already_approved",
            "auto_approved": False,
            "rights_status": current_rights,
            "reason": "Article already has a human-approved photograph.",
        }

    disc = discover_licensed_wikimedia_image(
        title=str(getattr(article, "title", "") or ""),
        excerpt=str(getattr(article, "excerpt", "") or ""),
        category=str(getattr(article, "category", "") or ""),
        region=str(getattr(article, "region", "") or ""),
        published_at=getattr(article, "published_at", None),
        explicit_query=explicit_query,
        timeout=timeout,
        validate_remote_bytes=validate_remote_bytes,
    )

    if disc["status"] != "found" or not disc["candidate"]:
        return {
            "status": disc["status"],
            "auto_approved": False,
            "rights_status": current_rights,
            "evidence": disc["evidence"],
            "reason": disc["reason"],
        }

    cand = disc["candidate"]
    evidence = dict(disc["evidence"])
    workspace = article.workspace
    old_url = (article.image_url or "").strip()
    image_changed = old_url != cand["image_url"]
    now = timezone.now()

    can_auto_approve = (
        bool(getattr(workspace, "auto_approve_verified_cc_images", False))
        and cand["image_source"] == WIKIMEDIA_SOURCE_NAME
        and cand["image_license_type"] in AUTO_APPROVABLE_LICENSE_TYPES
        and bool(evidence.get("license_verified"))
        and bool(evidence.get("relevance_verified"))
        and bool(evidence.get("current_event_safe"))
        and bool(evidence.get("attribution_verified"))
    )

    evidence["auto_approved"] = can_auto_approve
    evidence["workspace_opt_in"] = bool(getattr(workspace, "auto_approve_verified_cc_images", False))

    article.image_url = cand["image_url"]
    article.image_source = WIKIMEDIA_SOURCE_NAME
    article.image_source_page_url = cand["image_source_page_url"]
    article.image_credit = cand["image_credit"]
    article.image_license_type = cand["image_license_type"]
    article.image_license_url = cand["image_license_url"]
    article.image_license = cand["image_license"]
    article.image_permission_evidence = cand["image_permission_evidence"]
    article.image_verification_evidence = evidence
    article.image_updated_at = now
    article.image_error = ""

    lic_label = IMAGE_LICENSE_TYPES.get(cand["image_license_type"], cand["image_license_type"].upper())
    if can_auto_approve:
        article.image_rights_status = "approved"
        article.image_status = "available"
        article.image_auto_approved = True
        article.image_rights_approved_by = None
        article.image_rights_approved_at = now
        article.image_rights_note = (
            f"Auto-approved verified Wikimedia Commons open license ({lic_label}) "
            f"under workspace opt-in. Source: {cand['image_source_page_url']}"
        )[:500]
        audit_action = "news_image_auto_approved_licensed"
    else:
        article.image_rights_status = "rights_pending"
        article.image_status = "rights_pending"
        article.image_auto_approved = False
        article.image_rights_approved_by = None
        article.image_rights_approved_at = None
        article.image_rights_note = (
            f"Discovered on Wikimedia Commons ({lic_label}); awaiting editorial review "
            "(workspace auto-approval opt-in is off)."
        )[:500]
        audit_action = "news_image_discovered_wikimedia"

    article.save(
        update_fields=[
            "image_url",
            "image_source",
            "image_source_page_url",
            "image_credit",
            "image_license_type",
            "image_license_url",
            "image_license",
            "image_permission_evidence",
            "image_verification_evidence",
            "image_auto_approved",
            "image_rights_status",
            "image_status",
            "image_error",
            "image_rights_approved_by",
            "image_rights_approved_at",
            "image_rights_note",
            "image_updated_at",
            "updated_at",
        ]
    )

    record_image_audit(
        workspace=workspace,
        actor=actor,
        action=audit_action,
        article=article,
        details={
            "previous_image_url": old_url,
            "new_image_url": cand["image_url"],
            "image_source": WIKIMEDIA_SOURCE_NAME,
            "source_page_url": cand["image_source_page_url"],
            "license_type": cand["image_license_type"],
            "license_url": cand["image_license_url"],
            "attribution": cand["image_credit"],
            "relevance_score": evidence.get("relevance_score"),
            "matched_terms": evidence.get("relevance_matched_terms"),
            "auto_approved": can_auto_approve,
        },
        request=request,
    )
    synced_projects = sync_article_to_video_projects(
        article,
        image_changed=image_changed,
        clear_scene_overrides=False,
        reason=(
            f"Verified Wikimedia Commons photo attached to '{article.title[:70]}'."
            if can_auto_approve
            else f"Wikimedia Commons photo found for '{article.title[:70]}' (awaiting rights review)."
        ),
    )

    return {
        "status": "auto_approved" if can_auto_approve else "discovered_pending",
        "auto_approved": can_auto_approve,
        "rights_status": get_article_effective_rights_status(article),
        "synced_video_projects": synced_projects,
        "evidence": evidence,
        "reason": "",
    }
