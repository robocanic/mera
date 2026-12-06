"""Deterministic in-memory SandboxProvider test double."""

from __future__ import annotations

import asyncio
import fnmatch
import posixpath
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from backend.app.sandbox.contracts import (
    SandboxCreateSpec,
    SandboxError,
    SandboxErrorCode,
    SandboxExecRequest,
    SandboxExecResult,
    SandboxFileMatch,
    SandboxGlobRequest,
    SandboxGlobResult,
    SandboxGrepMatch,
    SandboxGrepRequest,
    SandboxGrepResult,
    SandboxHandle,
    SandboxReadSliceRequest,
    SandboxReadSliceResult,
)
from backend.app.sandbox.path_guard import (
    resolve_workspace_path,
    to_workspace_relative,
    truncate_head_tail,
)

type FakeExecHandler = Callable[
    ["FakeSandboxInstance", SandboxExecRequest],
    Awaitable[SandboxExecResult] | SandboxExecResult,
]


@dataclass
class FakeSandboxInstance:
    """In-memory state of one simulated remote sandbox."""

    external_sandbox_id: str
    workspace_root: str
    files: dict[str, bytes] = field(default_factory=dict)
    symlinks: dict[str, str] = field(default_factory=dict)
    expires_at: datetime = field(default_factory=lambda: datetime.now(UTC) + timedelta(minutes=30))

    def resolve_safe_path(self, raw_path: str) -> str:
        resolved = resolve_workspace_path(raw_path, workspace_root=self.workspace_root)
        # Check simulated symlinks along the path or target itself.
        for link_path, target in self.symlinks.items():
            if resolved == link_path or resolved.startswith(f"{link_path}/"):
                suffix = resolved[len(link_path) :]
                real_target = (
                    posixpath.normpath(target + suffix)
                    if target.startswith("/")
                    else posixpath.normpath(
                        posixpath.join(posixpath.dirname(link_path), target) + suffix
                    )
                )
                if real_target != self.workspace_root and not real_target.startswith(
                    f"{self.workspace_root}/"
                ):
                    raise SandboxError(SandboxErrorCode.PATH_OUTSIDE_WORKSPACE)
                return real_target
        return resolved


