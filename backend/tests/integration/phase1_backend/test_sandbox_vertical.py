"""Vertical HTTP + Agent Loop + SandboxService + real PG/Redis integration tests."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import pytest
from backend.app.common.config import SandboxSettings, Settings
from backend.app.db import create_session_factory, session_scope
from backend.app.main import create_app
from backend.app.sandbox.contracts import SandboxError, SandboxErrorCode
from backend.app.services import ConversationEventStore, RedisStreamId
from backend.tests.fakes.llm import (
    FakeChatModelAdapter,
    ScriptedStreamingChatModel,
    ScriptedTextResponse,
    ScriptedToolCall,
    ScriptedToolResponse,
)
from backend.tests.support.fake_sandbox import FakeSandboxProvider
from backend.tests.support.users import TEST_USER_PASSWORD, ensure_test_user
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = [pytest.mark.plan11, pytest.mark.asyncio]


async def _login(client: AsyncClient) -> None:
    origin = str(client.base_url).rstrip("/")
    client.headers["Origin"] = origin
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "test-user-1@example.com", "password": TEST_USER_PASSWORD},
    )
    assert resp.status_code == 200
    client.headers["X-CSRF-Token"] = str(resp.json()["csrf_token"])


async def _wait_for_done(redis: Redis, *, conversation_id: int, turn_id: int) -> None:
    store = ConversationEventStore(
        redis,
        conversation_id=conversation_id,
        turn_id=turn_id,
        event_ttl_seconds=86400,
    )
    cursor = RedisStreamId.parse("0-0")
    async with asyncio.timeout(10):
        while True:
            entries = await store.read_after(cursor, block_milliseconds=200)
            for entry in entries:
                cursor = entry.id
                if entry.event == "done" or entry.data == "[DONE]":
                    return


async def test_disabled_sandbox_registers_no_sandbox_tools(
    plan11_settings: Settings,
) -> None:
    app = create_app(plan11_settings)
    assert getattr(app.state, "sandbox_service", None) is None


async def test_vertical_sandbox_turn_reuse_readiness_and_delete_cleanup(
    plan11_settings: Settings,
    plan11_engine: AsyncEngine,
    plan11_redis: Redis,
) -> None:
    async with session_scope(create_session_factory(plan11_engine)) as session:
        await ensure_test_user(session, user_id=1, display_name="Sandbox Vertical User")

    fake_provider = FakeSandboxProvider()
    scripted_model = ScriptedStreamingChatModel(
        script=(
            # Turn 1 step 1: write_file + bash in SAME batch (barrier enforces 0 -> 1!)
            ScriptedToolResponse(
                message_id="msg_t1_s1",
                calls=(
                    ScriptedToolCall(
                        id="call_write",
                        name="write_file",
                        argument_fragments=(
                            json.dumps(
                                {
                                    "path": "calc.py",
                                    "content": "def f(password: str):\n    return 42\n",
                                }
                            ),
                        ),
                    ),
                    ScriptedToolCall(
                        id="call_bash",
                        name="bash",
                        argument_fragments=(json.dumps({"command": "python3 calc.py"}),),
                    ),
                ),
            ),
            # Turn 1 step 2: read_file + glob + grep in parallel
            ScriptedToolResponse(
                message_id="msg_t1_s2",
                calls=(
                    ScriptedToolCall(
                        id="call_read",
                        name="read_file",
                        argument_fragments=(
                            json.dumps({"path": "calc.py", "offset": 1, "limit": 10}),
                        ),
                    ),
                    ScriptedToolCall(
                        id="call_glob",
                        name="glob",
                        argument_fragments=(json.dumps({"pattern": "*.py"}),),
                    ),
                    ScriptedToolCall(
                        id="call_grep",
                        name="grep",
                        argument_fragments=(json.dumps({"pattern": "return 42"}),),
                    ),
                ),
            ),
            ScriptedTextResponse(message_id="msg_t1_final", chunks=("Done turn 1",)),
            # Turn 2: edit_file reuses the same conversation sandbox
            ScriptedToolResponse(
                message_id="msg_t2_s1",
                calls=(
                    ScriptedToolCall(
                        id="call_edit",
                        name="edit_file",
                        argument_fragments=(
                            json.dumps(
                                {
                                    "path": "calc.py",
                                    "old_string": "return 42",
                                    "new_string": "return 99",
                                }
                            ),
                        ),
                    ),
                ),
            ),
            ScriptedTextResponse(message_id="msg_t2_final", chunks=("Done turn 2",)),
        )
    )

    enabled_settings = plan11_settings.model_copy(
        update={
            "sandbox": SandboxSettings(
                enabled=True,
                reaper_interval_seconds=60,
            )
        }
    )
    app = create_app(
        enabled_settings,
        provider_adapter=FakeChatModelAdapter(scripted_model),
        sandbox_provider=fake_provider,
    )

    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url=str(enabled_settings.application.base_url),
        ) as client:
            await _login(client)

            # Readiness remains 200 even if sandbox provider fails create.
            fake_provider.fail_create_error = SandboxError(SandboxErrorCode.SANDBOX_UNAVAILABLE)
            ready = await client.get("/api/v1/health/ready")
            assert ready.status_code == 200
            fake_provider.fail_create_error = None

            # Turn 1: create conversation and run 5 sandbox tools
            create_resp = await client.post(
                "/api/v1/conversations",
                json={"content": "Run sandbox workflow", "client_message_id": str(uuid4())},
            )
            assert create_resp.status_code == 202
            body = create_resp.json()
            conv_id = int(body["conversation"]["id"])
            turn1_id = int(body["turn"]["id"])
            await _wait_for_done(plan11_redis, conversation_id=conv_id, turn_id=turn1_id)

            assert len(fake_provider.created_specs) == 1
            live_id = next(iter(fake_provider.live_sandboxes.keys()))

            # Turn 2: edit_file reuses the exact same sandbox (still 1 create total)
            msg_resp = await client.post(
                "/api/v1/conversations",
                json={
                    "conversation_id": str(conv_id),
                    "content": "Update return value",
                    "client_message_id": str(uuid4()),
                },
            )
            assert msg_resp.status_code == 202
            turn2_id = int(msg_resp.json()["turn"]["id"])
            await _wait_for_done(plan11_redis, conversation_id=conv_id, turn_id=turn2_id)

            assert len(fake_provider.created_specs) == 1
            assert fake_provider.live_sandboxes[live_id].files["/workspace/calc.py"] == (
                b"def f(password: str):\n    return 99\n"
            )

            # Verify persisted tool messages in turn 1 include read_file verbatim code
            msgs_resp = await client.get(
                f"/api/v1/conversations/{conv_id}/messages",
                params={"turn_id": str(turn1_id)},
            )
            assert msgs_resp.status_code == 200
            tool_contents = [
                json.loads(m["content"])
                for m in msgs_resp.json()["items"]
                if m["role"] == "tool"
            ]
            assert all(item["ok"] is True and "data" in item for item in tool_contents)
            assert any(
                "password: str" in str(item["data"].get("content", ""))
                for item in tool_contents
                if isinstance(item.get("data"), dict)
            )

            # Delete conversation -> atomically marks destroyed and destroys remote sandbox
            del_resp = await client.delete(f"/api/v1/conversations/{conv_id}")
            assert del_resp.status_code == 204
            if app.state.sandbox_service._cleanup_tasks:
                await asyncio.wait(tuple(app.state.sandbox_service._cleanup_tasks), timeout=5.0)
            assert live_id in fake_provider.destroyed_ids
            assert fake_provider.live_sandboxes == {}

            async with plan11_engine.connect() as conn:
                status = await conn.scalar(
                    text("SELECT sandbox_status FROM sandboxes WHERE conversation_id = :cid"),
                    {"cid": conv_id},
                )
                assert status == "destroyed"

    # Lifespan shutdown calls provider.aclose() cleanly
    assert fake_provider.aclose_count == 1
