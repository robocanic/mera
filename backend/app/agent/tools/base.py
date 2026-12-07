"""Typed application Tool definitions and stable Tool-system errors."""

import json
from collections.abc import Awaitable, Callable
from enum import StrEnum

from backend.app.agent.models import AgentExecutionContext, ToolExecutionResult
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    model_validator,
)

type ToolHandler = Callable[[BaseModel, AgentExecutionContext], Awaitable["ToolOutput"]]

TOOL_JSON_OBJECT_ADAPTER: TypeAdapter[dict[str, JsonValue]] = TypeAdapter(dict[str, JsonValue])

RESERVED_CONTEXT_FIELDS = frozenset(
    {
        "user_id",
        "conversation_id",
        "request_message_id",
        "turn_id",
        "tool_call_id",
    }
)


class ToolErrorCode(StrEnum):
    """Stable recoverable errors returned to the model by the executor."""

    NOT_FOUND = "tool_not_found"
    INVALID_ARGUMENTS = "tool_invalid_arguments"
    TIMEOUT = "tool_timeout"
    OUTPUT_TOO_LARGE = "tool_output_too_large"
    EXECUTION_FAILED = "tool_execution_failed"


TOOL_ERROR_MESSAGES: dict[ToolErrorCode, str] = {
    ToolErrorCode.NOT_FOUND: "The requested tool is not available.",
    ToolErrorCode.INVALID_ARGUMENTS: "The tool arguments are invalid.",
    ToolErrorCode.TIMEOUT: "The tool did not finish within its time limit.",
    ToolErrorCode.OUTPUT_TOO_LARGE: "The tool result exceeded its size limit.",
    ToolErrorCode.EXECUTION_FAILED: "The tool could not complete the request.",
}


def format_tool_error_content(
    code: str,
    message: str,
    *,
    details: dict[str, JsonValue] | None = None,
) -> str:
    """Serialize the canonical unified tool error JSON envelope."""
    envelope = ToolOutput.failure(code, message, details=details).to_envelope_dict()
    return json.dumps(
        envelope,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def tool_error_result(code: ToolErrorCode) -> ToolExecutionResult:
    """Build a canonical recoverable ToolExecutionResult failure."""
    return ToolExecutionResult(
        success=False,
        content=format_tool_error_content(code.value, TOOL_ERROR_MESSAGES[code]),
        error_code=code.value,
    )


class ToolRegistrationError(ValueError):
    """Raised when an invalid or duplicate Tool is registered."""


class ToolBatchErrorCode(StrEnum):
    """Stable fatal coordination errors used inside the Agent runtime."""

    INVALID_BATCH = "tool_batch_invalid"
    DUPLICATE_CALL = "tool_call_duplicate"
    ABORTED = "tool_batch_aborted"


class ToolBatchError(RuntimeError):
    """Base class for ordered batch failures."""

    def __init__(self, code: ToolBatchErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


class ToolBatchRegistrationError(ToolBatchError):
    """Raised before execution when a complete Tool Call batch is invalid."""


class ToolBatchAbortedError(ToolBatchError):
    """Raised in waiting calls after another call fatally aborts the batch."""


class ToolErrorPayload(BaseModel):
    """Canonical error object inside the unified Tool response envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    details: dict[str, JsonValue] | None = None


class ToolOutput(BaseModel):
    """Unified Tool response envelope returned to models and persisted for UI rendering.

    Success JSON: {"ok": true, "data": <json>, "meta"?: {...}}
    Failure JSON: {"ok": false, "error": {"code": "...", "message": "...", "details"?: {...}}, "meta"?: {...}}
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    data: JsonValue | None = None
    error: ToolErrorPayload | None = None
    meta: dict[str, JsonValue] | None = None
    created_file_ids: tuple[int, ...] = ()

    @model_validator(mode="after")
    def validate_envelope_shape(self) -> "ToolOutput":
        if self.ok:
            if self.error is not None:
                raise ValueError("Successful ToolOutput cannot include error.")
        else:
            if self.error is None:
                raise ValueError("Failed ToolOutput requires error.")
            if self.data is not None:
                raise ValueError("Failed ToolOutput cannot include data.")
        return self

    def to_envelope_dict(self) -> dict[str, JsonValue]:
        """Serialize to the canonical minimal JSON object (omitting None optional fields)."""
        payload: dict[str, JsonValue] = {"ok": self.ok}
        if self.ok:
            payload["data"] = self.data
        else:
            assert self.error is not None
            err: dict[str, JsonValue] = {
                "code": self.error.code,
                "message": self.error.message,
            }
            if self.error.details is not None:
                err["details"] = self.error.details
            payload["error"] = err
        if self.meta is not None:
            payload["meta"] = self.meta
        return payload

    @classmethod
    def success(
        cls,
        data: JsonValue,
        *,
        meta: dict[str, JsonValue] | None = None,
        created_file_ids: tuple[int, ...] = (),
    ) -> "ToolOutput":
        """Build a canonical successful ToolOutput envelope."""
        return cls(
            ok=True,
            data=data,
            meta=meta,
            created_file_ids=created_file_ids,
        )

    @classmethod
    def failure(
        cls,
        code: str,
        message: str,
        *,
        details: dict[str, JsonValue] | None = None,
        meta: dict[str, JsonValue] | None = None,
    ) -> "ToolOutput":
        """Build a canonical failed ToolOutput envelope."""
        return cls(
            ok=False,
            error=ToolErrorPayload(code=code, message=message, details=details),
            meta=meta,
        )


class ToolOutputRedaction(StrEnum):
    """Output redaction policy applied by ToolExecutor."""

    STRICT = "strict"
    SECRETS_ONLY = "secrets_only"


class ToolDefinition(BaseModel):
    """Explicitly registered runtime definition for one application Tool."""

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        extra="forbid",
        frozen=True,
    )

    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    description: str = Field(min_length=1, max_length=2_000)
    args_schema: type[BaseModel]
    handler: ToolHandler
    timeout_seconds: float | None = Field(default=None, gt=0, le=600)
    max_output_bytes: int | None = Field(
        default=None,
        ge=1,
        le=100 * 1024 * 1024,
    )
    has_side_effects: bool = False
    output_redaction: ToolOutputRedaction = ToolOutputRedaction.STRICT

    @model_validator(mode="after")
    def require_closed_business_arguments(self) -> "ToolDefinition":
        """Keep model-controlled arguments closed and separate from server context."""
        if self.args_schema.model_config.get("extra") != "forbid":
            raise ValueError("Tool args_schema must configure extra='forbid'")
        reserved_fields = RESERVED_CONTEXT_FIELDS.intersection(self.args_schema.model_fields)
        if reserved_fields:
            names = ", ".join(sorted(reserved_fields))
            raise ValueError(f"Tool args_schema contains reserved context fields: {names}")
        return self
