"""Security primitives: Fernet encryption, SSRF-safe HTTP fetch, secret redaction."""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import logging
import re
import socket
from urllib.parse import urljoin, urlparse

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError


class SensitiveDataFilter(logging.Filter):
    """Redacts bearer tokens, API keys, passwords, and secrets from logs."""

    PATTERNS = [
        re.compile(r"(Bearer\s+)[A-Za-z0-9\-\._~\+\/]+=*", re.IGNORECASE),
        re.compile(r"(api[_-]?key|token|secret|password|authorization)([\"']?\s*[:=]\s*[\"']?)([^\"'\s&]+)", re.IGNORECASE),
        re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"),
    ]

    def filter(self, record: logging.LogRecord) -> bool:
        message = str(record.getMessage())
        for pattern in self.PATTERNS:
            if pattern.groups >= 3:
                message = pattern.sub(r"\1\2[REDACTED]", message)
            elif pattern.groups == 1:
                message = pattern.sub(r"\1[REDACTED]", message)
            else:
                message = pattern.sub("[REDACTED]", message)
        record.msg = message
        record.args = ()
        return True


def _get_fernet() -> Fernet:
    raw_key = getattr(settings, "FIELD_ENCRYPTION_KEY", "") or ""
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except Exception as exc:
            raise ValueError("Invalid FIELD_ENCRYPTION_KEY. Generate one using Fernet.generate_key().") from exc
    digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored secret. Verify FIELD_ENCRYPTION_KEY matches.") from exc


BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "169.254.169.254"}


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
        raise ValidationError("URL resolves to a restricted private or loopback IP address.")


def validate_external_url(url: str, allow_http: bool = False) -> str:
    """Validate user-supplied RSS/media URLs to mitigate SSRF attacks."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme not in allowed_schemes:
        raise ValidationError(f"URL scheme must be {' or '.join(sorted(allowed_schemes))}.")
    if parsed.username or parsed.password:
        raise ValidationError("URL must not contain embedded credentials.")
    hostname = (parsed.hostname or "").lower()
    if not hostname or hostname in BLOCKED_HOSTS:
        raise ValidationError("URL host is not permitted.")

    try:
        resolved_ips = {info[4][0] for info in socket.getaddrinfo(hostname, None)}
    except socket.gaierror as exc:
        raise ValidationError(f"Unable to resolve hostname: {hostname}") from exc

    if not resolved_ips:
        raise ValidationError(f"Unable to resolve hostname: {hostname}")

    for ip_str in resolved_ips:
        _assert_public_ip(ip_str)
    return cleaned


def safe_http_get(
    url: str,
    timeout: int = 12,
    headers: dict[str, str] | None = None,
    max_redirects: int = 3,
    max_bytes: int = 5 * 1024 * 1024,
) -> requests.Response:
    """Fetch external URL with per-hop SSRF validation (blocks redirect-to-private-IP and DNS rebinding attacks)."""
    current = validate_external_url(url, allow_http=False)
    for _ in range(max_redirects + 1):
        resp = requests.get(
            current,
            timeout=timeout,
            headers=headers or {"User-Agent": "NewsPilotAI/1.0 (+https://newspilot.ai)"},
            allow_redirects=False,
            stream=True,
        )
        if resp.is_redirect or resp.status_code in {301, 302, 303, 307, 308}:
            location = resp.headers.get("Location")
            resp.close()
            if not location:
                raise ValidationError("Redirect response missing Location header.")
            current = validate_external_url(urljoin(current, location), allow_http=False)
            continue
        raw_sock = getattr(getattr(resp.raw, "_connection", None), "sock", None)
        if raw_sock is not None:
            try:
                peer_ip = raw_sock.getpeername()[0]
                _assert_public_ip(peer_ip)
            except ValidationError:
                resp.close()
                raise
            except Exception:
                pass
        raw_len = (resp.headers.get("Content-Length") or "").strip()
        try:
            content_len = int(raw_len) if raw_len else 0
        except ValueError:
            content_len = 0
        if content_len > max_bytes:
            resp.close()
            raise ValidationError(f"Remote response exceeds maximum allowed size ({max_bytes} bytes).")
        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            total += len(chunk)
            if total > max_bytes:
                resp.close()
                raise ValidationError(f"Remote download exceeded maximum allowed size ({max_bytes} bytes).")
            chunks.append(chunk)
        resp._content = b"".join(chunks)
        return resp
    raise ValidationError("Too many HTTP redirects while fetching URL.")


def sanitize_untrusted_text(text: str, max_length: int = 4000) -> str:
    """Strip control characters and bound length before inserting article text into AI prompts."""
    if not text:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    return cleaned.strip()[:max_length]
