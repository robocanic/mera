"""OpenSandbox Adapter — the sole module permitted to import the opensandbox SDK."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shlex
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from typing import NoReturn

import httpx
from backend.app.common.config import OpenSandboxConnectionSettings
from backend.app.sandbox._container_helpers import (
    build_glob_helper,
    build_grep_helper,
    build_prepare_read_helper,
    build_prepare_write_helper,
    build_read_slice_helper,
)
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
from pydantic import BaseModel, ConfigDict, ValidationError

_LOGGER = logging.getLogger(__name__)
_HELPER_TIMEOUT_SECONDS = 30
_MAX_CACHED_CLIENTS = 256


class _HelperBaseResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ok: bool
    error_code: str | None = None


class _PreparedPathResponse(_HelperBaseResponse):
    resolved_path: str | None = None
    size_bytes: int | None = None


class _ReadSliceResponse(_HelperBaseResponse):
    path: str = ""
    content: str = ""
    start_line: int = 0
    end_line: int = 0
    total_lines: int = 0
    truncated: bool = False


class _GlobResponse(_HelperBaseResponse):
    base_path: str = "."
    matches: tuple[SandboxFileMatch, ...] = ()
    total_matches: int = 0
    truncated: bool = False


class _GrepResponse(_HelperBaseResponse):
    matches: tuple[SandboxGrepMatch, ...] = ()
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
        except BaseException as exc:
            try:
                async with asyncio.timeout(5.0):
                    await client.kill()
            except Exception:
                _LOGGER.warning("Failed to kill partially initialized OpenSandbox")
            with contextlib.suppress(Exception):
                async with asyncio.timeout(5.0):
                    await client.close()
            if isinstance(exc, SandboxException):
                raise map_sdk_exception(exc) from exc
            raise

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
                response_cls=_PreparedPathResponse,
            )
            if not parsed.ok or parsed.resolved_path is None:
                raise _raise_helper_error(parsed.error_code)
            if parsed.size_bytes == 0:
                return b""
            # OpenSandbox `offset`/`limit` are 1-based line numbers for text slicing;
            # use HTTP byte `range_header` for binary-safe byte-bounded reads.
            try:
                raw = await client.files.read_bytes(
                    parsed.resolved_path,
                    range_header=f"bytes=0-{max_bytes}",
                )
            except SandboxApiException as exc:
                if exc.status_code == 416:
                    # RFC 9110: bytes=0-N is unsatisfiable only if the file shrank to 0 bytes.
                    return b""
                raise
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
                response_cls=_PreparedPathResponse,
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
            matches=parsed.matches,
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
            matches=parsed.matches,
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
