"""Provider-neutral Sandbox Port contracts, domain models, and stable errors."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class SandboxModel(BaseModel):
    """Immutable, strictly validated value crossing Sandbox boundaries."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class SandboxStatus(StrEnum):
    """Authoritative lifecycle states persisted in the sandboxes table."""

    CREATING = "creating"
    ACTIVE = "active"
    DESTROYED = "destroyed"
    FAILED = "failed"


class SandboxErrorCode(StrEnum):
    """Stable, model-safe recoverable error codes for sandbox operations."""

    SANDBOX_UNAVAILABLE = "sandbox_unavailable"
    SANDBOX_QUOTA_EXCEEDED = "sandbox_quota_exceeded"
    SANDBOX_COMMAND_TIMEOUT = "sandbox_command_timeout"
    PATH_OUTSIDE_WORKSPACE = "path_outside_workspace"
    FILE_NOT_FOUND = "file_not_found"
    NOT_A_FILE = "not_a_file"
    NOT_A_DIRECTORY = "not_a_directory"
    FILE_TOO_LARGE = "file_too_large"
    BINARY_FILE_NOT_SUPPORTED = "binary_file_not_supported"
    EDIT_TARGET_NOT_FOUND = "edit_target_not_found"
    EDIT_TARGET_AMBIGUOUS = "edit_target_ambiguous"
    EDIT_NO_CHANGE = "edit_no_change"
    INVALID_PATTERN = "invalid_pattern"


SANDBOX_ERROR_MESSAGES: dict[SandboxErrorCode, str] = {
    SandboxErrorCode.SANDBOX_UNAVAILABLE: (
        "The isolated sandbox environment is temporarily unavailable. Please retry."
    ),
    SandboxErrorCode.SANDBOX_QUOTA_EXCEEDED: (
        "Active sandbox limit reached while other conversations are still running. "
        "Wait for a running conversation to finish and try again."
    ),
    SandboxErrorCode.SANDBOX_COMMAND_TIMEOUT: (
        "The command exceeded its execution time limit and was terminated."
    ),
    SandboxErrorCode.PATH_OUTSIDE_WORKSPACE: (
        "The requested path is outside the allowed /workspace directory."
    ),
    SandboxErrorCode.FILE_NOT_FOUND: "The requested file or directory does not exist.",
    SandboxErrorCode.NOT_A_FILE: "The requested path is not a regular file.",
    SandboxErrorCode.NOT_A_DIRECTORY: "The requested path is not a directory.",
    SandboxErrorCode.FILE_TOO_LARGE: (
        "The file exceeds the allowed size limit for this tool. "
        "Use read_file with offset/limit or process it with a script via bash."
    ),
    SandboxErrorCode.BINARY_FILE_NOT_SUPPORTED: (
        "The target file appears to be binary or non-UTF-8 text. "
        "Inspect or process it with Python via the bash tool."
    ),
    SandboxErrorCode.EDIT_TARGET_NOT_FOUND: (
        "Could not find old_string in the file. Call read_file to verify the exact text."
    ),
    SandboxErrorCode.EDIT_TARGET_AMBIGUOUS: (
        "old_string matched multiple locations in the file. "
        "Provide more surrounding context or set replace_all=true."
    ),
    SandboxErrorCode.EDIT_NO_CHANGE: (
        "old_string and new_string are identical; no edit was applied."
    ),
    SandboxErrorCode.INVALID_PATTERN: "The supplied glob or regular-expression pattern is invalid.",
}


class SandboxError(RuntimeError):
    """Stable domain error raised by SandboxProvider, path guard, or SandboxService."""

    def __init__(self, code: SandboxErrorCode, message: str | None = None) -> None:
        safe_message = message or SANDBOX_ERROR_MESSAGES[code]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class SandboxCommandTimeoutError(SandboxError):
    """Raised when a sandbox command exceeds its execution timeout."""

    def __init__(
        self,
        *,
        stdout: str = "",
        stderr: str = "",
        truncated: bool = False,
        duration_ms: int = 0,
        message: str | None = None,
    ) -> None:
        super().__init__(SandboxErrorCode.SANDBOX_COMMAND_TIMEOUT, message)
        self.stdout = stdout
        self.stderr = stderr
        self.truncated = truncated
        self.duration_ms = duration_ms


