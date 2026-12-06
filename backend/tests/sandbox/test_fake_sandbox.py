"""Verification tests for FakeSandboxProvider in-memory behavior."""

from __future__ import annotations

import pytest
from backend.app.sandbox.contracts import (
    SandboxCreateSpec,
    SandboxError,
    SandboxErrorCode,
    SandboxGlobRequest,
    SandboxGrepRequest,
    SandboxNetworkPolicy,
    SandboxReadSliceRequest,
)
from backend.tests.support.fake_sandbox import FakeSandboxProvider


@pytest.mark.asyncio
async def test_fake_sandbox_lifecycle_and_workspace_operations() -> None:
    provider = FakeSandboxProvider()
    handle = await provider.create(
        SandboxCreateSpec(
            image="python:3.12-slim",
            ttl_seconds=600,
            cpu="1",
            memory="1Gi",
            network_policy=SandboxNetworkPolicy(egress_mode="allow_public"),
        )
    )
    assert await provider.connect(handle.external_sandbox_id) == handle

    await provider.write_file_bytes(handle, "/workspace/src/app.py", b"line1\nhello world\nline3\n")
    await provider.write_file_bytes(handle, "/workspace/bin/data.bin", b"\x00\x01\x02")

    sliced = await provider.read_text_slice(
        handle,
        SandboxReadSliceRequest(path="/workspace/src/app.py", offset=2, limit=1),
    )
    assert sliced.content == "2|hello world"
    assert sliced.total_lines == 3
    assert sliced.truncated is True

    with pytest.raises(SandboxError) as bin_exc:
        await provider.read_text_slice(
            handle, SandboxReadSliceRequest(path="/workspace/bin/data.bin")
        )
    assert bin_exc.value.code is SandboxErrorCode.BINARY_FILE_NOT_SUPPORTED

    globbed = await provider.glob_files(
        handle, SandboxGlobRequest(pattern="**/*.py", base_path="/workspace")
    )
    assert [m.path for m in globbed.matches] == ["src/app.py"]

    grepped = await provider.grep_files(
        handle, SandboxGrepRequest(pattern="HELLO", case_sensitive=False)
    )
    assert len(grepped.matches) == 1
    assert grepped.matches[0].line_number == 2

    # Simulated symlink escape is rejected
    provider.live_sandboxes[handle.external_sandbox_id].symlinks["/workspace/escape"] = "/etc"
    with pytest.raises(SandboxError) as sym_exc:
        await provider.read_file_bytes(handle, "/workspace/escape/passwd", max_bytes=1024)
    assert sym_exc.value.code is SandboxErrorCode.PATH_OUTSIDE_WORKSPACE

    await provider.destroy(handle.external_sandbox_id)
    assert await provider.connect(handle.external_sandbox_id) is None
    # Destroy is idempotent
    await provider.destroy(handle.external_sandbox_id)
