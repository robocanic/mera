"""Unit tests for OpenSandboxProvider policy mapping, env-payload helpers, and SDK errors."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from backend.app.common.config import OpenSandboxConnectionSettings
from backend.app.sandbox.contracts import (
    SandboxCommandTimeoutError,
    SandboxError,
    SandboxErrorCode,
    SandboxNetworkPolicy,
)
from backend.app.sandbox.opensandbox import (
    OpenSandboxProvider,
    build_glob_helper,
    build_grep_helper,
    build_network_policy,
    build_prepare_write_helper,
    build_read_bytes_helper,
    build_read_slice_helper,
    map_sdk_exception,
)
from opensandbox.exceptions import (
    SandboxApiException,
    SandboxConnectionException,
    SandboxReadyTimeoutException,
    SandboxTimeoutException,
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
    assert proc.returncode == 0, f"helper failed: stderr={proc.stderr!r}"
    loaded: object = json.loads(proc.stdout)
    assert isinstance(loaded, dict)
    return loaded


def test_build_network_policy_modes() -> None:
    assert build_network_policy(SandboxNetworkPolicy(egress_mode="allow_public")) is None

    deny_all = build_network_policy(SandboxNetworkPolicy(egress_mode="deny_all"))
    assert deny_all is not None
    assert deny_all.default_action == "deny"
    assert deny_all.egress == []

    allowlist = build_network_policy(
        SandboxNetworkPolicy(
            egress_mode="allowlist",
            allowed_domains=("pypi.org", "*.pythonhosted.org"),
        )
    )
    assert allowlist is not None
    assert allowlist.default_action == "deny"
    assert allowlist.egress is not None
    assert [(r.action, r.target) for r in allowlist.egress] == [
        ("allow", "pypi.org"),
        ("allow", "*.pythonhosted.org"),
    ]


def test_helper_env_payload_read_write_glob_grep_and_injection_defense(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")

    # Filename containing shell metacharacters must be handled safely without shell interpolation.
    tricky_name = "report 'quoted' $(echo pwned).txt"
    tricky_path = str(workspace / tricky_name)
    prep_script, prep_payload = build_prepare_write_helper(
        workspace_root=str(workspace),
        path=tricky_path,
    )
    assert tricky_name not in prep_script
    prep_out = _run_helper(prep_script, prep_payload)
    assert prep_out["ok"] is True
    resolved_target = Path(str(prep_out["resolved_path"]))
    resolved_target.write_bytes(b"alpha\npassword: str\ntarget line\n")

    read_bytes_out = _run_helper(
        *build_read_bytes_helper(
            workspace_root=str(workspace),
            path=tricky_path,
            max_bytes=1024,
        )
    )
    assert read_bytes_out["ok"] is True

    slice_out = _run_helper(
        *build_read_slice_helper(
            workspace_root=str(workspace),
            path=tricky_path,
            offset=2,
            limit=2,
            max_bytes=4096,
        )
    )
    assert slice_out["ok"] is True
    assert slice_out["content"] == "2|password: str\n3|target line"
    assert slice_out["total_lines"] == 3

    # Symlink escaping /workspace must be rejected by realpath check (read AND write!).
    escape_link = workspace / "escape"
    escape_link.symlink_to(outside)
    escape_read = _run_helper(
        *build_read_slice_helper(
            workspace_root=str(workspace),
            path=str(escape_link / "secret.txt"),
            offset=1,
            limit=10,
            max_bytes=4096,
        )
    )
    assert escape_read["ok"] is False
    assert escape_read["error_code"] == SandboxErrorCode.PATH_OUTSIDE_WORKSPACE.value

    escape_write = _run_helper(
        *build_prepare_write_helper(
            workspace_root=str(workspace),
            path=str(escape_link / "pwned.txt"),
        )
    )
    assert escape_write["ok"] is False
    assert escape_write["error_code"] == SandboxErrorCode.PATH_OUTSIDE_WORKSPACE.value

    # Glob skips symlink escaping outside workspace and finds tricky filename safely.
    glob_out = _run_helper(
        *build_glob_helper(
            workspace_root=str(workspace),
            base_path=str(workspace),
            pattern="*.txt",
            max_results=50,
        )
    )
    assert glob_out["ok"] is True
    assert [m["path"] for m in glob_out["matches"]] == [tricky_name]  # type: ignore[index]

    # Grep handles regex safely, ignores outside symlinks, and reports invalid regex cleanly.
    grep_out = _run_helper(
        *build_grep_helper(
            workspace_root=str(workspace),
            target_path=str(workspace),
            pattern="TARGET",
            glob=None,
            case_sensitive=False,
            max_results=50,
        )
    )
    assert grep_out["ok"] is True
    assert len(grep_out["matches"]) == 1  # type: ignore[arg-type]

    bad_regex_out = _run_helper(
        *build_grep_helper(
            workspace_root=str(workspace),
            target_path=str(workspace),
            pattern="[unclosed",
            glob=None,
            case_sensitive=True,
            max_results=50,
        )
    )
    assert bad_regex_out["ok"] is False
    assert bad_regex_out["error_code"] == SandboxErrorCode.INVALID_PATTERN.value


def test_map_sdk_exception_produces_sanitized_domain_errors() -> None:
    timeout_err = map_sdk_exception(SandboxTimeoutException("internal url http://10.0.0.1"))
    assert isinstance(timeout_err, SandboxCommandTimeoutError)
    assert "10.0.0.1" not in timeout_err.safe_message

    ready_err = map_sdk_exception(SandboxReadyTimeoutException("sandbox ready timeout"))
    assert not isinstance(ready_err, SandboxCommandTimeoutError)
    assert ready_err.code is SandboxErrorCode.SANDBOX_UNAVAILABLE

    conn_err = map_sdk_exception(SandboxConnectionException("tcp reset"))
    assert isinstance(conn_err, SandboxError)
    assert conn_err.code is SandboxErrorCode.SANDBOX_UNAVAILABLE
    assert "tcp reset" not in conn_err.safe_message

    api_err = map_sdk_exception(SandboxApiException("server 500", status_code=500))
    assert api_err.code is SandboxErrorCode.SANDBOX_UNAVAILABLE


@pytest.mark.asyncio
async def test_opensandbox_provider_aclose_only_closes_local_transport() -> None:
    provider = OpenSandboxProvider(OpenSandboxConnectionSettings())
    await provider.aclose()
    await provider.aclose()
