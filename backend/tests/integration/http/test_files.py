"""HTTP integration tests for direct-to-S3 File uploads, Range streaming, CSP, and disabled mode."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
import pytest_asyncio
from backend.app.common.config import Settings, StorageSettings
from backend.app.db import AsyncSessionFactory
from backend.app.services.files import FileService
from backend.tests.support.fake_storage import FakeObjectStorage
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import AnyHttpUrl, SecretStr

pytestmark = pytest.mark.asyncio


_MIB = 1024 * 1024


def _enabled_storage_settings(
    *,
    max_upload_bytes: int = 12 * _MIB,
    multipart_threshold_bytes: int = 5 * _MIB,
    multipart_part_size_bytes: int = 5 * _MIB,
) -> StorageSettings:
    return StorageSettings(
        enabled=True,
        bucket="mera-test-files",
        endpoint_url=AnyHttpUrl("http://127.0.0.1:9000"),
        public_base_url=AnyHttpUrl("https://cdn.example.com"),
        access_key_id=SecretStr("test-key"),
        secret_access_key=SecretStr("test-secret"),
        max_upload_bytes=max_upload_bytes,
        multipart_threshold_bytes=multipart_threshold_bytes,
        multipart_part_size_bytes=multipart_part_size_bytes,
        max_attachments_per_message=5,
    )


def _extract_object_key(upload_url: str, *, bucket: str) -> str:
    parsed = urlparse(upload_url)
    prefix = f"/{bucket}/"
    assert parsed.path.startswith(prefix), f"Unexpected upload URL path: {parsed.path}"
    return parsed.path.removeprefix(prefix)


@pytest.fixture
def fake_storage() -> FakeObjectStorage:
    return FakeObjectStorage(base_url="https://storage.test/mera-test-files")


@pytest_asyncio.fixture
async def files_app(
    http_app: FastAPI,
    http_session_factory: AsyncSessionFactory,
    fake_storage: FakeObjectStorage,
) -> AsyncIterator[FastAPI]:
    storage_settings = _enabled_storage_settings()
    service = FileService(
        session_factory=http_session_factory,
        storage=fake_storage,
        settings=storage_settings,
        now_fn=lambda: datetime(2026, 12, 7, 9, 0, tzinfo=UTC),
    )
    existing_settings: Settings = http_app.state.settings
    http_app.state.settings = existing_settings.model_copy(update={"storage": storage_settings})
    http_app.state.file_service = service
    yield http_app
    await service.aclose()


@pytest_asyncio.fixture
async def files_client(files_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=files_app),
        base_url="http://testserver",
        headers={"Origin": "http://127.0.0.1:8000"},
    ) as client:
        registered = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "files-owner@example.com",
                "display_name": "Files Owner",
                "password": "correct horse battery staple",
            },
        )
        assert registered.status_code == 201
        client.headers["X-CSRF-Token"] = registered.json()["csrf_token"]
        yield client


@pytest_asyncio.fixture
async def second_user_client(files_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=files_app),
        base_url="http://testserver",
        headers={"Origin": "http://127.0.0.1:8000"},
    ) as client:
        registered = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "files-other@example.com",
                "display_name": "Other User",
                "password": "correct horse battery staple",
            },
        )
        assert registered.status_code == 201
        client.headers["X-CSRF-Token"] = registered.json()["csrf_token"]
        yield client


async def test_single_put_upload_bind_list_and_content_security_headers(
    files_client: AsyncClient,
    second_user_client: AsyncClient,
    fake_storage: FakeObjectStorage,
) -> None:
    bootstrap = await files_client.get("/api/v1/bootstrap")
    assert bootstrap.status_code == 200
    assert bootstrap.json()["config"]["storage_enabled"] is True

    init_resp = await files_client.post(
        "/api/v1/files/uploads",
        json={
            "filename": "report.html",
            "size_bytes": 40,
            "content_type": "text/plain",
        },
    )
    assert init_resp.status_code == 201
    init_body = init_resp.json()
    assert init_body["mode"] == "single"
    file_id = init_body["file_id"]
    object_key = _extract_object_key(init_body["upload_url"], bucket="mera-test-files")

    # Before complete, /content and GET /files/{id} must return 404
    assert (await files_client.get(f"/api/v1/files/{file_id}")).status_code == 404
    assert (await files_client.get(f"/api/v1/files/{file_id}/content")).status_code == 404

    # Simulate direct browser PUT with actual HTML bytes (sniffed even though declared text/plain)
    html_payload = b"<!doctype html><html><body>Hi</body></html>"
    fake_storage.simulate_browser_put(
        object_key,
        html_payload,
        content_type="text/plain",
    )

    complete_resp = await files_client.post(f"/api/v1/files/{file_id}/complete", json={})
    assert complete_resp.status_code == 200
    completed = complete_resp.json()
    assert completed["id"] == file_id
    assert completed["mime_type"] == "text/html"
    assert completed["size_bytes"] == len(html_payload)
    assert completed["sha256"] is None
    assert completed["content_url"] == f"/api/v1/files/{file_id}/content"
    assert completed["url"].startswith("https://cdn.example.com/")

    # Submit file-only message (blank content allowed when file_ids non-empty)
    submit_resp = await files_client.post(
        "/api/v1/conversations",
        json={
            "content": "",
            "client_message_id": str(uuid4()),
            "file_ids": [file_id],
        },
    )
    assert submit_resp.status_code == 202
    submit_body = submit_resp.json()
    conv_id = submit_body["conversation"]["id"]
    assert submit_body["conversation"]["title"] == "附件：report.html"
    assert len(submit_body["turn"]["user_message"]["attachments"]) == 1
    assert submit_body["turn"]["user_message"]["attachments"][0]["id"] == file_id
    assert submit_body["turn"]["artifacts"] == []

    # Conversation files listing
    list_resp = await files_client.get(f"/api/v1/conversations/{conv_id}/files")
    assert list_resp.status_code == 200
    assert [item["id"] for item in list_resp.json()["items"]] == [file_id]

    # Deleting bound file while conversation turn is running -> 409 conflict
    del_busy = await files_client.delete(f"/api/v1/files/{file_id}")
    assert del_busy.status_code == 409
    assert del_busy.json()["error"]["code"] == "conversation_agent_busy"

    # Cross-user access -> 404
    assert (await second_user_client.get(f"/api/v1/files/{file_id}")).status_code == 404
    assert (await second_user_client.get(f"/api/v1/files/{file_id}/content")).status_code == 404
    assert (await second_user_client.delete(f"/api/v1/files/{file_id}")).status_code == 404

    # Content security headers for untrusted HTML
    content_resp = await files_client.get(f"/api/v1/files/{file_id}/content")
    assert content_resp.status_code == 200
    assert content_resp.content == html_payload
    assert content_resp.headers["x-content-type-options"] == "nosniff"
    assert content_resp.headers["cache-control"] == "private, no-store"
    assert content_resp.headers["accept-ranges"] == "bytes"
    assert content_resp.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert content_resp.headers["content-disposition"].startswith("inline;")

    attachment_resp = await files_client.get(
        f"/api/v1/files/{file_id}/content?disposition=attachment"
    )
    assert attachment_resp.status_code == 200
    assert attachment_resp.headers["content-disposition"].startswith("attachment;")


async def test_multipart_big_video_upload_range_streaming_and_tiered_csp(
    files_client: AsyncClient,
    fake_storage: FakeObjectStorage,
) -> None:
    video_bytes = b"\x00\x00\x00\x18ftypmp42" + (b"V" * (6 * _MIB))
    init_resp = await files_client.post(
        "/api/v1/files/uploads",
        json={
            "filename": "demo.mp4",
            "size_bytes": len(video_bytes),
            "content_type": "video/mp4",
        },
    )
    assert init_resp.status_code == 201
    init_body = init_resp.json()
    assert init_body["mode"] == "multipart"
    assert init_body["part_count"] == 2
    file_id = init_body["file_id"]

    # Refresh parts endpoint
    refresh_resp = await files_client.post(
        f"/api/v1/files/{file_id}/upload-parts",
        json={"part_numbers": [1, 2]},
    )
    assert refresh_resp.status_code == 200
    assert [p["part_number"] for p in refresh_resp.json()["parts"]] == [1, 2]

    # Simulate uploading all parts directly to Fake S3
    part_size = init_body["part_size"]
    completed_parts: list[dict[str, object]] = []
    for part in init_body["parts"]:
        part_no = part["part_number"]
        parsed = urlparse(part["upload_url"])
        upload_id = parse_qs(parsed.query)["uploadId"][0]
        obj_key = _extract_object_key(part["upload_url"], bucket="mera-test-files")
        start = (part_no - 1) * part_size
        chunk = video_bytes[start : start + part_size]
        etag = fake_storage.simulate_browser_upload_part(obj_key, upload_id, part_no, chunk)
        completed_parts.append({"part_number": part_no, "etag": etag})

    complete_resp = await files_client.post(
        f"/api/v1/files/{file_id}/complete",
        json={"parts": completed_parts},
    )
    assert complete_resp.status_code == 200
    assert complete_resp.json()["mime_type"] == "video/mp4"
    assert complete_resp.json()["size_bytes"] == len(video_bytes)

    # HTTP Range 206 streaming + safe media CSP
    range_resp = await files_client.get(
        f"/api/v1/files/{file_id}/content",
        headers={"Range": "bytes=0-15"},
    )
    assert range_resp.status_code == 206
    assert range_resp.content == video_bytes[:16]
    assert range_resp.headers["content-range"] == f"bytes 0-15/{len(video_bytes)}"
    assert range_resp.headers["content-length"] == "16"
    assert "media-src 'self'" in range_resp.headers["content-security-policy"]
    assert "frame-ancestors 'self'" in range_resp.headers["content-security-policy"]

    # Unsatisfiable Range -> 416
    bad_range = await files_client.get(
        f"/api/v1/files/{file_id}/content",
        headers={"Range": f"bytes={len(video_bytes) + 100}-"},
    )
    assert bad_range.status_code == 416
    assert bad_range.json()["error"]["code"] == "invalid_file_range"

    # Staging file can be deleted cleanly -> 204
    deleted = await files_client.delete(f"/api/v1/files/{file_id}")
    assert deleted.status_code == 204
    assert (await files_client.get(f"/api/v1/files/{file_id}")).status_code == 404


async def test_security_csrf_oversize_tamper_and_mime_csp(
    files_client: AsyncClient,
    fake_storage: FakeObjectStorage,
) -> None:
    # Missing/bad CSRF on mutating routes -> 403
    no_csrf = await files_client.post(
        "/api/v1/files/uploads",
        json={"filename": "a.txt", "size_bytes": 5},
        headers={"X-CSRF-Token": "invalid-csrf"},
    )
    assert no_csrf.status_code == 403

    # Oversize init -> 413
    too_big = await files_client.post(
        "/api/v1/files/uploads",
        json={"filename": "huge.bin", "size_bytes": 15 * _MIB},
    )
    assert too_big.status_code == 413
    assert too_big.json()["error"]["code"] == "file_too_large"

    # Tampered oversize PUT discovered at complete -> 413 and remote object deleted
    init_resp = await files_client.post(
        "/api/v1/files/uploads",
        json={"filename": "sneaky.bin", "size_bytes": 10},
    )
    assert init_resp.status_code == 201
    file_id = init_resp.json()["file_id"]
    key = _extract_object_key(init_resp.json()["upload_url"], bucket="mera-test-files")
    fake_storage.simulate_browser_put(key, b"x" * (12 * _MIB + 5))

    complete_resp = await files_client.post(f"/api/v1/files/{file_id}/complete", json={})
    assert complete_resp.status_code == 413
    assert complete_resp.json()["error"]["code"] == "file_too_large"
    assert await fake_storage.head_object(key) is None

    # SVG gets untrusted sandbox CSP, PDF gets safe media/PDF CSP
    for filename, payload, expected_csp_sub in (
        ("icon.svg", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "sandbox"),
        ("doc.pdf", b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n", "object-src 'self'"),
    ):
        init = await files_client.post(
            "/api/v1/files/uploads",
            json={"filename": filename, "size_bytes": len(payload)},
        )
        fid = init.json()["file_id"]
        obj_key = _extract_object_key(init.json()["upload_url"], bucket="mera-test-files")
        fake_storage.simulate_browser_put(obj_key, payload)
        assert (await files_client.post(f"/api/v1/files/{fid}/complete", json={})).status_code == 200
        resp = await files_client.get(f"/api/v1/files/{fid}/content")
        assert resp.status_code == 200
        assert expected_csp_sub in resp.headers["content-security-policy"]


async def test_storage_disabled_returns_503_on_all_file_routes_and_file_submit(
    http_client: AsyncClient,
) -> None:
    # Default http_client has storage.enabled = False and no app.state.file_service
    bootstrap = await http_client.get("/api/v1/bootstrap")
    assert bootstrap.status_code == 200
    assert bootstrap.json()["config"]["storage_enabled"] is False

    for method, path, payload in (
        ("POST", "/api/v1/files/uploads", {"filename": "a.txt", "size_bytes": 1}),
        ("POST", "/api/v1/files/1/upload-parts", {"part_numbers": [1]}),
        ("POST", "/api/v1/files/1/complete", {}),
        ("GET", "/api/v1/conversations/1/files", None),
        ("GET", "/api/v1/files/1", None),
        ("GET", "/api/v1/files/1/content", None),
        ("DELETE", "/api/v1/files/1", None),
        (
            "POST",
            "/api/v1/conversations",
            {"content": "with file", "client_message_id": str(uuid4()), "file_ids": ["1"]},
        ),
    ):
        resp = await http_client.request(method, path, json=payload)
        assert resp.status_code == 503, f"{method} {path} returned {resp.status_code}"
        assert resp.json()["error"]["code"] == "storage_disabled"
