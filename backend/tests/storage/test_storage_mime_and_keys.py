"""Unit tests for storage key/URL generation, multipart planning, MIME sniffing, and CSP headers."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from backend.app.storage.contracts import (
    build_object_key,
    build_public_url,
    compute_multipart_plan,
)
from backend.app.storage.mime import (
    build_content_disposition,
    content_security_policy_for_mime,
    detect_mime_type,
    sanitize_display_filename,
    sanitize_key_filename,
)

_HTTP_GOLDEN = json.loads(
    Path("docs/contracts/phase2.1/http-golden.json").read_text(encoding="utf-8")
)


def test_build_object_key_and_public_url_are_high_entropy_and_safe() -> None:
    now = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    key = build_object_key(
        key_prefix="files",
        filename="../../季度报表 final.xlsx",
        now=now,
    )
    assert re.fullmatch(r"files/2026/12/[0-9a-f]{32}/[A-Za-z0-9._-]+", key)
    assert key.endswith(".xlsx")
    assert ".." not in key

    url = build_public_url(public_base_url="https://cdn.example.com/", object_key=key)
    assert url == f"https://cdn.example.com/{key}"


def test_sanitize_display_and_key_filenames() -> None:
    assert sanitize_display_filename("../dir/季度报表.xlsx") == "季度报表.xlsx"
    assert sanitize_display_filename("evil\r\nSet-Cookie: a=1\x00.txt") == "evilSet-Cookie_ a=1.txt" or (
        "\r" not in sanitize_display_filename("evil\r\nSet-Cookie: a=1\x00.txt")
        and "\n" not in sanitize_display_filename("evil\r\nSet-Cookie: a=1\x00.txt")
        and "\x00" not in sanitize_display_filename("evil\r\nSet-Cookie: a=1\x00.txt")
    )
    assert sanitize_display_filename("   ") == "file"
    assert sanitize_display_filename(None) == "file"

    key_name = sanitize_key_filename("季度报表.xlsx")
    assert key_name.endswith(".xlsx")
    assert all(ch.isascii() for ch in key_name)


def test_compute_multipart_plan_scales_for_large_uploads() -> None:
    part_size, part_count = compute_multipart_plan(
        size_bytes=25 * 1024 * 1024,
        default_part_size=8 * 1024 * 1024,
    )
    assert part_size == 8 * 1024 * 1024
    assert part_count == 4

    # 2 GiB with 8 MiB part size = 256 parts <= 10000
    part_size_2g, part_count_2g = compute_multipart_plan(
        size_bytes=2 * 1024 * 1024 * 1024,
        default_part_size=8 * 1024 * 1024,
    )
    assert part_size_2g == 8 * 1024 * 1024
    assert part_count_2g == 256

    # Huge size that would exceed 10,000 parts at 5 MiB must auto-scale part_size
    part_size_huge, part_count_huge = compute_multipart_plan(
        size_bytes=60 * 1024 * 1024 * 1024,
        default_part_size=5 * 1024 * 1024,
    )
    assert part_count_huge <= 10_000
    assert part_size_huge * part_count_huge >= 60 * 1024 * 1024 * 1024


@pytest.mark.parametrize(
    ("filename", "head", "declared", "expected"),
    [
        ("photo.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16, None, "image/png"),
        ("fake.png", b"<!DOCTYPE html><html><script>alert(1)</script></html>", "image/png", "text/html"),
        ("evil.txt", b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>", "text/plain", "image/svg+xml"),
        ("doc.pdf", b"%PDF-1.7\n...", None, "application/pdf"),
        ("clip.mp4", b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00", "video/mp4", "video/mp4"),
        ("sheet.xlsx", b"PK\x03\x04" + b"\x00" * 16, None, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("data.csv", b"a,b,c\n1,2,3\n", None, "text/csv"),
        ("notes.md", b"# Hello\n", None, "text/markdown"),
        ("config.json", b'{"ok": true}', None, "application/json"),
        ("raw.bin", b"\x01\x02\x03\x00\xff", None, "application/octet-stream"),
    ],
)
def test_detect_mime_type_sniffs_magic_and_blocks_disguised_html_svg(
    filename: str,
    head: bytes,
    declared: str | None,
    expected: str,
) -> None:
    assert (
        detect_mime_type(filename=filename, head_bytes=head, declared_content_type=declared)
        == expected
    )


def test_content_security_policy_tiers_match_golden() -> None:
    headers = _HTTP_GOLDEN["content_security_headers"]
    for untrusted in ("text/html", "image/svg+xml", "application/xml", "application/octet-stream"):
        assert content_security_policy_for_mime(untrusted) == headers["untrusted_csp"]
    for safe in ("application/pdf", "image/png", "image/jpeg", "video/mp4", "audio/mpeg"):
        assert content_security_policy_for_mime(safe) == headers["safe_media_and_pdf_csp"]


def test_build_content_disposition_prevents_header_injection() -> None:
    header = build_content_disposition(filename='季度"报表\r\n.xlsx', disposition="attachment")
    assert "\r" not in header and "\n" not in header
    assert header.startswith("attachment; filename=")
    assert "filename*=UTF-8''" in header
