"""OpenSandbox Adapter — the sole module permitted to import the opensandbox SDK."""

from __future__ import annotations

import json
import logging
import shlex
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from typing import Literal, NoReturn

import httpx
from backend.app.common.config import OpenSandboxConnectionSettings
from backend.app.sandbox.contracts import (
    SandboxCommandTimeoutError,
    SandboxCreateSpec,
    SandboxError,
    SandboxErrorCode,
    SandboxExecRequest,
    SandboxExecResult,
    SandboxFileMatch,
    SandboxGlobRequest,
    SandboxGlobResult,
    SandboxGoneError,
    SandboxGrepMatch,
    SandboxGrepRequest,
    SandboxGrepResult,
    SandboxHandle,
    SandboxNetworkPolicy,
    SandboxReadSliceRequest,
    SandboxReadSliceResult,
)
from backend.app.sandbox.path_guard import truncate_head_tail
from opensandbox import Sandbox as OpenSandboxClient
from opensandbox import SandboxManager
from opensandbox.config import ConnectionConfig
from opensandbox.exceptions import (
    SandboxApiException,
    SandboxException,
    SandboxReadyTimeoutException,
    SandboxTimeoutException,
    SandboxUnhealthyException,
)
from opensandbox.models.execd import Execution, RunCommandOpts
from opensandbox.models.filesystem import WriteEntry
from opensandbox.models.sandboxes import NetworkPolicy, NetworkRule
from pydantic import BaseModel, ConfigDict, Field, ValidationError

_LOGGER = logging.getLogger(__name__)
_HELPER_TIMEOUT_SECONDS = 30
_MAX_GREP_LINE_CHARS = 500
_MAX_CACHED_CLIENTS = 256

# In-container parameterized helper scripts.
# All untrusted arguments travel in MERA_HELPER_PAYLOAD (env var) rather than shell syntax,
# guaranteeing zero command-injection surface across execd v1.1.0+ (which requires str commands).
_READ_BYTES_SCRIPT = r"""
import base64, json, os, sys
p = json.loads(os.environ["MERA_HELPER_PAYLOAD"])
root = os.path.realpath(p["workspace_root"])
target = os.path.realpath(p["path"])
if target != root and not target.startswith(root + os.sep):
    print(json.dumps({"ok": False, "error_code": "path_outside_workspace"}))
    sys.exit(0)
if not os.path.exists(target):
    print(json.dumps({"ok": False, "error_code": "file_not_found"}))
    sys.exit(0)
if not os.path.isfile(target):
    print(json.dumps({"ok": False, "error_code": "not_a_file"}))
    sys.exit(0)
size = os.path.getsize(target)
if size > p["max_bytes"]:
    print(json.dumps({"ok": False, "error_code": "file_too_large"}))
    sys.exit(0)
with open(target, "rb") as fh:
    data = fh.read(p["max_bytes"] + 1)
if len(data) > p["max_bytes"]:
    print(json.dumps({"ok": False, "error_code": "file_too_large"}))
    sys.exit(0)
print(json.dumps({"ok": True, "data_b64": base64.b64encode(data).decode("ascii")}))
"""

_PREPARE_READ_SCRIPT = r"""
import json, os, sys
p = json.loads(os.environ["MERA_HELPER_PAYLOAD"])
root = os.path.realpath(p["workspace_root"])
target = os.path.realpath(p["path"])
if target != root and not target.startswith(root + os.sep):
    print(json.dumps({"ok": False, "error_code": "path_outside_workspace"}))
    sys.exit(0)
if not os.path.exists(target):
    print(json.dumps({"ok": False, "error_code": "file_not_found"}))
    sys.exit(0)
if not os.path.isfile(target):
    print(json.dumps({"ok": False, "error_code": "not_a_file"}))
    sys.exit(0)
size = os.path.getsize(target)
if size > int(p["max_bytes"]):
    print(json.dumps({"ok": False, "error_code": "file_too_large"}))
    sys.exit(0)
print(json.dumps({"ok": True, "resolved_path": target}))
"""

