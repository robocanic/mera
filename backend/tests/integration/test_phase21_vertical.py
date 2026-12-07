"""Full Phase 2.1 backend vertical integration tests against real PostgreSQL and real Redis."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Iterator
from urllib.parse import urlparse
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from backend.app.common.config import SandboxSettings, Settings, StorageSettings
from backend.app.db import FileRepository, create_session_factory, read_only_scope
from backend.app.main import create_app
from backend.app.schemas import AgentEventEnvelope, AgentEventType, FileCreatedData
from backend.tests.fakes.llm import (
    FakeChatModelAdapter,
    ScriptedStreamingChatModel,
    ScriptedTextResponse,
    ScriptedToolCall,
    ScriptedToolResponse,
    ScriptedUsage,
)
from backend.tests.support.fake_sandbox import FakeSandboxProvider
from backend.tests.support.fake_storage import FakeObjectStorage
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import HumanMessage
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

_DEFAULT_TEST_DB_URL = "postgresql+asyncpg://mera:mera@127.0.0.1:5432/mera_test"


@pytest.fixture(scope="module")
def vertical_database_url() -> Iterator[str]:
    url = os.environ.get("MERA_TEST_DATABASE_URL", _DEFAULT_TEST_DB_URL)
    database_name = make_url(url).database or ""
    if "test" not in database_name.lower():
        raise RuntimeError("MERA_TEST_DATABASE_URL must name a dedicated test database")
    alembic_config = Config("backend/alembic.ini")
    alembic_config.set_main_option("sqlalchemy.url", url)
    command.upgrade(alembic_config, "head")
    yield url


@pytest_asyncio.fixture(autouse=True)
async def clean_vertical_state(
    vertical_database_url: str,
    settings: Settings,
) -> AsyncIterator[None]:
    engine = create_async_engine(vertical_database_url, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE files, sandboxes, turns, messages, conversations, users "
                "RESTART IDENTITY CASCADE"
            )
        )
    redis = Redis.from_url(str(settings.redis.url), decode_responses=True)
    await redis.flushdb()
    yield
    await redis.flushdb()
    await redis.aclose()
    await engine.dispose()


def _extract_object_key(upload_url: str, *, bucket: str) -> str:
    parsed = urlparse(upload_url)
    prefix = f"/{bucket}/"
    assert parsed.path.startswith(prefix)
    return parsed.path.removeprefix(prefix)


async def _wait_for_turn_completed(
    client: AsyncClient,
    *,
    conversation_id: str,
    turn_id: str,
) -> dict[str, object]:
    for _ in range(100):
        resp = await client.get(f"/api/v1/conversations/{conversation_id}/turns/{turn_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["turn_status"] in {"completed", "failed"}:
            return body
        await asyncio.sleep(0.05)
    raise AssertionError("Turn did not reach a terminal state in time")


async def test_phase21_full_vertical_upload_tool_sse_hydration_and_delete(
    settings: Settings,
    vertical_database_url: str,
) -> None:
    fake_storage = FakeObjectStorage(base_url="https://storage.test/mera-vertical")
    fake_sandbox = FakeSandboxProvider()

    scripted_model = ScriptedStreamingChatModel(
        script=(
            ScriptedToolResponse(
                message_id="msg-step-1",
                calls=(
                    ScriptedToolCall(
                        id="call_write_1",
                        name="write_file",
                        argument_fragments=(
                            json.dumps(
                                {
                                    "path": "outputs/report.html",
                                    "content": "<!doctype html><html><body><h1>Sales</h1></body></html>",
                                }
                            ),
                        ),
                    ),
                    ScriptedToolCall(
                        id="call_persist_1",
                        name="persist_and_show_file",
                        argument_fragments=(
                            json.dumps({"path": "outputs/report.html"}),
                        ),
                    ),
                ),
                usage=ScriptedUsage(input_tokens=50, output_tokens=20),
            ),
            ScriptedTextResponse(
                message_id="msg-step-2",
                chunks=("已为您生成并展示 ", "report.html。"),
                usage=ScriptedUsage(input_tokens=60, output_tokens=15),
            ),
        )
    )

    configured = settings.model_copy(
        update={
            "database": settings.database.model_copy(
                update={"url": PostgresDsn(vertical_database_url)}
            ),
            "sandbox": SandboxSettings(enabled=True),
            "storage": StorageSettings(
                enabled=True,
                bucket="mera-vertical",
                endpoint_url=AnyHttpUrl("http://127.0.0.1:9000"),
                public_base_url=AnyHttpUrl("https://cdn.example.com"),
                access_key_id=SecretStr("test-key"),
                secret_access_key=SecretStr("test-secret"),
                auto_create_bucket=True,
                reaper_interval_seconds=300,
            ),
        }
    )

    app: FastAPI = create_app(
        configured,
        provider_adapter=FakeChatModelAdapter(scripted_model),
        sandbox_provider=fake_sandbox,
        storage_provider=fake_storage,
    )

    async with app.router.lifespan_context(app):
        # Dev auto_create_bucket invoked ensure_bucket once during lifespan startup
        assert fake_storage.ensure_bucket_calls == 1

        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Origin": "http://127.0.0.1:8000"},
        ) as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "email": "vertical@example.com",
                    "display_name": "Vertical User",
                    "password": "correct horse battery staple",
                },
            )
            assert reg.status_code == 201
            client.headers["X-CSRF-Token"] = reg.json()["csrf_token"]
            assert reg.json()["config"]["storage_enabled"] is True

            # 1) Direct-to-S3 upload init -> browser PUT -> complete
            csv_bytes = b"region,amount\nnorth,100\nsouth,250\n"
            init_resp = await client.post(
                "/api/v1/files/uploads",
                json={
                    "filename": "sales.csv",
                    "size_bytes": len(csv_bytes),
                    "content_type": "text/csv",
                },
            )
            assert init_resp.status_code == 201
            upload_id = init_resp.json()["file_id"]
            upload_key = _extract_object_key(
                init_resp.json()["upload_url"], bucket="mera-vertical"
            )
            fake_storage.simulate_browser_put(
                upload_key, csv_bytes, content_type="text/csv"
            )
            complete_resp = await client.post(
                f"/api/v1/files/{upload_id}/complete", json={}
            )
            assert complete_resp.status_code == 200
            upload_public_url = complete_resp.json()["url"]

            # 2) Submit draft conversation with file_ids and blank content
            submit_resp = await client.post(
                "/api/v1/conversations",
                json={
                    "content": "",
                    "client_message_id": str(uuid4()),
                    "file_ids": [upload_id],
                },
            )
            assert submit_resp.status_code == 202
            conv_id = submit_resp.json()["conversation"]["id"]
            turn_id = submit_resp.json()["turn"]["id"]

            # 3) Wait for Agent loop completion (write_file -> persist_and_show_file -> final reply)
            turn_detail = await _wait_for_turn_completed(
                client, conversation_id=conv_id, turn_id=turn_id
            )
            assert turn_detail["turn_status"] == "completed"

            # Verify LLM observed <attached_files> with the uploaded file's public URL
            assert len(scripted_model.observed_messages) == 2
            first_call_humans = [
                m for m in scripted_model.observed_messages[0] if isinstance(m, HumanMessage)
            ]
            assert len(first_call_humans) == 1
            human_text = first_call_humans[0].content
            assert isinstance(human_text, str)
            assert "<attached_files>" in human_text
            assert upload_public_url in human_text
            assert "sales.csv" in human_text

            # 4) Verify Turn hydration: user_message.attachments & turn.artifacts + DB message_id backfill
            assert turn_detail["user_message"]["content"] == ""  # PG message content unmutated
            assert len(turn_detail["user_message"]["attachments"]) == 1
            assert turn_detail["user_message"]["attachments"][0]["id"] == upload_id
            assert len(turn_detail["artifacts"]) == 1
            artifact = turn_detail["artifacts"][0]
            artifact_id = artifact["id"]
            assert artifact["filename"] == "report.html"
            assert artifact["tool_call_id"] == "call_persist_1"
            assert artifact["message_id"] is not None
            assert artifact["mime_type"] == "text/html"
            assert artifact["sha256"] is not None

            # Confirm files.message_id matches the persist_and_show_file tool message in step messages
            steps_resp = await client.get(
                f"/api/v1/conversations/{conv_id}/messages?turn_id={turn_id}"
            )
            assert steps_resp.status_code == 200
            persist_tool_msgs = [
                m
                for m in steps_resp.json()["items"]
                if m["role"] == "tool" and m["tool_call_id"] == "call_persist_1"
            ]
            assert len(persist_tool_msgs) == 1
            assert artifact["message_id"] == persist_tool_msgs[0]["id"]

            # 5) Verify SSE event stream persisted agent.file.created right after agent.tool.completed
            sse_resp = await client.get(
                f"/api/v1/conversations/{conv_id}/turns/{turn_id}/events"
            )
            assert sse_resp.status_code == 200
            agent_events: list[AgentEventEnvelope] = []
            for raw_line in sse_resp.text.splitlines():
                if not raw_line.startswith("data: "):
                    continue
                payload_str = raw_line.removeprefix("data: ").strip()
                if payload_str == "[DONE]":
                    continue
                parsed = json.loads(payload_str)
                if "schema_version" in parsed:
                    agent_events.append(AgentEventEnvelope.model_validate(parsed))

            event_types = [e.type for e in agent_events]
            assert AgentEventType.FILE_CREATED in event_types
            fc_idx = event_types.index(AgentEventType.FILE_CREATED)
            assert agent_events[fc_idx - 1].type is AgentEventType.TOOL_COMPLETED
            fc_data = agent_events[fc_idx].data
            assert isinstance(fc_data, FileCreatedData)
            assert fc_data.tool_call_id == "call_persist_1"
            assert fc_data.file.id == artifact_id
            assert fc_data.file.message_id == persist_tool_msgs[0]["id"]

            # 6) Verify conversation files listing & secure content endpoint (CSP + Range)
            all_files = await client.get(f"/api/v1/conversations/{conv_id}/files")
            assert all_files.status_code == 200
            assert {item["id"] for item in all_files.json()["items"]} == {
                upload_id,
                artifact_id,
            }

            only_artifacts = await client.get(
                f"/api/v1/conversations/{conv_id}/files?kind=artifact"
            )
            assert [item["id"] for item in only_artifacts.json()["items"]] == [artifact_id]

            content_resp = await client.get(
                f"/api/v1/files/{artifact_id}/content",
                headers={"Range": "bytes=0-14"},
            )
            assert content_resp.status_code == 206
            assert content_resp.content == b"<!doctype html>"
            assert content_resp.headers["content-security-policy"] == "default-src 'none'; sandbox"
            assert content_resp.headers["x-content-type-options"] == "nosniff"

            # 7) Delete conversation -> soft-deletes both files and deletes S3 objects
            del_conv = await client.delete(f"/api/v1/conversations/{conv_id}")
            assert del_conv.status_code == 204
            for _ in range(50):
                if not fake_storage.stored_keys:
                    break
                await asyncio.sleep(0.02)
            assert fake_storage.stored_keys == frozenset()

            # Confirm DB rows marked deleted
            engine = create_async_engine(vertical_database_url, pool_pre_ping=True)
            try:
                async with read_only_scope(create_session_factory(engine)) as session:
                    repo = FileRepository(session)
                    assert await repo.get_normal_for_user(1, int(upload_id)) is None
                    assert await repo.get_normal_for_user(1, int(artifact_id)) is None
            finally:
                await engine.dispose()


async def test_storage_disabled_boots_cleanly_without_file_service_or_tool(
    settings: Settings,
    vertical_database_url: str,
) -> None:
    configured = settings.model_copy(
        update={
            "database": settings.database.model_copy(
                update={"url": PostgresDsn(vertical_database_url)}
            ),
            "storage": StorageSettings(enabled=False),
        }
    )
    app = create_app(configured)
    async with app.router.lifespan_context(app):
        assert app.state.file_service is None
        assert app.state.ready is True