class SandboxGoneError(SandboxError):
    """Raised when a previously connected/cached remote sandbox no longer exists."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(SandboxErrorCode.SANDBOX_UNAVAILABLE, message)


class SandboxNetworkPolicy(SandboxModel):
    """Provider-neutral outbound network policy."""

    egress_mode: Literal["allow_public", "deny_all", "allowlist"]
    allowed_domains: tuple[str, ...] = ()


class SandboxCreateSpec(SandboxModel):
    """Provider-neutral specification for provisioning a new sandbox."""

    image: str = Field(min_length=1, max_length=256)
    workspace_root: str = Field(default="/workspace", min_length=2, max_length=256)
    ttl_seconds: int = Field(ge=60, le=86_400)
    ready_timeout_seconds: int = Field(default=60, ge=5, le=300)
    cpu: str = Field(min_length=1, max_length=32)
    memory: str = Field(min_length=1, max_length=32)
    network_policy: SandboxNetworkPolicy
    env: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, str] = Field(default_factory=dict)


class SandboxHandle(SandboxModel):
    """Immutable identifier for a live remote sandbox instance."""

    provider: str = Field(min_length=1, max_length=64)
    external_sandbox_id: str = Field(min_length=1, max_length=256)
    workspace_root: str = Field(default="/workspace", min_length=2, max_length=256)


class SandboxExecRequest(SandboxModel):
    """Command execution request bounded to a sandbox workspace."""

    command: str = Field(min_length=1, max_length=32_768)
    cwd: str = Field(default="/workspace", min_length=2, max_length=1_024)
    timeout_seconds: int = Field(ge=1, le=600)
    max_output_bytes: int = Field(ge=256, le=2 * 1024 * 1024)


class SandboxExecResult(SandboxModel):
    """Normalized command execution result."""

    exit_code: int
    stdout: str
    stderr: str
    truncated: bool
    duration_ms: int = Field(ge=0)
    cwd: str


class SandboxReadSliceRequest(SandboxModel):
    """Paged text-slice read request executed inside the sandbox."""

    path: str = Field(min_length=1, max_length=1_024)
    workspace_root: str = Field(default="/workspace", min_length=2, max_length=256)
    offset: int = Field(default=1, ge=1)
    limit: int = Field(default=200, ge=1, le=5_000)
    max_bytes: int = Field(default=131_072, ge=1_024, le=4 * 1024 * 1024)


class SandboxReadSliceResult(SandboxModel):
    """Line-numbered slice read result."""

    path: str
    content: str
    start_line: int = Field(ge=0)
    end_line: int = Field(ge=0)
    total_lines: int = Field(ge=0)
    truncated: bool


class SandboxGlobRequest(SandboxModel):
    """Glob search request scoped inside the workspace."""

    pattern: str = Field(min_length=1, max_length=512)
    base_path: str = Field(default="/workspace", min_length=2, max_length=1_024)
    workspace_root: str = Field(default="/workspace", min_length=2, max_length=256)
    max_results: int = Field(default=200, ge=1, le=2_000)


class SandboxFileMatch(SandboxModel):
    """One file or directory matched by glob."""

    path: str
    entry_type: Literal["file", "directory"]
    size_bytes: int = Field(ge=0)


class SandboxGlobResult(SandboxModel):
    """Structured glob response."""

    base_path: str
    matches: tuple[SandboxFileMatch, ...]
    total_matches: int = Field(ge=0)
    truncated: bool


class SandboxGrepRequest(SandboxModel):
    """Content search request scoped inside the workspace."""

    pattern: str = Field(min_length=1, max_length=512)
    target_path: str = Field(default="/workspace", min_length=2, max_length=1_024)
    workspace_root: str = Field(default="/workspace", min_length=2, max_length=256)
    glob: str | None = Field(default=None, max_length=256)
    case_sensitive: bool = True
    max_results: int = Field(default=100, ge=1, le=1_000)


class SandboxGrepMatch(SandboxModel):
    """One matching text line returned by grep."""

    path: str
    line_number: int = Field(ge=1)
    line: str


class SandboxGrepResult(SandboxModel):
    """Structured grep response."""

    matches: tuple[SandboxGrepMatch, ...]
    total_matches: int = Field(ge=0)
    truncated: bool


class SandboxProvider(Protocol):
    """Provider-neutral async Port implemented by concrete sandbox Adapters."""

    @property
    def provider_name(self) -> str: ...

    async def create(self, spec: SandboxCreateSpec) -> SandboxHandle: ...

    async def connect(
        self,
        external_sandbox_id: str,
        *,
        workspace_root: str = "/workspace",
    ) -> SandboxHandle | None: ...

    async def renew(self, handle: SandboxHandle, ttl_seconds: int) -> datetime: ...

    async def destroy(self, external_sandbox_id: str) -> None: ...

    async def aclose(self) -> None: ...

    async def exec_command(
        self,
        handle: SandboxHandle,
        request: SandboxExecRequest,
    ) -> SandboxExecResult: ...

    async def read_file_bytes(
        self,
        handle: SandboxHandle,
        path: str,
        *,
        max_bytes: int,
    ) -> bytes: ...

    async def write_file_bytes(
        self,
        handle: SandboxHandle,
        path: str,
        content: bytes,
    ) -> None: ...

    async def read_text_slice(
        self,
        handle: SandboxHandle,
        request: SandboxReadSliceRequest,
    ) -> SandboxReadSliceResult: ...

    async def glob_files(
        self,
        handle: SandboxHandle,
        request: SandboxGlobRequest,
    ) -> SandboxGlobResult: ...

    async def grep_files(
        self,
        handle: SandboxHandle,
        request: SandboxGrepRequest,
    ) -> SandboxGrepResult: ...