_PREPARE_WRITE_SCRIPT = r"""
import json, os, sys
p = json.loads(os.environ["MERA_HELPER_PAYLOAD"])
root = os.path.realpath(p["workspace_root"])
raw_target = p["path"]
parent = os.path.dirname(raw_target)
os.makedirs(parent, exist_ok=True)
real_parent = os.path.realpath(parent)
if real_parent != root and not real_parent.startswith(root + os.sep):
    print(json.dumps({"ok": False, "error_code": "path_outside_workspace"}))
    sys.exit(0)
target = os.path.join(real_parent, os.path.basename(raw_target))
if os.path.islink(target) or os.path.exists(target):
    real_target = os.path.realpath(target)
    if real_target != root and not real_target.startswith(root + os.sep):
        print(json.dumps({"ok": False, "error_code": "path_outside_workspace"}))
        sys.exit(0)
    if os.path.isdir(real_target):
        print(json.dumps({"ok": False, "error_code": "not_a_file"}))
        sys.exit(0)
    target = real_target
print(json.dumps({"ok": True, "resolved_path": target}))
"""

_READ_SLICE_SCRIPT = r"""
import json, os, sys
p = json.loads(os.environ["MERA_HELPER_PAYLOAD"])
root = os.path.realpath(p["workspace_root"])
target = os.path.realpath(p["path"])
if target != root and not target.startswith(root + os.sep):
    print(json.dumps({"ok": False, "error_code": "path_outside_workspace"}))
    sys.exit(0)
if not os.path.exists(target):
    print(json.dumps({"ok": False, "error_code": "file_not_found"}))
    sys.exit(0)
if not os.path.isfile(target):
    print(json.dumps({"ok": False, "error_code": "not_a_file"}))
    sys.exit(0)
with open(target, "rb") as fh:
    sample = fh.read(8192)
    if b"\x00" in sample:
        print(json.dumps({"ok": False, "error_code": "binary_file_not_supported"}))
        sys.exit(0)
offset = int(p["offset"])
limit = int(p["limit"])
max_bytes = int(p["max_bytes"])
lines_out = []
used_bytes = 0
total_lines = 0
truncated = False
start_line = 0
end_line = 0
try:
    with open(target, "rb") as fh:
        for idx, raw_line in enumerate(fh, start=1):
            if b"\x00" in raw_line:
                print(json.dumps({"ok": False, "error_code": "binary_file_not_supported"}))
                sys.exit(0)
            decoded = raw_line.decode("utf-8").rstrip("\r\n")
            total_lines = idx
            if idx < offset:
                continue
            if idx >= offset + limit:
                truncated = True
                continue
            entry = f"{idx}|{decoded}"
            piece = entry if not lines_out else "\n" + entry
            piece_len = len(piece.encode("utf-8"))
            if used_bytes + piece_len > max_bytes:
                truncated = True
                continue
            if not lines_out:
                start_line = idx
            lines_out.append(entry)
            used_bytes += piece_len
            end_line = idx
except UnicodeDecodeError:
    print(json.dumps({"ok": False, "error_code": "binary_file_not_supported"}))
    sys.exit(0)
rel = os.path.relpath(target, root).replace(os.sep, "/")
print(json.dumps({
    "ok": True,
    "path": rel,
    "content": "\n".join(lines_out),
    "start_line": start_line,
    "end_line": end_line,
    "total_lines": total_lines,
    "truncated": truncated,
}))
"""