class FakeSandboxProvider:
    """In-memory SandboxProvider with concurrency, failure, and timeout hooks."""

    def __init__(
        self,
        *,
        provider_name: str = "opensandbox",
        exec_handler: FakeExecHandler | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._provider_name = provider_name
        self._exec_handler = exec_handler
        self._clock = clock or (lambda: datetime.now(UTC))
        self._next_id = 1
        self.live_sandboxes: dict[str, FakeSandboxInstance] = {}
        self.created_specs: list[SandboxCreateSpec] = []
        self.connected_ids: list[str] = []
        self.renewed_ids: list[str] = []
        self.destroyed_ids: list[str] = []
        self.aclose_count = 0

        # Failure and synchronization hooks for concurrency tests
        self.create_started_event: asyncio.Event | None = None
        self.create_release_event: asyncio.Event | None = None
        self.fail_create_error: SandboxError | None = None
        self.fail_destroy_ids: set[str] = set()

    @property
    def provider_name(self) -> str:
        return self._provider_name

    async def create(self, spec: SandboxCreateSpec) -> SandboxHandle:
        self.created_specs.append(spec)
        if self.create_started_event is not None:
            self.create_started_event.set()
        if self.create_release_event is not None:
            await self.create_release_event.wait()
        if self.fail_create_error is not None:
            raise self.fail_create_error

        external_id = f"fake-sbx-{self._next_id}"
        self._next_id += 1
        instance = FakeSandboxInstance(
            external_sandbox_id=external_id,
            workspace_root=spec.workspace_root,
            expires_at=self._clock() + timedelta(seconds=spec.ttl_seconds),
        )
        self.live_sandboxes[external_id] = instance
        return SandboxHandle(
            provider=self._provider_name,
            external_sandbox_id=external_id,
            workspace_root=spec.workspace_root,
        )

    async def connect(
        self,
        external_sandbox_id: str,
        *,
        workspace_root: str = "/workspace",
    ) -> SandboxHandle | None:
        self.connected_ids.append(external_sandbox_id)
        instance = self.live_sandboxes.get(external_sandbox_id)
        if instance is None:
            return None
        return SandboxHandle(
            provider=self._provider_name,
            external_sandbox_id=external_sandbox_id,
            workspace_root=workspace_root,
        )

    async def renew(self, handle: SandboxHandle, ttl_seconds: int) -> datetime:
        instance = self._require_live(handle)
        self.renewed_ids.append(handle.external_sandbox_id)
        new_expiry = self._clock() + timedelta(seconds=ttl_seconds)
        instance.expires_at = new_expiry
        return new_expiry

    async def destroy(self, external_sandbox_id: str) -> None:
        if external_sandbox_id in self.fail_destroy_ids:
            raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
        self.destroyed_ids.append(external_sandbox_id)
        self.live_sandboxes.pop(external_sandbox_id, None)

    async def aclose(self) -> None:
        self.aclose_count += 1

    async def exec_command(
        self,
        handle: SandboxHandle,
        request: SandboxExecRequest,
    ) -> SandboxExecResult:
        instance = self._require_live(handle)
        cwd = instance.resolve_safe_path(request.cwd)
        if self._exec_handler is not None:
            outcome = self._exec_handler(instance, request)
            if isinstance(outcome, SandboxExecResult):
                result = outcome
            else:
                result = await outcome
        else:
            result = SandboxExecResult(
                exit_code=0,
                stdout=f"executed: {request.command}\n",
                stderr="",
                truncated=False,
                duration_ms=5,
                cwd=cwd,
            )
        stdout, stdout_trunc = truncate_head_tail(result.stdout, max_bytes=request.max_output_bytes)
        stderr, stderr_trunc = truncate_head_tail(result.stderr, max_bytes=request.max_output_bytes)
        return SandboxExecResult(
            exit_code=result.exit_code,
            stdout=stdout,
            stderr=stderr,
            truncated=result.truncated or stdout_trunc or stderr_trunc,
            duration_ms=result.duration_ms,
            cwd=result.cwd,
        )

    async def read_file_bytes(
        self,
        handle: SandboxHandle,
        path: str,
        *,
        max_bytes: int,
    ) -> bytes:
        instance = self._require_live(handle)
        resolved = instance.resolve_safe_path(path)
        if self._is_directory(instance, resolved):
            raise SandboxError(SandboxErrorCode.NOT_A_FILE)
        data = instance.files.get(resolved)
        if data is None:
            raise SandboxError(SandboxErrorCode.FILE_NOT_FOUND)
        if len(data) > max_bytes:
            raise SandboxError(SandboxErrorCode.FILE_TOO_LARGE)
        return data

    async def write_file_bytes(
        self,
        handle: SandboxHandle,
        path: str,
        content: bytes,
    ) -> None:
        instance = self._require_live(handle)
        resolved = instance.resolve_safe_path(path)
        if resolved == instance.workspace_root or self._is_directory(instance, resolved):
            raise SandboxError(SandboxErrorCode.NOT_A_FILE)
        instance.files[resolved] = content

    async def read_text_slice(
        self,
        handle: SandboxHandle,
        request: SandboxReadSliceRequest,
    ) -> SandboxReadSliceResult:
        instance = self._require_live(handle)
        resolved = instance.resolve_safe_path(request.path)
        if self._is_directory(instance, resolved):
            raise SandboxError(SandboxErrorCode.NOT_A_FILE)
        data = instance.files.get(resolved)
        if data is None:
            raise SandboxError(SandboxErrorCode.FILE_NOT_FOUND)
        if b"\x00" in data:
            raise SandboxError(SandboxErrorCode.BINARY_FILE_NOT_SUPPORTED)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SandboxError(SandboxErrorCode.BINARY_FILE_NOT_SUPPORTED) from exc

        lines = text.splitlines()
        total_lines = len(lines)
        if total_lines == 0 or request.offset > total_lines:
            return SandboxReadSliceResult(
                path=to_workspace_relative(resolved, workspace_root=instance.workspace_root),
                content="",
                start_line=0,
                end_line=0,
                total_lines=total_lines,
                truncated=False,
            )

        start_idx = request.offset - 1
        end_idx = min(total_lines, start_idx + request.limit)
        formatted_lines: list[str] = []
        used_bytes = 0
        truncated = end_idx < total_lines
        actual_end = start_idx

        for idx in range(start_idx, end_idx):
            entry = f"{idx + 1}|{lines[idx]}"
            piece = entry if not formatted_lines else f"\n{entry}"
            piece_bytes = len(piece.encode("utf-8"))
            if used_bytes + piece_bytes > request.max_bytes:
                truncated = True
                break
            formatted_lines.append(entry)
            used_bytes += piece_bytes
            actual_end = idx + 1

        return SandboxReadSliceResult(
            path=to_workspace_relative(resolved, workspace_root=instance.workspace_root),
            content="\n".join(formatted_lines),
            start_line=request.offset if formatted_lines else 0,
            end_line=actual_end if formatted_lines else 0,
            total_lines=total_lines,
            truncated=truncated,
        )

    async def glob_files(
        self,
        handle: SandboxHandle,
        request: SandboxGlobRequest,
    ) -> SandboxGlobResult:
        instance = self._require_live(handle)
        base = instance.resolve_safe_path(request.base_path)
        if base in instance.files:
            raise SandboxError(SandboxErrorCode.NOT_A_DIRECTORY)
        if base != instance.workspace_root and not self._is_directory(instance, base):
            raise SandboxError(SandboxErrorCode.FILE_NOT_FOUND)
        if "\x00" in request.pattern:
            raise SandboxError(SandboxErrorCode.INVALID_PATTERN)

        matches: list[SandboxFileMatch] = []
        prefix = f"{base}/"
        for file_path in sorted(instance.files.keys()):
            if not file_path.startswith(prefix):
                continue
            rel_to_base = file_path[len(prefix) :]
            if _match_glob(rel_to_base, request.pattern):
                matches.append(
                    SandboxFileMatch(
                        path=to_workspace_relative(
                            file_path, workspace_root=instance.workspace_root
                        ),
                        entry_type="file",
                        size_bytes=len(instance.files[file_path]),
                    )
                )

        truncated = len(matches) > request.max_results
        limited = tuple(matches[: request.max_results])
        return SandboxGlobResult(
            base_path=to_workspace_relative(base, workspace_root=instance.workspace_root),
            matches=limited,
            total_matches=len(matches),
            truncated=truncated,
        )

    async def grep_files(
        self,
        handle: SandboxHandle,
        request: SandboxGrepRequest,
    ) -> SandboxGrepResult:
        instance = self._require_live(handle)
        target = instance.resolve_safe_path(request.target_path)
        flags = 0 if request.case_sensitive else re.IGNORECASE
        try:
            regex = re.compile(request.pattern, flags)
        except re.error as exc:
            raise SandboxError(SandboxErrorCode.INVALID_PATTERN) from exc

        candidates: list[str]
        if target in instance.files:
            candidates = [target]
        elif target == instance.workspace_root or self._is_directory(instance, target):
            prefix = f"{target}/"
            candidates = [p for p in sorted(instance.files.keys()) if p.startswith(prefix)]
        else:
            raise SandboxError(SandboxErrorCode.FILE_NOT_FOUND)

        matches: list[SandboxGrepMatch] = []
        total = 0
        for file_path in candidates:
            rel_path = to_workspace_relative(file_path, workspace_root=instance.workspace_root)
            if request.glob is not None and not _match_glob(rel_path, request.glob):
                continue
            raw = instance.files[file_path]
            if b"\x00" in raw:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for line_no, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    total += 1
                    if len(matches) < request.max_results:
                        matches.append(
                            SandboxGrepMatch(
                                path=rel_path,
                                line_number=line_no,
                                line=line[:500],
                            )
                        )

        return SandboxGrepResult(
            matches=tuple(matches),
            total_matches=total,
            truncated=total > request.max_results,
        )

    def _require_live(self, handle: SandboxHandle) -> FakeSandboxInstance:
        instance = self.live_sandboxes.get(handle.external_sandbox_id)
        if instance is None:
            raise SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
        return instance

    @staticmethod
    def _is_directory(instance: FakeSandboxInstance, path: str) -> bool:
        if path == instance.workspace_root:
            return True
        prefix = f"{path}/"
        return any(existing.startswith(prefix) for existing in instance.files)


def _match_glob(rel_path: str, pattern: str) -> bool:
    if fnmatch.fnmatchcase(rel_path, pattern):
        return True
    if pattern.startswith("**/") and fnmatch.fnmatchcase(rel_path, pattern[3:]):
        return True
    return "/" not in pattern and fnmatch.fnmatchcase(posixpath.basename(rel_path), pattern)
