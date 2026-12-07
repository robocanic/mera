"""Native Agent File persistence tool (`persist_and_show_file`)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from backend.app.agent.models import AgentExecutionContext
from backend.app.agent.tools.base import (
    ToolDefinition,
    ToolOutput,
    ToolOutputRedaction,
)
from backend.app.common.errors import AppError
from backend.app.sandbox.contracts import SandboxError
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from backend.app.services.files import FileService


class PersistAndShowFileArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=1_024)
    filename: str | None = Field(default=None, min_length=1, max_length=255)


def build_file_tools(
    file_service: FileService,
    *,
    timeout_seconds: float = 90.0,
) -> tuple[ToolDefinition, ...]:
    """Create the single file persistence tool bound to FileService."""

    async def handle_persist_and_show_file(
        arguments: BaseModel,
        context: AgentExecutionContext,
    ) -> ToolOutput:
        assert isinstance(arguments, PersistAndShowFileArguments)
        if context.tool_call_id is None:
            return ToolOutput.failure(
                "tool_execution_failed",
                "Tool call identifier was not injected by runtime.",
            )
        try:
            outcome = await file_service.persist_from_sandbox(
                user_id=context.user_id,
                conversation_id=context.conversation_id,
                turn_id=context.turn_id,
                tool_call_id=context.tool_call_id,
                path=arguments.path,
                filename=arguments.filename,
            )
        except SandboxError as exc:
            return ToolOutput.failure(exc.code.value, exc.safe_message)
        except AppError as exc:
            return ToolOutput.failure(exc.code, exc.message)

        record = outcome.file
        return ToolOutput.success(
            {
                "file_id": str(record.id),
                "kind": record.kind.value,
                "filename": record.filename,
                "mime_type": record.mime_type,
                "size_bytes": record.size_bytes,
                "sha256": record.sha256,
                "url": record.public_url,
                "source_path": record.source_path,
                "sandbox_reset": outcome.sandbox_reset,
            },
            meta={"sandbox_reset": outcome.sandbox_reset},
            created_file_ids=(record.id,),
        )

    return (
        ToolDefinition(
            name="persist_and_show_file",
            description=(
                "Persist a generated deliverable file from the conversation sandbox (/workspace) "
                "to durable object storage and render an interactive preview/download card for the user. "
                "Returns the durable public URL, MIME type, size, and SHA-256."
            ),
            args_schema=PersistAndShowFileArguments,
            handler=handle_persist_and_show_file,
            timeout_seconds=timeout_seconds,
            max_output_bytes=65_536,
            has_side_effects=True,
            output_redaction=ToolOutputRedaction.SECRETS_ONLY,
        ),
    )
