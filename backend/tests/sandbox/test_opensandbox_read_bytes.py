"""Unit tests for native binary OpenSandboxProvider.read_file_bytes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from backend.app.common.config import OpenSandboxConnectionSettings
from backend.app.sandbox.contracts import SandboxError, SandboxErrorCode, SandboxHandle
from backend.app.sandbox.opensandbox import (
    OpenSandboxProvider,
    build_prepare_read_helper,
    build_prepare_write_helper,
)


def _run_helper(script: str, payload: str) -> dict[str, object]:
    env = dict(os.environ)
    env["MERA_HELPER_PAYLOAD"] = payload
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr!r}"
    loaded: object = json.loads(proc.stdout)
    assert isinstance(loaded, dict)
    return loaded


def test_prepare_read_helper_validates_realpath_file_type_and_size(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (outside / "secret.bin").write_bytes(b"SECRET")
    (workspace / "report.bin").write_bytes(b"\x89PNG\r\n\x1a\n12345")
    (workspace / "subdir").mkdir()
    os.symlink(outside / "secret.bin", workspace / "escape.bin")

    script, payload = build_prepare_read_helper(
        workspace_root=str(workspace),
        path=str(workspace / "report.bin"),
        max_bytes=1024,
    )
    ok_res = _run_helper(script, payload)
    assert ok_res["ok"] is True
    assert ok_res["resolved_path"] == str((workspace / "report.bin").resolve())

    # Oversized
    script, payload = build_prepare_read_helper(
        workspace_root=str(workspace),
        path=str(workspace / "report.bin"),
        max_bytes=4,
    )
    assert _run_helper(script, payload) == {"ok": False, "error_code": "file_too_large"}

    # Symlink escape
    script, payload = build_prepare_read_helper(
        workspace_root=str(workspace),
        path=str(workspace / "escape.bin"),
        max_bytes=1024,
    )
    assert _run_helper(script, payload) == {"ok": False, "error_code": "path_outside_workspace"}

    # Directory
    script, payload = build_prepare_read_helper(
        workspace_root=str(workspace),
        path=str(workspace / "subdir"),
        max_bytes=1024,
    )
    assert _run_helper(script, payload) == {"ok": False, "error_code": "not_a_file"}


@pytest.mark.asyncio
async def test_opensandbox_provider_read_file_bytes_uses_native_files_api() -> None:
    provider = OpenSandboxProvider(OpenSandboxConnectionSettings())
    raw_png = b"\x89PNG\r\n\x1a\n\x00\x01\x02\xffbinary"
    read_calls: list[tuple[str, str | None, int | None, int | None]] = []

    class _FakeFiles:
        async def read_bytes(
            self,
            path: str,
            *,
            range_header: str | None = None,
            offset: int | None = None,
            limit: int | None = None,
        ) -> bytes:
            assert offset is None and limit is None, (
                "OpenSandbox offset/limit are 1-based line numbers; binary reads must use range_header"
            )
            read_calls.append((path, range_header, offset, limit))
            return raw_png

    class _FakeCommands:
        async def run(self, command: str, *, opts: object = None) -> object:
            del command, opts
            return SimpleNamespace(
                logs=SimpleNamespace(
                    stdout=[
                        SimpleNamespace(
                            text=json.dumps({"ok": True, "resolved_path": "/workspace/chart.png"})
                        )
                    ],
                    stderr=[],
                ),
                error=None,
                exit_code=0,
                complete=SimpleNamespace(execution_time_in_millis=1),
            )

    fake_client = SimpleNamespace(
        id="sbx-native-1",
        files=_FakeFiles(),
        commands=_FakeCommands(),
    )
    provider._cache_client("sbx-native-1", fake_client)  # type: ignore[arg-type]
    handle = SandboxHandle(
        provider="opensandbox",
        external_sandbox_id="sbx-native-1",
        workspace_root="/workspace",
    )

    try:
        data = await provider.read_file_bytes(handle, "/workspace/chart.png", max_bytes=1024)
        assert data == raw_png
        assert read_calls == [("/workspace/chart.png", "bytes=0-1024", None, None)]

        # Defensive oversize check if file grew between helper and read_bytes
        with pytest.raises(SandboxError) as exc_info:
            await provider.read_file_bytes(handle, "/workspace/chart.png", max_bytes=4)
        assert exc_info.value.code is SandboxErrorCode.FILE_TOO_LARGE
        assert read_calls[-1] == ("/workspace/chart.png", "bytes=0-4", None, None)
    finally:
        await provider.aclose()


def test_prepare_write_helper_does_not_create_dirs_outside_workspace_via_symlink(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    os.symlink(outside, workspace / "escape_dir")

    script, payload = build_prepare_write_helper(
        workspace_root=str(workspace),
        path=str(workspace / "escape_dir" / "nested" / "pwned.txt"),
    )
    res = _run_helper(script, payload)
    assert res == {"ok": False, "error_code": "path_outside_workspace"}
    assert not (outside / "nested").exists()


@pytest.mark.asyncio
async def test_opensandbox_provider_read_file_bytes_short_circuits_empty_file() -> None:
    provider = OpenSandboxProvider(OpenSandboxConnectionSettings())
    read_calls: list[str] = []

    class _FakeFiles:
        async def read_bytes(self, path: str, *, range_header: str | None = None) -> bytes:
            del range_header
            read_calls.append(path)
            raise AssertionError("read_bytes must not be called for 0-byte files")

    class _FakeCommands:
        async def run(self, command: str, *, opts: object = None) -> object:
            del command, opts
            return SimpleNamespace(
                logs=SimpleNamespace(
                    stdout=[
                        SimpleNamespace(
                            text=json.dumps(
                                {
                                    "ok": True,
                                    "resolved_path": "/workspace/empty.txt",
                                    "size_bytes": 0,
                                }
                            )
                        )
                    ],
                    stderr=[],
                ),
                error=None,
                exit_code=0,
                complete=SimpleNamespace(execution_time_in_millis=1),
            )

    fake_client = SimpleNamespace(
        id="sbx-empty-1",
        files=_FakeFiles(),
        commands=_FakeCommands(),
    )
    provider._cache_client("sbx-empty-1", fake_client)  # type: ignore[arg-type]
    handle = SandboxHandle(
        provider="opensandbox",
        external_sandbox_id="sbx-empty-1",
        workspace_root="/workspace",
    )

    try:
        data = await provider.read_file_bytes(handle, "/workspace/empty.txt", max_bytes=1024)
        assert data == b""
        assert read_calls == []
    finally:
        await provider.aclose()
