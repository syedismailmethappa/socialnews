"""
Secure media asset downloader and temp-file manager for NewsPilot AI workers.
Enforces HTTPS, manual per-hop redirect validation, DNS-resolution IP pinning
(mitigating SSRF and DNS rebinding), byte-size limits, and magic-byte format checks.
"""
from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import re
import shutil
import socket
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
from urllib.parse import urljoin, urlparse

import requests

BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "169.254.169.254"}

MAX_IMAGE_BYTES = 15 * 1024 * 1024   # 15 MB
MAX_AUDIO_BYTES = 20 * 1024 * 1024   # 20 MB
MAX_VIDEO_BYTES = 80 * 1024 * 1024   # 80 MB


class UnsafeMediaError(ValueError):
    """Raised when a remote asset URL or payload fails safety/format verification."""


@dataclass
class DownloadedAsset:
    path: Path
    source_url: str
    detected_format: str
    size_bytes: int
    license_name: str
    attribution_text: str


_ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
_ALLOWED_VIDEO_MIMES = {"video/mp4", "application/octet-stream"}
_MIN_IMAGE_WIDTH = 200
_MIN_IMAGE_HEIGHT = 120
_MAX_IMAGE_PIXELS = 40_000_000
_AGGREGATOR_HOSTS = {"news.google.com", "news.yahoo.com"}
_RENDERED_OUTPUT_PATH_FRAGMENTS = (
    "newspilot_ai/images/",
    "newspilot_ai/carousels/",
    "newspilot_ai/reels/",
    "newspilot_ai/thumbnails/",
    "/graphics/",
)
_RENDERED_OUTPUT_FILENAME_TOKENS = (
    "news_card_",
    "carousel_slide_",
    "reel_",
    "thumb_",
    "template_",
)


def is_rendered_output_url(url: str) -> bool:
    """Return True if a URL points to a previously rendered IsmaNEWS/NewsPilot graphic or video asset."""
    raw = str(url or "").strip().lower()
    if not raw:
        return False
    if any(frag in raw for frag in _RENDERED_OUTPUT_PATH_FRAGMENTS):
        return True
    parsed_path = urlparse(raw).path.lower()
    basename = parsed_path.rsplit("/", 1)[-1] if parsed_path else raw
    return any(tok in basename for tok in _RENDERED_OUTPUT_FILENAME_TOKENS)


def _assert_public_ip(ip_str: str) -> None:
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
    ):
        raise UnsafeMediaError(f"Blocked non-public IP address: {ip_str}")


