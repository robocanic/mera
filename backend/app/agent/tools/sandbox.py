"""Six Claude Code-aligned isolated workspace Tools backed by SandboxService."""

from __future__ import annotations

from backend.app.agent.models import AgentExecutionContext
from backend.app.agent.tools.base import (
    ToolDefinition,
    ToolOutput,
    ToolOutputRedaction,
)
from backend.app.common.config import SandboxSettings
from backend.app.sandbox.contracts import (
    SandboxCommandTimeoutError,
    SandboxError,
    SandboxErrorCode,
)
from backend.app.sandbox.service import SandboxService
from pydantic import BaseModel, ConfigDict, Field, JsonValue


class BashArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: str = Field(min_length=1, max_length=32_768)
    cwd: str | None = Field(default=None, max_length=1_024)
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)


class ReadFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=1_024)
    offset: int = Field(default=1, ge=1)
    limit: int = Field(default=200, ge=1, le=5_000)


class WriteFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=1_024)
    content: str = Field(max_length=10 * 1024 * 1024)


class EditFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=1_024)
    old_string: str = Field(min_length=1, max_length=10 * 1024 * 1024)
    new_string: str = Field(max_length=10 * 1024 * 1024)
    replace_all: bool = False


class GlobArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pattern: str = Field(min_length=1, max_length=512)
    path: str | None = Field(default=None, max_length=1_024)


class GrepArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pattern: str = Field(min_length=1, max_length=512)
    path: str | None = Field(default=None, max_length=1_024)
    glob: str | None = Field(default=None, max_length=256)
    case_sensitive: bool = True
    max_results: int = Field(default=50, ge=1, le=1_000)


def _error_output(
    exc: SandboxError,
    *,
    extra: dict[str, JsonValue] | None = None,
) -> ToolOutput:
    payload: dict[str, JsonValue] = {
        "ok": False,
        "error": {
            "code": exc.code.value,
            "message": exc.safe_message,
        },
    }
    if extra:
        payload.update(extra)
    return ToolOutput(root=payload)