_GLOB_SCRIPT = r"""
import fnmatch, json, os, sys
p = json.loads(os.environ["MERA_HELPER_PAYLOAD"])
root = os.path.realpath(p["workspace_root"])
base = os.path.realpath(p["base_path"])
if base != root and not base.startswith(root + os.sep):
    print(json.dumps({"ok": False, "error_code": "path_outside_workspace"}))
    sys.exit(0)
if not os.path.exists(base):
    print(json.dumps({"ok": False, "error_code": "file_not_found"}))
    sys.exit(0)
if not os.path.isdir(base):
    print(json.dumps({"ok": False, "error_code": "not_a_directory"}))
    sys.exit(0)
pattern = p["pattern"]
max_results = int(p["max_results"])
matches = []
for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
    dirnames.sort()
    filenames.sort()
    for name in filenames:
        full = os.path.join(dirpath, name)
        if os.path.islink(full):
            real_full = os.path.realpath(full)
            if real_full != root and not real_full.startswith(root + os.sep):
                continue
        rel_base = os.path.relpath(full, base).replace(os.sep, "/")
        matched = (
            fnmatch.fnmatchcase(rel_base, pattern)
            or (pattern.startswith("**/") and fnmatch.fnmatchcase(rel_base, pattern[3:]))
            or ("/" not in pattern and fnmatch.fnmatchcase(name, pattern))
        )
        if matched:
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            rel_root = os.path.relpath(full, root).replace(os.sep, "/")
            matches.append({"path": rel_root, "entry_type": "file", "size_bytes": size})
base_rel = "." if base == root else os.path.relpath(base, root).replace(os.sep, "/")
print(json.dumps({
    "ok": True,
    "base_path": base_rel,
    "matches": matches[:max_results],
    "total_matches": len(matches),
    "truncated": len(matches) > max_results,
}))
"""

_GREP_SCRIPT = r"""
import fnmatch, json, os, re, sys
p = json.loads(os.environ["MERA_HELPER_PAYLOAD"])
root = os.path.realpath(p["workspace_root"])
target = os.path.realpath(p["target_path"])
if target != root and not target.startswith(root + os.sep):
    print(json.dumps({"ok": False, "error_code": "path_outside_workspace"}))
    sys.exit(0)
if not os.path.exists(target):
    print(json.dumps({"ok": False, "error_code": "file_not_found"}))
    sys.exit(0)
flags = 0 if p["case_sensitive"] else re.IGNORECASE
try:
    regex = re.compile(p["pattern"], flags)
except re.error:
    print(json.dumps({"ok": False, "error_code": "invalid_pattern"}))
    sys.exit(0)
glob_pat = p["glob"]
max_results = int(p["max_results"])
max_line_chars = int(p["max_line_chars"])
candidates = []
if os.path.isfile(target):
    candidates.append(target)
else:
    for dirpath, dirnames, filenames in os.walk(target, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for name in filenames:
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                real_full = os.path.realpath(full)
                if real_full != root and not real_full.startswith(root + os.sep):
                    continue
            candidates.append(full)
matches = []
total = 0
for full in candidates:
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    if glob_pat is not None:
        base_name = os.path.basename(rel)
        if not (
            fnmatch.fnmatchcase(rel, glob_pat)
            or (glob_pat.startswith("**/") and fnmatch.fnmatchcase(rel, glob_pat[3:]))
            or ("/" not in glob_pat and fnmatch.fnmatchcase(base_name, glob_pat))
        ):
            continue
    try:
        with open(full, "rb") as fh:
            head = fh.read(4096)
            if b"\x00" in head:
                continue
            fh.seek(0)
            for idx, raw_line in enumerate(fh, start=1):
                if b"\x00" in raw_line:
                    break
                try:
                    line = raw_line.decode("utf-8").rstrip("\r\n")
                except UnicodeDecodeError:
                    break
                if regex.search(line):
                    total += 1
                    if len(matches) < max_results:
                        matches.append({
                            "path": rel,
                            "line_number": idx,
                            "line": line[:max_line_chars],
                        })
    except OSError:
        continue
print(json.dumps({
    "ok": True,
    "matches": matches,
    "total_matches": total,
    "truncated": total > max_results,
}))
"""


