"""Unit tests for persist_and_show_file tool contract, error mapping, and <attached_files> context."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from backend.app.agent import (
    AgentExecutionContext,
    MessageRole,
    PersistedMessage,
    ToolInvocation,
    build_context,
    format_user_message_with_attachments,
)
from backend.app.agent.tools import (
    ToolDefinition,
    ToolOutputRedaction,
    ToolRegistry,
    build_file_tools,
)
from backend.app.agent.tools.base import RESERVED_CONTEXT_FIELDS
from backend.app.db import FileBindingStatus, FileKind, FileRecord, RecordStatus
from backend.app.sandbox.contracts import SandboxError, SandboxErrorCode
from backend.app.services.errors import (
    file_quota_exceeded,
    file_too_large,
    storage_unavailable,
)
from backend.app.services.files import FileService, PersistSandboxFileOutcome
from backend.tests.fakes.llm import FakeChatModelAdapter, ScriptedStreamingChatModel
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, TypeAdapter

_TOOLS_GOLDEN = Path("docs/contracts/phase2.1/tools-golden.json")


def _load_tools_golden() -> dict[str, object]:
    return TypeAdapter(dict[str, object]).validate_json(
        _TOOLS_GOLDEN.read_text(encoding="utf-8")
    )


class _StubFileService:
    """Typed stand-in for testing persist_and_show_file handler mapping without DB."""

    def __init__(
        self,
        *,
        outcome: PersistSandboxFileOutcome | None = None,
        error: Exception | None = None,
    ) -> None:
        self._outcome = outcome
        self._error = error
        self.calls: list[dict[str, object]] = []

    async def persist_from_sandbox(
        self,
        *,
        user_id: int,
        conversation_id: int,
        turn_id: int,
        tool_call_id: str,
        path: str,
        filename: str | None = None,
    ) -> PersistSandboxFileOutcome:
        self.calls.append(
            {
                "user_id": user_id,
                "conversation_id": conversation_id,
                "turn_id": turn_id,
                "tool_call_id": tool_call_id,
                "path": path,
                "filename": filename,
            }
        )
        if self._error is not None:
            raise self._error
        assert self._outcome is not None
        return self._outcome


def _sample_file_record(
    *,
    file_id: int = 502,
    kind: FileKind = FileKind.ARTIFACT,
    filename: str = "report.html",
    source_path: str | None = "outputs/report.html",
    mime_type: str = "text/html",
    size_bytes: int = 128,
    sha256: str | None = "a" * 64,
    tool_call_id: str | None = "call_persist_1",
) -> FileRecord:
    now = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    return FileRecord(
        id=file_id,
        user_id=1,
        conversation_id=123,
        turn_id=789,
        message_id=None,
        tool_call_id=tool_call_id,
        kind=kind,
        binding_status=FileBindingStatus.BOUND,
        filename=filename,
        source_path=source_path,
        mime_type=mime_type,
        size_bytes=size_bytes,
        etag='"etag-1"',
        sha256=sha256,
        multipart_upload_id=None,
        storage_provider="s3",
        storage_bucket="mera-files",
        object_key=f"files/2026/12/token/{filename}",
        public_url=f"https://cdn.example.com/files/2026/12/token/{filename}",
        uploading_expires_at=None,
        staging_expires_at=None,
        object_deleted_at=None,
        status=RecordStatus.NORMAL,
        created_at=now,
        updated_at=now,
    )


def test_persist_and_show_file_matches_golden_contract_and_reserves_tool_call_id() -> None:
    golden = TypeAdapter(dict[str, object]).validate_json(
        _TOOLS_GOLDEN.read_text(encoding="utf-8")
    )
    assert "tool_call_id" in RESERVED_CONTEXT_FIELDS
    assert golden["reserved_context_fields_added"] == ["tool_call_id"]

    class _ForgedArgs(BaseModel):
        model_config = ConfigDict(extra="forbid")
        tool_call_id: str

    async def _noop(args: BaseModel, ctx: AgentExecutionContext) -> object:
        del args, ctx
        raise AssertionError

    with pytest.raises(ValueError, match="tool_call_id"):
        ToolDefinition(
            name="forged",
            description="bad",
            args_schema=_ForgedArgs,
            handler=_noop,  # type: ignore[arg-type]
        )

    stub = _StubFileService(
        outcome=PersistSandboxFileOutcome(file=_sample_file_record(), sandbox_reset=False)
    )
    tools = build_file_tools(cast(FileService, stub))
    assert len(tools) == 1
    tool = tools[0]
    assert tool.name == "persist_and_show_file"
    assert tool.has_side_effects is True
    assert tool.output_redaction is ToolOutputRedaction.SECRETS_ONLY
    schema = tool.args_schema.model_json_schema()
    assert schema["required"] == ["path"]
    assert set(schema["properties"]) == {"path", "filename"}
    assert schema["additionalProperties"] is False


@pytest.mark.asyncio
async def test_persist_and_show_file_executor_injects_tool_call_id_and_returns_created_ids() -> None:
    golden = _load_tools_golden()
    golden_tools = cast(list[dict[str, object]], golden["tools"])
    expected_fields = set(cast(list[str], golden_tools[0]["success_fields"]))

    record = _sample_file_record(file_id=777, filename="chart.png", mime_type="image/png")
    stub = _StubFileService(
        outcome=PersistSandboxFileOutcome(file=record, sandbox_reset=False)
    )
    registry = ToolRegistry(default_timeout_seconds=10, default_max_output_bytes=65_536)
    for definition in build_file_tools(cast(FileService, stub)):
        registry.register(definition)

    context = AgentExecutionContext(
        user_id=1,
        conversation_id=123,
        request_message_id=456,
        turn_id=789,
    )
    # Attempting to pass reserved tool_call_id in JSON args must be rejected
    forged = await registry.executor.execute(
        ToolInvocation(
            tool_call_id="call_real",
            name="persist_and_show_file",
            arguments=json.dumps({"path": "chart.png", "tool_call_id": "forged"}),
            index=0,
            context=context,
        )
    )
    assert forged.success is False
    assert forged.error_code == "tool_invalid_arguments"
    assert forged.created_file_ids == ()

    # Valid call injects real tool_call_id from ToolInvocation into handler context
    result = await registry.executor.execute(
        ToolInvocation(
            tool_call_id="call_persist_1",
            name="persist_and_show_file",
            arguments=json.dumps({"path": "outputs/chart.png", "filename": "chart.png"}),
            index=0,
            context=context,
        )
    )
    assert result.success is True
    assert result.created_file_ids == (777,)
    assert stub.calls == [
        {
            "user_id": 1,
            "conversation_id": 123,
            "turn_id": 789,
            "tool_call_id": "call_persist_1",
            "path": "outputs/chart.png",
            "filename": "chart.png",
        }
    ]
    envelope = json.loads(result.content)
    assert envelope["ok"] is True
    assert {"ok"} | set(envelope["data"].keys()) == expected_fields
    assert envelope["data"]["file_id"] == "777"
    assert envelope["data"]["url"].startswith("https://cdn.example.com/")
    assert "created_file_ids" not in envelope


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc", "expected_code"),
    [
        (SandboxError(SandboxErrorCode.PATH_OUTSIDE_WORKSPACE), "path_outside_workspace"),
        (SandboxError(SandboxErrorCode.FILE_NOT_FOUND), "file_not_found"),
        (SandboxError(SandboxErrorCode.NOT_A_FILE), "not_a_file"),
        (file_too_large(1024), "file_too_large"),
        (file_quota_exceeded(), "file_quota_exceeded"),
        (storage_unavailable(), "storage_unavailable"),
        (SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE), "sandbox_unavailable"),
        (SandboxError(SandboxErrorCode.SANDBOX_QUOTA_EXCEEDED), "sandbox_quota_exceeded"),
    ],
)
async def test_persist_and_show_file_recoverable_error_codes(
    exc: Exception,
    expected_code: str,
) -> None:
    stub = _StubFileService(error=exc)
    registry = ToolRegistry(default_timeout_seconds=10, default_max_output_bytes=65_536)
    for definition in build_file_tools(cast(FileService, stub)):
        registry.register(definition)

    result = await registry.executor.execute(
        ToolInvocation(
            tool_call_id="call_err_1",
            name="persist_and_show_file",
            arguments=json.dumps({"path": "missing.bin"}),
            index=0,
            context=AgentExecutionContext(
                user_id=1,
                conversation_id=123,
                request_message_id=456,
                turn_id=789,
            ),
        )
    )
    # Recoverable business errors return ToolExecutionResult(success=True) with ok=false JSON
    assert result.success is True
    assert result.created_file_ids == ()
    payload = json.loads(result.content)
    assert payload["ok"] is False
    assert payload["error"]["code"] == expected_code


def test_build_context_injects_attached_files_and_deleted_attachment_fallback() -> None:
    upload = _sample_file_record(
        file_id=501,
        kind=FileKind.UPLOAD,
        filename="sales.csv",
        source_path=None,
        mime_type="text/csv",
        size_bytes=4096,
        sha256=None,
        tool_call_id=None,
    )
    adapter = FakeChatModelAdapter(ScriptedStreamingChatModel(script=()))
    messages = (
        PersistedMessage(
            id=10,
            user_id=1,
            conversation_id=123,
            sequence_no=1,
            role=MessageRole.USER,
            content="请分析这份销售数据",
        ),
        PersistedMessage(
            id=11,
            user_id=1,
            conversation_id=123,
            sequence_no=2,
            role=MessageRole.USER,
            content="",
        ),
        PersistedMessage(
            id=12,
            user_id=1,
            conversation_id=123,
            sequence_no=3,
            role=MessageRole.USER,
            content="",
        ),
    )

    restored = build_context(
        messages,
        adapter=adapter,
        message_limit=20,
        attachments_by_message_id={
            10: (upload,),
            11: (upload,),
            # Message 12 had file-only content="" whose attachment was deleted
        },
    )
    assert len(restored) == 3
    assert all(isinstance(msg, HumanMessage) for msg in restored)
    c0 = cast(str, restored[0].content)
    assert c0.startswith("请分析这份销售数据\n\n<attached_files>\n")
    assert "file_id=501 filename=sales.csv mime_type=text/csv size_bytes=4096" in c0
    assert f"url={upload.public_url}" in c0

    c1 = cast(str, restored[1].content)
    assert c1.startswith("<attached_files>\n")
    assert c1.endswith("</attached_files>")

    c2 = cast(str, restored[2].content)
    assert c2 == "[用户已删除原始附件]"

    # Direct helper check for plain text without attachments
    assert format_user_message_with_attachments("hello", ()) == "hello"