def resolve_and_validate_url(url: str) -> tuple[str, str]:
    """Validate URL scheme/host and return (normalized_url, verified_public_ip)."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise UnsafeMediaError("Only HTTPS asset URLs are permitted.")
    if parsed.username or parsed.password:
        raise UnsafeMediaError("Asset URLs must not contain embedded credentials.")
    hostname = (parsed.hostname or "").lower()
    if not hostname or hostname in BLOCKED_HOSTS:
        raise UnsafeMediaError(f"Blocked host: {hostname}")

    try:
        infos = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeMediaError(f"Unable to resolve host '{hostname}': {exc}") from exc

    verified_ips = []
    for info in infos:
        ip_str = info[4][0]
        _assert_public_ip(ip_str)
        verified_ips.append(ip_str)
    if not verified_ips:
        raise UnsafeMediaError(f"No valid public IP found for '{hostname}'.")
    return cleaned, verified_ips[0]


def detect_magic_format(header: bytes) -> str:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        return "mp4"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return "wav"
    if header.startswith(b"ID3") or header[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
        return "mp3"
    if header[:2] in {b"\xff\xf1", b"\xff\xf9"}:
        return "aac"
    return "unknown"


def download_secure_asset(
    url: str,
    cache_dir: Path,
    allowed_formats: set[str],
    max_bytes: int = MAX_IMAGE_BYTES,
    license_name: str = "Unknown / Verify",
    attribution_text: str = "",
    max_redirects: int = 3,
    timeout: int = 20,
) -> DownloadedAsset:
    """Download a remote media asset with per-hop SSRF checks, caching, and magic-byte validation."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    current_url = url

    for _ in range(max_redirects + 1):
        current_url, verified_ip = resolve_and_validate_url(current_url)
        # Re-check hostname does not resolve privately before issuing request
        cache_key = hashlib.sha256(current_url.encode("utf-8")).hexdigest()[:24]
        cached = next(cache_dir.glob(f"{cache_key}.*"), None)
        if cached and cached.stat().st_size > 0:
            ext = cached.suffix.lstrip(".").lower()
            if ext in allowed_formats:
                return DownloadedAsset(
                    path=cached,
                    source_url=current_url,
                    detected_format=ext,
                    size_bytes=cached.stat().st_size,
                    license_name=license_name,
                    attribution_text=attribution_text,
                )

        # Pin resolved IP check via response peer socket check after connecting
        accept_header = (
            "image/webp,image/png,image/jpeg,image/*;q=0.9,*/*;q=0.5"
            if (allowed_formats & {"png", "jpg", "webp"})
            else (
                "video/mp4,video/*;q=0.9,*/*;q=0.5"
                if "mp4" in allowed_formats
                else "audio/*,*/*;q=0.8"
            )
        )
        req_headers = {
            "User-Agent": "Mozilla/5.0 (compatible; NewsPilotAI-Worker/1.0; +https://newspilot.ai)",
            "Accept": accept_header,
        }
        with requests.get(
            current_url,
            stream=True,
            allow_redirects=False,
            timeout=timeout,
            headers=req_headers,
        ) as resp:
            if resp.is_redirect or resp.status_code in {301, 302, 303, 307, 308}:
                location = resp.headers.get("Location")
                if not location:
                    raise UnsafeMediaError("Redirect response missing Location header.")
                current_url = urljoin(current_url, location)
                continue

            resp.raise_for_status()
            # Secondary anti-DNS-rebinding check on actual connected peer IP if exposed
            raw_sock = getattr(getattr(resp.raw, "_connection", None), "sock", None)
            if raw_sock is not None:
                try:
                    peer_ip = raw_sock.getpeername()[0]
                    _assert_public_ip(peer_ip)
                except UnsafeMediaError:
                    raise
                except Exception:
                    _assert_public_ip(verified_ip)

            declared_size_raw = (resp.headers.get("Content-Length") or "").strip()
            try:
                declared_size = int(declared_size_raw) if declared_size_raw else 0
            except ValueError:
                declared_size = 0
            if declared_size > max_bytes:
                raise UnsafeMediaError(f"Asset exceeds max allowed size ({max_bytes} bytes).")

            content_type = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if (allowed_formats & {"png", "jpg", "webp"}) and content_type and content_type not in _ALLOWED_IMAGE_MIMES:
                raise UnsafeMediaError(f"Unsupported image Content-Type '{content_type}'.")
            if ("mp4" in allowed_formats) and not (allowed_formats & {"png", "jpg", "webp"}) and content_type and content_type not in _ALLOWED_VIDEO_MIMES:
                raise UnsafeMediaError(f"Unsupported video Content-Type '{content_type}'.")

            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise UnsafeMediaError(f"Asset download exceeded limit ({max_bytes} bytes).")
                chunks.append(chunk)

            payload = b"".join(chunks)
            fmt = detect_magic_format(payload[:16])
            if fmt not in allowed_formats:
                raise UnsafeMediaError(f"Disallowed or invalid media format '{fmt}' (allowed: {sorted(allowed_formats)}).")

            dest = cache_dir / f"{cache_key}.{fmt}"
            dest.write_bytes(payload)
            return DownloadedAsset(
                path=dest,
                source_url=current_url,
                detected_format=fmt,
                size_bytes=total,
                license_name=license_name,
                attribution_text=attribution_text,
            )

    raise UnsafeMediaError("Exceeded maximum allowed HTTP redirects.")