class _HelperBaseResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ok: bool
    error_code: str | None = None


class _ReadBytesResponse(_HelperBaseResponse):
    data_b64: str | None = None


class _PrepareWriteResponse(_HelperBaseResponse):
    resolved_path: str | None = None


class _ReadSliceResponse(_HelperBaseResponse):
    path: str = ""
    content: str = ""
    start_line: int = 0
    end_line: int = 0
    total_lines: int = 0
    truncated: bool = False


class _GlobMatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    entry_type: Literal["file", "directory"]
    size_bytes: int = Field(ge=0)


class _GlobResponse(_HelperBaseResponse):
    base_path: str = "."
    matches: tuple[_GlobMatchItem, ...] = ()
    total_matches: int = 0
    truncated: bool = False


class _GrepMatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    line_number: int = Field(ge=1)
    line: str


class _GrepResponse(_HelperBaseResponse):
    matches: tuple[_GrepMatchItem, ...] = ()
    total_matches: int = 0
    truncated: bool = False


def build_network_policy(policy: SandboxNetworkPolicy) -> NetworkPolicy | None:
    """Translate provider-neutral SandboxNetworkPolicy to OpenSandbox NetworkPolicy."""
    if policy.egress_mode == "allow_public":
        return None
    if policy.egress_mode == "deny_all":
        return NetworkPolicy(default_action="deny", egress=[])
    rules = [
        NetworkRule(action="allow", target=domain)
        for domain in policy.allowed_domains
    ]
    return NetworkPolicy(default_action="deny", egress=rules)


def build_read_bytes_helper(
    *, workspace_root: str, path: str, max_bytes: int
) -> tuple[str, str]:
    payload = json.dumps(
        {"workspace_root": workspace_root, "path": path, "max_bytes": max_bytes},
        separators=(",", ":"),
    )
    return _READ_BYTES_SCRIPT, payload


def build_prepare_read_helper(
    *, workspace_root: str, path: str, max_bytes: int
) -> tuple[str, str]:
    payload = json.dumps(
        {"workspace_root": workspace_root, "path": path, "max_bytes": max_bytes},
        separators=(",", ":"),
    )
    return _PREPARE_READ_SCRIPT, payload


def build_prepare_write_helper(*, workspace_root: str, path: str) -> tuple[str, str]:
    payload = json.dumps(
        {"workspace_root": workspace_root, "path": path},
        separators=(",", ":"),
    )
    return _PREPARE_WRITE_SCRIPT, payload


def build_read_slice_helper(
    *,
    workspace_root: str,
    path: str,
    offset: int,
    limit: int,
    max_bytes: int,
) -> tuple[str, str]:
    payload = json.dumps(
        {
            "workspace_root": workspace_root,
            "path": path,
            "offset": offset,
            "limit": limit,
            "max_bytes": max_bytes,
        },
        separators=(",", ":"),
    )
    return _READ_SLICE_SCRIPT, payload


def build_glob_helper(
    *,
    workspace_root: str,
    base_path: str,
    pattern: str,
    max_results: int,
) -> tuple[str, str]:
    payload = json.dumps(
        {
            "workspace_root": workspace_root,
            "base_path": base_path,
            "pattern": pattern,
            "max_results": max_results,
        },
        separators=(",", ":"),
    )
    return _GLOB_SCRIPT, payload


def build_grep_helper(
    *,
    workspace_root: str,
    target_path: str,
    pattern: str,
    glob: str | None,
    case_sensitive: bool,
    max_results: int,
) -> tuple[str, str]:
    payload = json.dumps(
        {
            "workspace_root": workspace_root,
            "target_path": target_path,
            "pattern": pattern,
            "glob": glob,
            "case_sensitive": case_sensitive,
            "max_results": max_results,
            "max_line_chars": _MAX_GREP_LINE_CHARS,
        },
        separators=(",", ":"),
    )
    return _GREP_SCRIPT, payload


