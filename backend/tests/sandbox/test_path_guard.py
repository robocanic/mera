"""Unit tests for sandbox /workspace path guard and UTF-8 head-tail truncation."""

from __future__ import annotations

import pytest
from backend.app.sandbox.contracts import SandboxError, SandboxErrorCode
from backend.app.sandbox.path_guard import (
    resolve_workspace_path,
    to_workspace_relative,
    truncate_head_tail,
)


def test_resolve_workspace_path_normalizes_relative_and_absolute() -> None:
    assert resolve_workspace_path(None) == "/workspace"
    assert resolve_workspace_path("") == "/workspace"
    assert resolve_workspace_path(".") == "/workspace"
    assert resolve_workspace_path("reports/daily.csv") == "/workspace/reports/daily.csv"
    assert resolve_workspace_path("./a/b/../c.py") == "/workspace/a/c.py"
    assert resolve_workspace_path("/workspace") == "/workspace"
    assert resolve_workspace_path("/workspace/sub/file.txt") == "/workspace/sub/file.txt"


@pytest.mark.parametrize(
    "bad_path",
    [
        "../etc/passwd",
        "a/../../etc/passwd",
        "/etc/passwd",
        "/workspace2/secret.txt",
        "/workspace/../root/.ssh/id_rsa",
        "foo\x00bar.py",
        "/workspace/foo\x00.txt",
    ],
)
def test_resolve_workspace_path_rejects_escape_and_nul(bad_path: str) -> None:
    with pytest.raises(SandboxError) as exc_info:
        resolve_workspace_path(bad_path)
    assert exc_info.value.code is SandboxErrorCode.PATH_OUTSIDE_WORKSPACE


def test_to_workspace_relative_formats_clean_paths() -> None:
    assert to_workspace_relative("/workspace") == "."
    assert to_workspace_relative("/workspace/reports/summary.md") == "reports/summary.md"


def test_truncate_head_tail_preserves_short_text_unchanged() -> None:
    text = "hello world\nline 2"
    result, truncated = truncate_head_tail(text, max_bytes=1024)
    assert result == text
    assert truncated is False


def test_truncate_head_tail_keeps_head_tail_and_valid_utf8() -> None:
    text = "头部内容-" * 30 + "中间日志-" * 200 + "尾部报错Traceback"
    result, truncated = truncate_head_tail(text, max_bytes=400)
    assert truncated is True
    assert len(result.encode("utf-8")) <= 400
    assert result.startswith("头部内容")
    assert result.endswith("尾部报错Traceback")
    assert "truncated" in result