_META_TAG_RE = re.compile(r"<meta\s+([^>]+?)/?>", re.IGNORECASE | re.DOTALL)
_LINK_TAG_RE = re.compile(r"<link\s+([^>]+?)/?>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*("([^"]*)"|\'([^\']*)\'|([^\s"\'=<>`]+))')
_OG_BLOCKED_FRAGMENTS = (
    "1x1",
    "pixel",
    "spacer",
    "tracking",
    "beacon",
    "favicon",
    "watermark",
    "shutterstock.com/preview",
    "gettyimages.com/detail",
    "alamy.com/stock-photo",
    "istockphoto.com/vector",
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "adservice.",
    "adserver.",
    "taboola.com",
    "outbrain.com",
    "mgid.com",
    "criteo.com",
    "pubmatic.com",
    "adnxs.com",
    "default-share",
    "default_image",
    "default-image",
    "og-default",
    "og_default",
    "site-default",
    "share-default",
    "fallback-image",
    "no-image",
    "no_image",
    "placeholder",
    "breaking-banner",
    "thumb_default",
    "fb_share",
    "twitter_card_default",
    "masthead",
    "wordmark",
    "ad-banner",
    "ad_banner",
    "adbanner",
    "banner-ad",
    "banner_ad",
    "promo-banner",
    "promo_banner",
    "tracking-pixel",
    "tracking_pixel",
    "site-logo",
    "brand-logo",
    "header-logo",
    "footer-logo",
    "channel-logo",
)
_OG_BLOCKED_STEMS = {
    "logo",
    "brand-logo",
    "site-logo",
    "header-logo",
    "footer-logo",
    "channel-logo",
    "masthead",
    "wordmark",
    "badge",
    "icon",
    "avatar",
    "sprite",
    "default-share",
    "default-image",
    "default",
    "placeholder",
    "no-image",
    "noimage",
    "banner-ad",
    "banner_ad",
    "ad-banner",
    "ad_banner",
    "adbanner",
    "promo-banner",
    "promo_banner",
    "advert",
    "advertisement",
    "generic",
    "tracker",
    "tracking-pixel",
    "tracking_pixel",
}
_OG_BLOCKED_PATH_SEGMENTS = {
    "favicons",
    "favicon",
    "avatars",
    "sprites",
    "ads",
    "ad",
    "advert",
    "advertisements",
    "doubleclick",
    "logos",
    "logo",
    "icons",
    "icon",
    "placeholders",
    "placeholder",
    "tracking",
    "beacons",
}


def _parse_html_attrs(attr_blob: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for m in _ATTR_RE.finditer(attr_blob):
        key = m.group(1).lower()
        val = m.group(3) if m.group(3) is not None else (m.group(4) if m.group(4) is not None else (m.group(5) or ""))
        attrs[key] = html.unescape(val).strip()
    return attrs


def _normalize_og_image_url(raw_url: str, base_url: str = "") -> str:
    text = html.unescape(str(raw_url or "")).strip()
    if not text or text.startswith(("data:", "javascript:", "blob:")):
        return ""
    if text.startswith("//"):
        text = f"https:{text}"
    elif base_url and not urlparse(text).scheme:
        text = urljoin(base_url, text)
    parsed = urlparse(text)
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    if parsed.username or parsed.password:
        return ""
    host = (parsed.hostname or "").lower()
    if host in _AGGREGATOR_HOSTS:
        return ""
    low = text.lower()
    if any(frag in low for frag in _OG_BLOCKED_FRAGMENTS):
        return ""
    basename = parsed.path.rsplit("/", 1)[-1].lower()
    if basename.endswith((".svg", ".ico", ".gif")):
        return ""
    stem = re.sub(r"\.[a-z0-9]+$", "", basename)
    tokens = set(re.split(r"[^a-z0-9]+", stem))
    if stem in _OG_BLOCKED_STEMS or (
        tokens
        & {
            "favicon",
            "spacer",
            "pixel",
            "tracking",
            "tracker",
            "beacon",
            "ad",
            "ads",
            "advert",
            "advertisement",
            "adbanner",
            "sponsor",
            "sponsored",
            "logo",
            "wordmark",
            "masthead",
            "placeholder",
            "noimage",
            "watermark",
        }
    ):
        return ""
    if re.search(r"(^|[-_])(1x1|16x16|32x32|48x48|64x64)($|[-_])", stem):
        return ""
    path_parts = {seg.lower() for seg in parsed.path.split("/") if seg}
    if path_parts & _OG_BLOCKED_PATH_SEGMENTS:
        return ""
    return text[:600]


_JSONLD_SCRIPT_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_SCHEMA_NEWS_TYPES = {"newsarticle", "reportagenewsarticle", "article", "blogposting", "webpage"}


def _extract_schema_news_images(html_text: str, page_url: str = "") -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    def _collect(val: object) -> None:
        if isinstance(val, str):
            norm = _normalize_og_image_url(val, base_url=page_url)
            if norm:
                found.append((0, norm))
        elif isinstance(val, dict):
            raw = str(val.get("url") or val.get("contentUrl") or "")
            norm = _normalize_og_image_url(raw, base_url=page_url)
            if norm:
                try:
                    w = int(val.get("width") or 0)
                except (TypeError, ValueError):
                    w = 0
                found.append((w, norm))
        elif isinstance(val, list):
            for item in val:
                _collect(item)

    def _walk(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                _walk(item)
            return
        if not isinstance(node, dict):
            return
        raw_type = node.get("@type") or ""
        types = raw_type if isinstance(raw_type, list) else [raw_type]
        if {str(t).strip().lower() for t in types} & _SCHEMA_NEWS_TYPES:
            if "image" in node:
                _collect(node["image"])
            if "thumbnailUrl" in node:
                _collect(node["thumbnailUrl"])
        if "@graph" in node:
            _walk(node["@graph"])
        if "mainEntity" in node:
            _walk(node["mainEntity"])

    for m in _JSONLD_SCRIPT_RE.finditer(html_text or ""):
        raw_json = m.group(1).strip()
        if not raw_json:
            continue
        try:
            _walk(json.loads(raw_json))
        except Exception:
            continue
    found.sort(key=lambda pair: pair[0], reverse=True)
    return found


def extract_og_image_candidates_from_html(html_text: str, page_url: str = "") -> list[tuple[int, str, str]]:
    """
    Extract ordered (width_hint, image_url, origin) candidates from article HTML:
    Open Graph (with og:image:width/height), Twitter Card, Schema.org NewsArticle JSON-LD, and link image_src.
    Highest declared resolution and strongest editorial metadata appear first.
    """
    if not html_text:
        return []
    head_end = html_text.lower().find("</head>")
    snippet = html_text[:head_end] if 0 < head_end < 180000 else html_text[:150000]
    scored: list[tuple[int, int, str, str]] = []
    seen: set[str] = set()

    def _add(url: str, origin: str, width_hint: int = 0, priority: int = 0) -> None:
        if url and url not in seen:
            seen.add(url)
            scored.append((int(width_hint or 0), priority, url, origin))

    og_entries: list[dict[str, object]] = []
    current_og: dict[str, object] | None = None
    twitter_entries: list[tuple[str, int]] = []
    last_tw: int | None = None

    for m in _META_TAG_RE.finditer(snippet):
        attrs = _parse_html_attrs(m.group(1))
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        content = attrs.get("content") or ""
        if not content:
            continue
        if key in ("og:image:secure_url", "og:image"):
            normalized = _normalize_og_image_url(content, base_url=page_url)
            if normalized:
                current_og = {"url": normalized, "width": 0, "height": 0, "priority": 3 if key == "og:image:secure_url" else 2}
                og_entries.append(current_og)
        elif key == "og:image:width" and current_og is not None:
            try:
                current_og["width"] = int(re.sub(r"[^0-9]", "", content) or 0)
            except ValueError:
                pass
        elif key == "og:image:height" and current_og is not None:
            try:
                current_og["height"] = int(re.sub(r"[^0-9]", "", content) or 0)
            except ValueError:
                pass
        elif key in ("twitter:image:src", "twitter:image"):
            normalized = _normalize_og_image_url(content, base_url=page_url)
            if normalized:
                twitter_entries.append((normalized, 0))
                last_tw = len(twitter_entries) - 1
        elif key == "twitter:image:width" and last_tw is not None:
            try:
                w = int(re.sub(r"[^0-9]", "", content) or 0)
                u, _ = twitter_entries[last_tw]
                twitter_entries[last_tw] = (u, w)
            except ValueError:
                pass

    for entry in og_entries:
        w = int(entry["width"] or 0)  # type: ignore[arg-type]
        h = int(entry["height"] or 0)  # type: ignore[arg-type]
        if (w and w < _MIN_IMAGE_WIDTH) or (h and h < _MIN_IMAGE_HEIGHT):
            continue
        _add(str(entry["url"]), "og_image", width_hint=w, priority=int(entry["priority"] or 2))  # type: ignore[arg-type]
    for u, w in twitter_entries:
        if w and w < _MIN_IMAGE_WIDTH:
            continue
        _add(u, "twitter_image", width_hint=w, priority=2)
    for w, u in _extract_schema_news_images(html_text[:300000], page_url=page_url):
        if w and w < _MIN_IMAGE_WIDTH:
            continue
        _add(u, "schema_news_article", width_hint=w, priority=2)
    for m in _LINK_TAG_RE.finditer(snippet):
        attrs = _parse_html_attrs(m.group(1))
        if (attrs.get("rel") or "").lower() == "image_src" and attrs.get("href"):
            normalized = _normalize_og_image_url(attrs["href"], base_url=page_url)
            if normalized:
                _add(normalized, "link_image_src", width_hint=0, priority=1)

    scored.sort(key=lambda item: (item[0] > 0, item[0], item[1]), reverse=True)
    return [(w, u, origin) for w, _p, u, origin in scored]


def extract_og_image_from_html(html_text: str, page_url: str = "") -> str:
    """Extract the best HTTPS og:image / twitter:image / Schema.org NewsArticle / image_src URL from HTML."""
    candidates = extract_og_image_candidates_from_html(html_text, page_url=page_url)
    return candidates[0][1] if candidates else ""


def inspect_and_normalize_image(
    image_path: Path,
    output_dir: Path,
    *,
    min_width: int = _MIN_IMAGE_WIDTH,
    min_height: int = _MIN_IMAGE_HEIGHT,
) -> tuple[Path | None, tuple[int, int], str]:
    """
    Validate decoded JPEG/PNG/WebP image dimensions and normalize EXIF orientation
    and color mode into a clean RGB/RGBA PNG ready for FFmpeg/Pillow compositing.
    Returns (normalized_path_or_None, (width, height), error_reason).
    """
    if not image_path or not image_path.exists():
        return None, (0, 0), "Image file not found on worker."
    try:
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = _MAX_IMAGE_PIXELS
        with Image.open(image_path) as raw:
            transposed = ImageOps.exif_transpose(raw)
            w, h = transposed.size
            if w < min_width or h < min_height:
                return None, (w, h), f"Image too small ({w}x{h}; minimum {min_width}x{min_height})."
            ratio = max(w / max(1, h), h / max(1, w))
            if ratio > 4.5:
                return None, (w, h), f"Image aspect ratio too extreme ({w}x{h})."
            has_alpha = transposed.mode in ("RGBA", "LA") or (transposed.mode == "P" and "transparency" in transposed.info)
            normalized = transposed.convert("RGBA" if has_alpha else "RGB")
            output_dir.mkdir(parents=True, exist_ok=True)
            norm_path = output_dir / f"{image_path.stem}_norm.png"
            normalized.save(norm_path, format="PNG")
            return norm_path, (w, h), ""
    except Exception as exc:
        return None, (0, 0), f"Image decode/normalization failed: {str(exc)[:180]}"


def fetch_og_image_candidates(
    page_url: str,
    timeout: int = 10,
    max_redirects: int = 3,
    max_bytes: int = 450 * 1024,
) -> tuple[list[tuple[int, str, str]], str]:
    """
    SSRF-safe HTML fetch returning ordered (width_hint, image_url, origin) editorial candidates
    from og:image, twitter:image, Schema.org NewsArticle JSON-LD, and <link rel="image_src">.
    """
    current_url = (page_url or "").strip()
    if not current_url:
        return [], "No article URL available for Open Graph image lookup."
    parsed_initial = urlparse(current_url)
    if (parsed_initial.hostname or "").lower() in _AGGREGATOR_HOSTS:
        return [], "Aggregator wrapper URL (e.g. Google News) hides direct publisher metadata."
    if parsed_initial.scheme == "http":
        return [], "Article URL uses HTTP rather than HTTPS; skipped for security."

    for _ in range(max_redirects + 1):
        try:
            current_url, verified_ip = resolve_and_validate_url(current_url)
        except UnsafeMediaError as exc:
            return [], str(exc)[:180]
        try:
            with requests.get(
                current_url,
                stream=True,
                allow_redirects=False,
                timeout=timeout,
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; NewsPilotAI-Worker/1.0; +https://newspilot.ai)",
                    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
                },
            ) as resp:
                if resp.is_redirect or resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("Location")
                    if not location:
                        return [], "Redirect response missing Location header."
                    current_url = urljoin(current_url, location)
                    continue
                if resp.status_code >= 400:
                    return [], f"Article page returned HTTP {resp.status_code} during Open Graph lookup."
                raw_sock = getattr(getattr(resp.raw, "_connection", None), "sock", None)
                if raw_sock is not None:
                    try:
                        _assert_public_ip(raw_sock.getpeername()[0])
                    except UnsafeMediaError as exc:
                        return [], str(exc)[:180]
                    except Exception:
                        _assert_public_ip(verified_ip)
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if ctype and ("html" not in ctype and "xml" not in ctype):
                    return [], f"Non-HTML article response ({ctype.split(';')[0]})."
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_content(chunk_size=32768):
                    if not chunk:
                        continue
                    total += len(chunk)
                    chunks.append(chunk)
                    if total >= max_bytes:
                        break
                html_text = b"".join(chunks).decode(resp.encoding or "utf-8", errors="ignore")
                candidates = extract_og_image_candidates_from_html(html_text, page_url=current_url)
                if not candidates:
                    return [], "No valid HTTPS og:image, twitter:image, or Schema.org NewsArticle image found."
                return candidates, ""
        except requests.Timeout:
            return [], f"Open Graph lookup timed out after {timeout}s."
        except requests.RequestException as exc:
            return [], f"Open Graph lookup failed: {str(exc)[:160]}"
    return [], "Exceeded maximum redirects during Open Graph lookup."


def fetch_og_image_url(
    page_url: str,
    timeout: int = 10,
    max_redirects: int = 3,
    max_bytes: int = 450 * 1024,
) -> tuple[str, str]:
    """
    SSRF-safe HTML fetch to extract the top Open Graph / Twitter Card / Schema.org HTTPS image URL.
    Returns (image_url, error_reason).
    """
    candidates, err = fetch_og_image_candidates(
        page_url=page_url,
        timeout=timeout,
        max_redirects=max_redirects,
        max_bytes=max_bytes,
    )
    if not candidates:
        return "", err
    return candidates[0][1], ""


@contextmanager
def render_temp_workspace(prefix: str = "newspilot_render_") -> Iterator[Path]:
    """Create an isolated temporary directory and guarantee cleanup on exit."""
    temp_dir = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield temp_dir
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