def create_sandbox_tools(
    service: SandboxService,
    settings: SandboxSettings,
) -> tuple[ToolDefinition, ...]:
    """Create the 6 Claude Code-aligned sandbox ToolDefinitions bound to SandboxService."""
    outer_bash_timeout = float(
        settings.limits.exec_max_timeout_seconds + settings.creating_timeout_seconds + 15
    )
    outer_fs_timeout = float(settings.creating_timeout_seconds + 45)
    bash_max_output = settings.limits.exec_max_output_bytes * 2 + 16_384
    read_max_output = settings.limits.read_max_bytes + 16_384
    search_max_output = 262_144

    async def handle_bash(
        arguments: BaseModel,
        context: AgentExecutionContext,
    ) -> ToolOutput:
        assert isinstance(arguments, BashArguments)
        try:
            outcome = await service.exec_command(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                command=arguments.command,
                cwd=arguments.cwd,
                timeout_seconds=arguments.timeout_seconds,
            )
        except SandboxCommandTimeoutError as exc:
            return _error_output(
                exc,
                extra={
                    "stdout": exc.stdout,
                    "stderr": exc.stderr,
                    "truncated": exc.truncated,
                    "duration_ms": exc.duration_ms,
                },
            )
        except SandboxError as exc:
            return _error_output(exc)

        res = outcome.result
        return ToolOutput(
            root={
                "ok": True,
                "exit_code": res.exit_code,
                "stdout": res.stdout,
                "stderr": res.stderr,
                "truncated": res.truncated,
                "duration_ms": res.duration_ms,
                "cwd": res.cwd,
                "sandbox_reset": outcome.sandbox_reset,
            }
        )

    async def handle_read_file(
        arguments: BaseModel,
        context: AgentExecutionContext,
    ) -> ToolOutput:
        assert isinstance(arguments, ReadFileArguments)
        try:
            outcome = await service.read_file(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                path=arguments.path,
                offset=arguments.offset,
                limit=arguments.limit,
            )
        except SandboxError as exc:
            return _error_output(exc)

        res = outcome.result
        return ToolOutput(
            root={
                "ok": True,
                "path": res.path,
                "content": res.content,
                "start_line": res.start_line,
                "end_line": res.end_line,
                "total_lines": res.total_lines,
                "truncated": res.truncated,
                "sandbox_reset": outcome.sandbox_reset,
            }
        )

    async def handle_write_file(
        arguments: BaseModel,
        context: AgentExecutionContext,
    ) -> ToolOutput:
        assert isinstance(arguments, WriteFileArguments)
        try:
            outcome = await service.write_file(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                path=arguments.path,
                content=arguments.content,
            )
        except SandboxError as exc:
            return _error_output(exc)

        return ToolOutput(
            root={
                "ok": True,
                "path": outcome.path,
                "bytes_written": outcome.bytes_written,
                "sandbox_reset": outcome.sandbox_reset,
            }
        )

    async def handle_edit_file(
        arguments: BaseModel,
        context: AgentExecutionContext,
    ) -> ToolOutput:
        assert isinstance(arguments, EditFileArguments)
        try:
            outcome = await service.edit_file(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                path=arguments.path,
                old_string=arguments.old_string,
                new_string=arguments.new_string,
                replace_all=arguments.replace_all,
            )
        except SandboxError as exc:
            return _error_output(exc)

        return ToolOutput(
            root={
                "ok": True,
                "path": outcome.path,
                "replacements": outcome.replacements,
                "sandbox_reset": outcome.sandbox_reset,
            }
        )

    async def handle_glob(
        arguments: BaseModel,
        context: AgentExecutionContext,
    ) -> ToolOutput:
        assert isinstance(arguments, GlobArguments)
        try:
            outcome = await service.glob(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                pattern=arguments.pattern,
                path=arguments.path,
            )
        except SandboxError as exc:
            return _error_output(exc)

        res = outcome.result
        matches: list[JsonValue] = [
            {
                "path": item.path,
                "entry_type": item.entry_type,
                "size_bytes": item.size_bytes,
            }
            for item in res.matches
        ]
        return ToolOutput(
            root={
                "ok": True,
                "base_path": res.base_path,
                "matches": matches,
                "total_matches": res.total_matches,
                "truncated": res.truncated,
                "sandbox_reset": outcome.sandbox_reset,
            }
        )

    async def handle_grep(
        arguments: BaseModel,
        context: AgentExecutionContext,
    ) -> ToolOutput:
        assert isinstance(arguments, GrepArguments)
        try:
            outcome = await service.grep(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                pattern=arguments.pattern,
                path=arguments.path,
                glob=arguments.glob,
                case_sensitive=arguments.case_sensitive,
                max_results=arguments.max_results,
            )
        except SandboxError as exc:
            return _error_output(exc)

        res = outcome.result
        matches: list[JsonValue] = [
            {
                "path": item.path,
                "line_number": item.line_number,
                "line": item.line,
            }
            for item in res.matches
        ]
        return ToolOutput(
            root={
                "ok": True,
                "matches": matches,
                "total_matches": res.total_matches,
                "truncated": res.truncated,
                "sandbox_reset": outcome.sandbox_reset,
            }
        )

    return (
        ToolDefinition(
            name="bash",
            description=(
                "Execute a non-interactive shell command inside the isolated /workspace "
                "sandbox. Use this to run Python scripts, generate documents or spreadsheets, "
                "install needed packages, or run CLI utilities. Do not invoke interactive "
                "programs that wait for stdin. Non-zero exit codes are returned with ok=true."
            ),
            args_schema=BashArguments,
            handler=handle_bash,
            timeout_seconds=outer_bash_timeout,
            max_output_bytes=bash_max_output,
            has_side_effects=True,
            output_redaction=ToolOutputRedaction.SECRETS_ONLY,
        ),
        ToolDefinition(
            name="read_file",
            description=(
                "Read a UTF-8 text file inside /workspace with 1-based line numbers. "
                "Use offset and limit to page through large files. Binary files are not "
                "supported; inspect binary files using Python via bash."
            ),
            args_schema=ReadFileArguments,
            handler=handle_read_file,
            timeout_seconds=outer_fs_timeout,
            max_output_bytes=read_max_output,
            has_side_effects=False,
            output_redaction=ToolOutputRedaction.SECRETS_ONLY,
        ),
        ToolDefinition(
            name="write_file",
            description=(
                "Create or overwrite a UTF-8 file inside /workspace (parent directories "
                "are created automatically). Prefer edit_file when making small changes "
                "to an existing file."
            ),
            args_schema=WriteFileArguments,
            handler=handle_write_file,
            timeout_seconds=outer_fs_timeout,
            max_output_bytes=16_384,
            has_side_effects=True,
            output_redaction=ToolOutputRedaction.SECRETS_ONLY,
        ),
        ToolDefinition(
            name="edit_file",
            description=(
                "Perform an exact string replacement (old_string -> new_string) in an "
                "existing UTF-8 text file inside /workspace. By default old_string must "
                "match uniquely; set replace_all=true to replace all occurrences."
            ),
            args_schema=EditFileArguments,
            handler=handle_edit_file,
            timeout_seconds=outer_fs_timeout,
            max_output_bytes=16_384,
            has_side_effects=True,
            output_redaction=ToolOutputRedaction.SECRETS_ONLY,
        ),
        ToolDefinition(
            name="glob",
            description=(
                "Find files inside /workspace matching a glob pattern (for example "
                "'**/*.py' or '*.csv'). Returns relative paths and file sizes."
            ),
            args_schema=GlobArguments,
            handler=handle_glob,
            timeout_seconds=outer_fs_timeout,
            max_output_bytes=search_max_output,
            has_side_effects=False,
            output_redaction=ToolOutputRedaction.SECRETS_ONLY,
        ),
        ToolDefinition(
            name="grep",
            description=(
                "Search UTF-8 text files inside /workspace using a regular expression. "
                "Optionally narrow search by target path, glob filter, case sensitivity, "
                "and max_results."
            ),
            args_schema=GrepArguments,
            handler=handle_grep,
            timeout_seconds=outer_fs_timeout,
            max_output_bytes=search_max_output,
            has_side_effects=False,
            output_redaction=ToolOutputRedaction.SECRETS_ONLY,
        ),
    )


__all__ = [
    "BashArguments",
    "EditFileArguments",
    "GlobArguments",
    "GrepArguments",
    "ReadFileArguments",
    "SandboxErrorCode",
    "WriteFileArguments",
    "create_sandbox_tools",
]