def map_sdk_exception(exc: Exception) -> SandboxError:
    """Convert any opensandbox exception into a sanitized domain SandboxError."""
    if isinstance(exc, SandboxError):
        return exc
    if isinstance(exc, SandboxReadyTimeoutException):
        return SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
    if isinstance(exc, (SandboxTimeoutException, TimeoutError)):
        return SandboxCommandTimeoutError()
    return SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)


def _is_not_found_sdk_error(exc: Exception) -> bool:
    if isinstance(exc, SandboxUnhealthyException):
        return True
    return isinstance(exc, SandboxApiException) and exc.status_code == 404


def _collect_logs(execution: Execution) -> tuple[str, str]:
    stdout = "".join(msg.text for msg in execution.logs.stdout)
    stderr = "".join(msg.text for msg in execution.logs.stderr)
    return stdout, stderr


def _extract_exit_code(execution: Execution) -> int:
    if execution.exit_code is not None:
        return execution.exit_code
    if execution.error is not None and execution.error.exit_code is not None:
        return execution.error.exit_code
    return 0 if execution.error is None else 1


def _raise_helper_error(code_str: str | None) -> SandboxError:
    if code_str is not None:
        try:
            return SandboxError(SandboxErrorCode(code_str))
        except ValueError:
            pass
    return SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)


