"""End-to-end tests for the 6 Claude Code-aligned sandbox tools via ToolExecutor."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from backend.app.agent import AgentExecutionContext, ToolInvocation
from backend.app.agent.tools import (
    ToolOutputRedaction,
    ToolRegistry,
    create_sandbox_tools,
)
from backend.app.common.config import SandboxSettings
from backend.app.db import (
    AsyncSessionFactory,
    ConversationRepository,
    CreateConversation,
    session_scope,
)
from backend.app.sandbox.contracts import (
    SandboxCommandTimeoutError,
    SandboxExecRequest,
    SandboxExecResult,
)
from backend.app.sandbox.service import SandboxService
from backend.tests.support.fake_sandbox import FakeSandboxInstance, FakeSandboxProvider
from backend.tests.support.users import ensure_test_user

pytestmark = pytest.mark.asyncio

_TOOLS_GOLDEN = json.loads(
    Path("docs/contracts/phase2.0/tools-golden.json").read_text(encoding="utf-8")
)


async def _setup_tools(
    session_factory: AsyncSessionFactory,
    provider: FakeSandboxProvider,
) -> tuple[ToolRegistry, SandboxService, AgentExecutionContext]:
    async with session_scope(session_factory) as session:
        user = await ensure_test_user(session, user_id=1, display_name="Tool Tester")
        conv = await ConversationRepository(session).create_for_user(
            user.id, CreateConversation(title="Sandbox Tool Session")
        )
    settings = SandboxSettings(enabled=True)
    service = SandboxService(
        session_factory=session_factory,
        provider=provider,
        settings=settings,
        worker_id="worker-tools",
    )
    registry = ToolRegistry(default_timeout_seconds=60, default_max_output_bytes=1_048_576)
    for definition in create_sandbox_tools(service, settings):
        registry.register(definition)
    ctx = AgentExecutionContext(
        user_id=user.id,
        conversation_id=conv.id,
        request_message_id=10,
        turn_id=20,
    )
    return registry, service, ctx


async def test_sandbox_tools_match_golden_contract(
    session_factory: AsyncSessionFactory,
) -> None:
    provider = FakeSandboxProvider()
    registry, service, _ = await _setup_tools(session_factory, provider)
    try:
        definitions = create_sandbox_tools(service, SandboxSettings(enabled=True))
        expected = _TOOLS_GOLDEN["tools"]
        assert [d.name for d in definitions] == [item["name"] for item in expected]
        for defn, item in zip(definitions, expected, strict=True):
            assert defn.has_side_effects is item["has_side_effects"]
            assert defn.output_redaction is ToolOutputRedaction.SECRETS_ONLY
            assert registry.has_side_effects(defn.name) is item["has_side_effects"]
            assert defn.args_schema.model_config.get("extra") == "forbid"
    finally:
        await service.aclose()


async def test_six_sandbox_tools_workflow_and_error_envelopes(
    session_factory: AsyncSessionFactory,
) -> None:
    def _exec_handler(
        instance: FakeSandboxInstance,
        request: SandboxExecRequest,
    ) -> SandboxExecResult:
        del instance
        if request.command == "fail_cmd":
            return SandboxExecResult(
                exit_code=2,
                stdout="partial out",
                stderr="AssertionError: bad",
                truncated=False,
                duration_ms=12,
                cwd=request.cwd,
            )
        if request.command == "hang_cmd":
            raise SandboxCommandTimeoutError(
                stdout="before timeout",
                stderr="still running",
                truncated=False,
                duration_ms=30000,
            )
        return SandboxExecResult(
            exit_code=0,
            stdout="ok\n",
            stderr="",
            truncated=False,
            duration_ms=7,
            cwd=request.cwd,
        )

    provider = FakeSandboxProvider(exec_handler=_exec_handler)
    registry, service, ctx = await _setup_tools(session_factory, provider)

    async def call_tool(name: str, args: dict[str, object]) -> dict[str, object]:
        result = await registry.executor.execute(
            ToolInvocation(
                tool_call_id=f"tc_{name}",
                name=name,
                arguments=json.dumps(args),
                index=0,
                context=ctx,
            )
        )
        assert result.success is True
        parsed: object = json.loads(result.content)
        assert isinstance(parsed, dict)
        return parsed

    try:
        # 1. write_file with code containing password/token identifiers
        code = "def auth(password: str, token: str) -> bool:\n    return bool(password)\n"
        w = await call_tool("write_file", {"path": "src/auth.py", "content": code})
        assert w == {
            "ok": True,
            "data": {
                "path": "src/auth.py",
                "bytes_written": len(code.encode("utf-8")),
            },
            "meta": {"sandbox_reset": False},
        }

        # 2. read_file preserves password/token verbatim so edit_file succeeds!
        r = await call_tool("read_file", {"path": "src/auth.py", "offset": 1, "limit": 10})
        assert r["ok"] is True
        assert r["meta"] == {"sandbox_reset": False}
        assert "1|def auth(password: str, token: str) -> bool:" in str(r["data"]["content"])  # type: ignore[index]

        # 3. edit_file replaces target cleanly
        e = await call_tool(
            "edit_file",
            {
                "path": "src/auth.py",
                "old_string": "return bool(password)",
                "new_string": "return bool(password and token)",
            },
        )
        assert e == {
            "ok": True,
            "data": {
                "path": "src/auth.py",
                "replacements": 1,
            },
            "meta": {"sandbox_reset": False},
        }

        # 4. glob finds src/auth.py
        g = await call_tool("glob", {"pattern": "**/*.py"})
        assert g["ok"] is True
        assert g["data"]["total_matches"] == 1  # type: ignore[index]
        assert g["meta"] == {"sandbox_reset": False}

        # 5. grep matches updated text
        gr = await call_tool("grep", {"pattern": "password and token"})
        assert gr["ok"] is True
        assert gr["data"]["total_matches"] == 1  # type: ignore[index]
        assert gr["meta"] == {"sandbox_reset": False}

        # 6. bash: exit_code=0 -> ok=True; non-zero exit -> ok=True; timeout -> ok=False
        b_ok = await call_tool("bash", {"command": "python3 src/auth.py"})
        assert b_ok["ok"] is True
        assert b_ok["data"]["exit_code"] == 0  # type: ignore[index]
        assert b_ok["meta"] == {"sandbox_reset": False}

        b_nonzero = await call_tool("bash", {"command": "fail_cmd"})
        assert b_nonzero["ok"] is True
        assert b_nonzero["data"]["exit_code"] == 2  # type: ignore[index]
        assert b_nonzero["data"]["stderr"] == "AssertionError: bad"  # type: ignore[index]

        b_timeout = await call_tool("bash", {"command": "hang_cmd"})
        assert b_timeout["ok"] is False
        assert b_timeout["error"]["code"] == "sandbox_command_timeout"  # type: ignore[index]
        assert b_timeout["error"]["details"]["stdout"] == "before timeout"  # type: ignore[index]

        # Path outside workspace returns structured ok=False envelope
        escape = await call_tool("read_file", {"path": "../../etc/passwd"})
        assert escape["ok"] is False
        assert escape["error"]["code"] == "path_outside_workspace"  # type: ignore[index]
    finally:
        await service.aclose()
