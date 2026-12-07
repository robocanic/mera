"""Pure MIME sniffing, filename sanitization, CSP tiering, and Content-Disposition helpers."""

from __future__ import annotations

import mimetypes
import re
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import quote

UNTRUSTED_CSP = "default-src 'none'; sandbox"
SAFE_MEDIA_AND_PDF_CSP = (
    "default-src 'none'; object-src 'self'; media-src 'self'; "
    "img-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"
)

_SAFE_MEDIA_AND_PDF_MIMES: frozenset[str] = frozenset(
    {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "video/mp4",
        "video/webm",
        "video/quicktime",
        "audio/mpeg",
        "audio/wav",
        "audio/ogg",
        "audio/mp4",
        "audio/webm",
    }
)

_EXTENSION_MIME_MAP: dict[str, str] = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".xml": "application/xml",
    ".html": "text/html",
    ".htm": "text/html",
    ".svg": "image/svg+xml",
    ".txt": "text/plain",
    ".log": "text/plain",
    ".py": "text/x-python",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".ts": "text/typescript",
    ".tsx": "text/typescript",
    ".css": "text/css",
    ".sh": "text/x-shellscript",
    ".sql": "application/sql",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
}

_ZIP_OFFICE_EXTENSIONS: frozenset[str] = frozenset({".xlsx", ".docx", ".pptx"})
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_KEY_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")
_HTML_SNIFF_RE = re.compile(
    rb"^\s*(?:<!doctype\s+html\b|<html\b|<head\b|<body\b|<script\b|<iframe\b)",
    re.IGNORECASE,
)
_SVG_SNIFF_RE = re.compile(
    rb"^\s*(?:<\?xml\b[^>]*>\s*)?(?:<!doctype\s+svg\b[^>]*>\s*)?<svg\b",
    re.IGNORECASE,
)
_MIME_TOKEN_RE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]{0,63}/[a-z0-9][a-z0-9!#$&^_.+-]{0,127}$")


def sanitize_display_filename(raw_name: str | None) -> str:
    """Return a clean single-segment UTF-8 display filename without traversal or control chars."""
    if raw_name is None:
        return "file"
    normalized = raw_name.replace("\\", "/")
    cleaned_controls = _CONTROL_CHARS_RE.sub("", normalized).strip()
    leaf = PurePosixPath(cleaned_controls).name if cleaned_controls else ""
    leaf = leaf.strip().strip(".")
    if not leaf or leaf in {".", ".."}:
        # Preserve extension if original was e.g. ".env" or "..xlsx"
        stripped = cleaned_controls.split("/")[-1].strip()
        if stripped and stripped not in {".", ".."} and not stripped.startswith(".."):
            leaf = stripped
        else:
            return "file"
    # Replace header/path hazardous characters while keeping readable UTF-8 text
    safe = leaf.replace("/", "_").replace("\\", "_").replace(":", "_").replace('"', "_")
    safe = safe.strip()
    if not safe:
        return "file"
    if len(safe) > 255:
        suffix = PurePosixPath(safe).suffix
        stem = safe[: 255 - len(suffix)] if suffix and len(suffix) < 32 else safe[:255]
        safe = f"{stem}{suffix}" if suffix and len(suffix) < 32 else stem
    return safe


def sanitize_key_filename(raw_name: str | None) -> str:
    """Return a strictly ASCII URL-safe filename segment (<= 120 bytes) for S3 object keys."""
    display = sanitize_display_filename(raw_name)
    suffix = PurePosixPath(display).suffix.lower()
    if suffix and (not suffix.isascii() or not re.fullmatch(r"\.[a-z0-9]{1,16}", suffix)):
        suffix = ""
    raw_stem = display[: -len(suffix)] if suffix else display
    ascii_stem = _UNSAFE_KEY_CHARS_RE.sub("_", raw_stem).strip("._-")
    if not ascii_stem:
        ascii_stem = "file"
    max_stem = max(1, 120 - len(suffix))
    ascii_stem = ascii_stem[:max_stem].rstrip("._-") or "file"
    return f"{ascii_stem}{suffix}"


def _normalize_declared_mime(declared: str | None) -> str | None:
    if not declared:
        return None
    base = declared.split(";", maxsplit=1)[0].strip().lower()
    if _MIME_TOKEN_RE.fullmatch(base):
        return base
    return None


def _sniff_magic_mime(head_bytes: bytes, suffix: str) -> str | None:
    if not head_bytes:
        return None
    sample = head_bytes[:8192]
    if sample.startswith(b"\xef\xbb\xbf"):
        sample = sample[3:]
    # Active web markup sniffing takes highest priority to defeat disguised uploads.
    if _SVG_SNIFF_RE.search(sample):
        return "image/svg+xml"
    if _HTML_SNIFF_RE.search(sample):
        return "text/html"
    if head_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head_bytes.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(head_bytes) >= 12 and head_bytes[:4] == b"RIFF" and head_bytes[8:12] == b"WEBP":
        return "image/webp"
    if len(head_bytes) >= 12 and head_bytes[:4] == b"RIFF" and head_bytes[8:12] == b"WAVE":
        return "audio/wav"
    if head_bytes.startswith(b"%PDF-"):
        return "application/pdf"
    if head_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    if head_bytes.startswith(b"OggS"):
        return "audio/ogg"
    if head_bytes.startswith(b"ID3") or (
        len(head_bytes) >= 2 and head_bytes[0] == 0xFF and (head_bytes[1] & 0xE0) == 0xE0
    ):
        if suffix in {".mp3", ""}:
            return "audio/mpeg"
    if len(head_bytes) >= 12 and head_bytes[4:8] == b"ftyp":
        brand = head_bytes[8:12]
        if brand == b"qt  ":
            return "video/quicktime"
        if brand in {b"M4A ", b"M4B "}:
            return "audio/mp4"
        return "video/mp4"
    if head_bytes.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        if suffix in _ZIP_OFFICE_EXTENSIONS:
            return _EXTENSION_MIME_MAP[suffix]
        return "application/zip"
    return None


def detect_mime_type(
    *,
    filename: str,
    head_bytes: bytes = b"",
    declared_content_type: str | None = None,
) -> str:
    """Detect canonical MIME type from magic bytes, extension, and optional declared hint."""
    clean_name = sanitize_display_filename(filename)
    suffix = PurePosixPath(clean_name).suffix.lower()

    sniffed = _sniff_magic_mime(head_bytes, suffix)
    if sniffed is not None:
        return sniffed

    if suffix in _EXTENSION_MIME_MAP:
        return _EXTENSION_MIME_MAP[suffix]

    guessed, _ = mimetypes.guess_type(clean_name, strict=False)
    if guessed:
        normalized_guess = _normalize_declared_mime(guessed)
        if normalized_guess is not None:
            return normalized_guess

    normalized_declared = _normalize_declared_mime(declared_content_type)
    if normalized_declared is not None and normalized_declared != "application/octet-stream":
        return normalized_declared

    if head_bytes and b"\x00" not in head_bytes:
        try:
            head_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return "application/octet-stream"
        return "text/plain"
    return "application/octet-stream"


def content_security_policy_for_mime(mime_type: str) -> str:
    """Return MIME-tiered CSP header for /api/v1/files/{id}/content responses."""
    normalized = mime_type.split(";", maxsplit=1)[0].strip().lower()
    if normalized in _SAFE_MEDIA_AND_PDF_MIMES:
        return SAFE_MEDIA_AND_PDF_CSP
    return UNTRUSTED_CSP


def build_content_disposition(
    *,
    filename: str,
    disposition: Literal["inline", "attachment"],
) -> str:
    """Build an RFC 5987 safe Content-Disposition header immune to header injection."""
    display = sanitize_display_filename(filename)
    ascii_fallback = sanitize_key_filename(display)
    encoded_utf8 = quote(display, safe="")
    return f'{disposition}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_utf8}'