class OpenSandboxProvider:
    """Async SandboxProvider backed by the official opensandbox Python SDK."""

    def __init__(self, settings: OpenSandboxConnectionSettings) -> None:
        self._settings = settings
        self._transport = httpx.AsyncHTTPTransport(
            limits=httpx.Limits(
                max_connections=64,
                max_keepalive_connections=32,
                keepalive_expiry=30.0,
            )
        )
        self._client_cache: OrderedDict[str, OpenSandboxClient] = OrderedDict()
        self._closed = False

    @property
    def provider_name(self) -> str:
        return "opensandbox"

    def _connection_config(self) -> ConnectionConfig:
        api_key = (
            self._settings.api_key.get_secret_value()
            if self._settings.api_key is not None
            else None
        )
        return ConnectionConfig(
            domain=self._settings.domain,
            protocol=self._settings.protocol,
            api_key=api_key,
            request_timeout=timedelta(seconds=self._settings.request_timeout_seconds),
            transport=self._transport,
            use_server_proxy=self._settings.use_server_proxy,
        )

    async def create(self, spec: SandboxCreateSpec) -> SandboxHandle:
        try:
            client = await OpenSandboxClient.create(
                image=spec.image,
                entrypoint=["/bin/sh", "-c", "trap 'exit 0' TERM INT; while true; do sleep 3600; done"],
                timeout=timedelta(seconds=spec.ttl_seconds),
                ready_timeout=timedelta(seconds=spec.ready_timeout_seconds),
                env=dict(spec.env),
                metadata=dict(spec.metadata),
                resource={"cpu": spec.cpu, "memory": spec.memory},
                network_policy=build_network_policy(spec.network_policy),
                connection_config=self._connection_config(),
            )
        except SandboxException as exc:
            _LOGGER.warning(
                "OpenSandbox create failed (exception_type=%s)", type(exc).__name__
            )
            raise map_sdk_exception(exc) from exc

        try:
            await client.commands.run(
                f"mkdir -p {shlex.quote(spec.workspace_root)}",
                opts=RunCommandOpts(timeout=timedelta(seconds=_HELPER_TIMEOUT_SECONDS)),
            )
            sandbox_id = client.id
        except SandboxException as exc:
            try:
                await client.kill()
            except Exception:
                _LOGGER.warning("Failed to kill partially initialized OpenSandbox")
            await client.close()
            raise map_sdk_exception(exc) from exc

        self._cache_client(sandbox_id, client)
        return SandboxHandle(
            provider=self.provider_name,
            external_sandbox_id=sandbox_id,
            workspace_root=spec.workspace_root,
        )

    async def connect(
        self,
        external_sandbox_id: str,
        *,
        workspace_root: str = "/workspace",
    ) -> SandboxHandle | None:
        if self._get_cached_client(external_sandbox_id) is None:
            client = await self._probe_connect_uncached(external_sandbox_id)
            if client is None:
                return None
        return SandboxHandle(
            provider=self.provider_name,
            external_sandbox_id=external_sandbox_id,
            workspace_root=workspace_root,
        )

    async def renew(self, handle: SandboxHandle, ttl_seconds: int) -> datetime:
        cached = self._get_cached_client(handle.external_sandbox_id)
        if cached is not None:
            try:
                response = await cached.renew(timedelta(seconds=ttl_seconds))
            except SandboxException as exc:
                if _is_not_found_sdk_error(exc):
                    self._evict_cached_client(handle.external_sandbox_id)
                raise map_sdk_exception(exc) from exc
        else:
            manager = await SandboxManager.create(connection_config=self._connection_config())
            try:
                response = await manager.renew_sandbox(
                    handle.external_sandbox_id, timedelta(seconds=ttl_seconds)
                )
            except SandboxException as exc:
                raise map_sdk_exception(exc) from exc
            finally:
                await manager.close()

        expires_at = response.expires_at
        if expires_at.tzinfo is None:
            return expires_at.replace(tzinfo=UTC)
        return expires_at

    async def destroy(self, external_sandbox_id: str) -> None:
        self._evict_cached_client(external_sandbox_id)
        manager = await SandboxManager.create(connection_config=self._connection_config())
        try:
            await manager.kill_sandbox(external_sandbox_id)
        except Exception as exc:
            if _is_not_found_sdk_error(exc):
                return
            raise map_sdk_exception(exc) from exc
        finally:
            await manager.close()

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._client_cache.clear()
        await self._transport.aclose()

    async def exec_command(
        self,
        handle: SandboxHandle,
        request: SandboxExecRequest,
    ) -> SandboxExecResult:
        started = time.monotonic()
        client, from_cache = await self._acquire_client(handle.external_sandbox_id)
        try:
            execution = await client.commands.run(
                f"exec </dev/null\n{request.command}",
                opts=RunCommandOpts(
                    working_directory=request.cwd,
                    timeout=timedelta(seconds=request.timeout_seconds),
                    envs={"TERM": "dumb", "CI": "true"},
                ),
            )
        except SandboxTimeoutException as exc:
            duration_ms = int((time.monotonic() - started) * 1000)
            raise SandboxCommandTimeoutError(duration_ms=duration_ms) from exc
        except SandboxException as exc:
            await self._handle_operation_error(
                handle.external_sandbox_id,
                exc,
                from_cache=from_cache,
            )

        duration_ms = (
            execution.complete.execution_time_in_millis
            if execution.complete is not None
            else int((time.monotonic() - started) * 1000)
        )
        raw_stdout, raw_stderr = _collect_logs(execution)
        stdout, out_trunc = truncate_head_tail(raw_stdout, max_bytes=request.max_output_bytes)
        stderr, err_trunc = truncate_head_tail(raw_stderr, max_bytes=request.max_output_bytes)
        return SandboxExecResult(
            exit_code=_extract_exit_code(execution),
            stdout=stdout,
            stderr=stderr,
            truncated=out_trunc or err_trunc,
            duration_ms=max(0, duration_ms),
            cwd=request.cwd,
        )

    async def read_file_bytes(
        self,
        handle: SandboxHandle,
        path: str,
        *,
        max_bytes: int,
    ) -> bytes:
        script, payload = build_prepare_read_helper(
            workspace_root=handle.workspace_root,
            path=path,
            max_bytes=max_bytes,
        )
        client, from_cache = await self._acquire_client(handle.external_sandbox_id)
        try:
            parsed = await self._run_helper_json_with_client(
                client,
                workspace_root=handle.workspace_root,
                script=script,
                payload=payload,
                response_cls=_PrepareWriteResponse,
            )
            if not parsed.ok or parsed.resolved_path is None:
                raise _raise_helper_error(parsed.error_code)
            raw = await client.files.read_bytes(
                parsed.resolved_path,
                offset=0,
                limit=max_bytes + 1,
            )
        except SandboxException as exc:
            await self._handle_operation_error(
                handle.external_sandbox_id,
                exc,
                from_cache=from_cache,
            )
        if len(raw) > max_bytes:
            raise SandboxError(SandboxErrorCode.FILE_TOO_LARGE)
        return raw

    async def write_file_bytes(
        self,
        handle: SandboxHandle,
        path: str,
        content: bytes,
    ) -> None:
        script, payload = build_prepare_write_helper(
            workspace_root=handle.workspace_root,
            path=path,
        )
        client, from_cache = await self._acquire_client(handle.external_sandbox_id)
        try:
            parsed = await self._run_helper_json_with_client(
                client,
                workspace_root=handle.workspace_root,
                script=script,
                payload=payload,
                response_cls=_PrepareWriteResponse,
            )
            if not parsed.ok or parsed.resolved_path is None:
                raise _raise_helper_error(parsed.error_code)
            await client.files.write_files(
                [WriteEntry(path=parsed.resolved_path, data=content)]
            )
        except SandboxException as exc:
            await self._handle_operation_error(
                handle.external_sandbox_id,
                exc,
                from_cache=from_cache,
            )

    async def read_text_slice(
        self,
        handle: SandboxHandle,
        request: SandboxReadSliceRequest,
    ) -> SandboxReadSliceResult:
        script, payload = build_read_slice_helper(
            workspace_root=request.workspace_root,
            path=request.path,
            offset=request.offset,
            limit=request.limit,
            max_bytes=request.max_bytes,
        )
        parsed = await self._run_helper_json(handle, script, payload, _ReadSliceResponse)
        if not parsed.ok:
            raise _raise_helper_error(parsed.error_code)
        return SandboxReadSliceResult(
            path=parsed.path,
            content=parsed.content,
            start_line=parsed.start_line,
            end_line=parsed.end_line,
            total_lines=parsed.total_lines,
            truncated=parsed.truncated,
        )

    async def glob_files(
        self,
        handle: SandboxHandle,
        request: SandboxGlobRequest,
    ) -> SandboxGlobResult:
        script, payload = build_glob_helper(
            workspace_root=request.workspace_root,
            base_path=request.base_path,
            pattern=request.pattern,
            max_results=request.max_results,
        )
        parsed = await self._run_helper_json(handle, script, payload, _GlobResponse)
        if not parsed.ok:
            raise _raise_helper_error(parsed.error_code)
        return SandboxGlobResult(
            base_path=parsed.base_path,
            matches=tuple(
                SandboxFileMatch(
                    path=item.path,
                    entry_type=item.entry_type,
                    size_bytes=item.size_bytes,
                )
                for item in parsed.matches
            ),
            total_matches=parsed.total_matches,
            truncated=parsed.truncated,
        )

    async def grep_files(
        self,
        handle: SandboxHandle,
        request: SandboxGrepRequest,
    ) -> SandboxGrepResult:
        script, payload = build_grep_helper(
            workspace_root=request.workspace_root,
            target_path=request.target_path,
            pattern=request.pattern,
            glob=request.glob,
            case_sensitive=request.case_sensitive,
            max_results=request.max_results,
        )
        parsed = await self._run_helper_json(handle, script, payload, _GrepResponse)
        if not parsed.ok:
            raise _raise_helper_error(parsed.error_code)
        return SandboxGrepResult(
            matches=tuple(
                SandboxGrepMatch(
                    path=item.path,
                    line_number=item.line_number,
                    line=item.line,
                )
                for item in parsed.matches
            ),
            total_matches=parsed.total_matches,
            truncated=parsed.truncated,
        )

    def _get_cached_client(self, external_sandbox_id: str) -> OpenSandboxClient | None:
        client = self._client_cache.get(external_sandbox_id)
        if client is not None:
            self._client_cache.move_to_end(external_sandbox_id)
        return client

    def _cache_client(self, external_sandbox_id: str, client: OpenSandboxClient) -> None:
        self._client_cache[external_sandbox_id] = client
        self._client_cache.move_to_end(external_sandbox_id)
        while len(self._client_cache) > _MAX_CACHED_CLIENTS:
            self._client_cache.popitem(last=False)

    def _evict_cached_client(self, external_sandbox_id: str) -> None:
        self._client_cache.pop(external_sandbox_id, None)

    async def _probe_connect_uncached(
        self, external_sandbox_id: str
    ) -> OpenSandboxClient | None:
        try:
            client = await OpenSandboxClient.connect(
                external_sandbox_id,
                connection_config=self._connection_config(),
                connect_timeout=timedelta(seconds=self._settings.request_timeout_seconds),
            )
        except Exception as exc:
            if _is_not_found_sdk_error(exc):
                return None
            _LOGGER.warning(
                "OpenSandbox connect failed (exception_type=%s)", type(exc).__name__
            )
            raise map_sdk_exception(exc) from exc
        self._cache_client(external_sandbox_id, client)
        return client

    async def _acquire_client(
        self, external_sandbox_id: str
    ) -> tuple[OpenSandboxClient, bool]:
        cached = self._get_cached_client(external_sandbox_id)
        if cached is not None:
            return cached, True
        client = await self._probe_connect_uncached(external_sandbox_id)
        if client is None:
            raise SandboxGoneError()
        return client, False

    async def _handle_operation_error(
        self,
        external_sandbox_id: str,
        exc: SandboxException,
        *,
        from_cache: bool,
    ) -> NoReturn:
        if isinstance(exc, SandboxTimeoutException):
            raise map_sdk_exception(exc) from exc
        self._evict_cached_client(external_sandbox_id)
        if _is_not_found_sdk_error(exc):
            raise SandboxGoneError() from exc
        if from_cache:
            probe = await self._probe_connect_uncached(external_sandbox_id)
            if probe is None:
                raise SandboxGoneError() from exc
        raise map_sdk_exception(exc) from exc

    async def _run_helper_json[ResponseT: _HelperBaseResponse](
        self,
        handle: SandboxHandle,
        script: str,
        payload: str,
        response_cls: type[ResponseT],
    ) -> ResponseT:
        client, from_cache = await self._acquire_client(handle.external_sandbox_id)
        try:
            return await self._run_helper_json_with_client(
                client,
                workspace_root=handle.workspace_root,
                script=script,
                payload=payload,
                response_cls=response_cls,
            )
        except SandboxException as exc:
            await self._handle_operation_error(
                handle.external_sandbox_id,
                exc,
                from_cache=from_cache,
            )

    async def _run_helper_json_with_client[ResponseT: _HelperBaseResponse](
        self,
        client: OpenSandboxClient,
        *,
        workspace_root: str,
        script: str,
        payload: str,
        response_cls: type[ResponseT],
    ) -> ResponseT:
        command = f"python3 -c {shlex.quote(script)}"
        execution = await client.commands.run(
            command,
            opts=RunCommandOpts(
                working_directory=workspace_root,
                timeout=timedelta(seconds=_HELPER_TIMEOUT_SECONDS),
                envs={"MERA_HELPER_PAYLOAD": payload},
            ),
        )

        stdout, _ = _collect_logs(execution)
        if _extract_exit_code(execution) != 0 or not stdout.strip():
            raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
        try:
            return response_cls.model_validate_json(stdout)
        except ValidationError as exc:
            raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE) from exc
