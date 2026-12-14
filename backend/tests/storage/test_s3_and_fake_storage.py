"""Unit tests for S3ObjectStorageProvider config/policy/error mapping and FakeObjectStorage."""

from __future__ import annotations

import json
from typing import Any

import pytest
from backend.app.common.config import StorageSettings
from backend.app.storage.contracts import CompletedUploadPart, StorageError, StorageErrorCode
from backend.app.storage.s3 import (
    S3ObjectStorageProvider,
    build_cors_configuration,
    build_public_read_bucket_policy,
    build_s3_client_config,
    map_botocore_error,
)
from backend.tests.support.fake_storage import FakeObjectStorage
from botocore.exceptions import ClientError


def test_build_s3_client_config_sets_s3v4_and_checksum_compat() -> None:
    path_settings = StorageSettings(force_path_style=True, request_timeout_seconds=15.0)
    cfg = build_s3_client_config(path_settings)
    assert cfg.signature_version == "s3v4"
    assert cfg.s3 == {"addressing_style": "path"}
    assert cfg.read_timeout == 15.0
    assert cfg.request_checksum_calculation == "when_required"
    assert cfg.response_checksum_validation == "when_required"

    virtual_settings = StorageSettings(force_path_style=False)
    vcfg = build_s3_client_config(virtual_settings)
    assert vcfg.s3 == {"addressing_style": "virtual"}


def test_build_bucket_policy_and_cors_expose_etag() -> None:
    policy_raw = build_public_read_bucket_policy(bucket="mera-files", key_prefix="files")
    policy = json.loads(policy_raw)
    assert policy["Version"] == "2012-10-17"
    assert policy["Statement"][0]["Action"] == ["s3:GetObject"]
    assert policy["Statement"][0]["Resource"] == ["arn:aws:s3:::mera-files/files/*"]

    cors = build_cors_configuration(["http://localhost:5173", "https://mera.example.com"])
    rule = cors["CORSRules"][0]
    assert rule["AllowedOrigins"] == ["http://localhost:5173", "https://mera.example.com"]
    assert "PUT" in rule["AllowedMethods"]
    assert "Content-Type" in rule["AllowedHeaders"]
    assert "ETag" in rule["ExposeHeaders"]


@pytest.mark.parametrize(
    ("code", "http_status", "expected"),
    [
        ("NoSuchKey", 404, StorageErrorCode.OBJECT_NOT_FOUND),
        ("404", 404, StorageErrorCode.OBJECT_NOT_FOUND),
        ("InvalidRange", 416, StorageErrorCode.INVALID_RANGE),
        ("NoSuchUpload", 404, StorageErrorCode.UPLOAD_NOT_FOUND),
        ("InvalidPart", 400, StorageErrorCode.INVALID_MULTIPART),
        ("InternalError", 500, StorageErrorCode.STORAGE_UNAVAILABLE),
    ],
)
def test_map_botocore_error_normalizes_codes(
    code: str,
    http_status: int,
    expected: StorageErrorCode,
) -> None:
    err = ClientError(
        {"Error": {"Code": code, "Message": "raw detail"}, "ResponseMetadata": {"HTTPStatusCode": http_status}},
        "TestOp",
    )
    mapped = map_botocore_error(err)
    assert mapped.code is expected


@pytest.mark.asyncio
async def test_s3_provider_presign_uses_presign_endpoint_and_omits_content_length() -> None:
    settings = StorageSettings(
        endpoint_url="http://minio:9000",
        presign_endpoint_url="https://upload.example.com",
        public_base_url="https://cdn.example.com",
        bucket="mera-files",
        force_path_style=True,
    )
    provider = S3ObjectStorageProvider(settings)
    try:
        target = await provider.presign_put_object(
            "files/2026/12/abc/video.mp4",
            content_type="video/mp4",
            expires_in=600,
        )
        assert target.url.startswith("https://upload.example.com/mera-files/files/2026/12/abc/video.mp4")
        assert target.headers == {"Content-Type": "video/mp4"}
        assert "content-length" not in target.url.lower()

        part_url = await provider.presign_upload_part(
            "files/2026/12/abc/video.mp4",
            upload_id="upload-123",
            part_number=2,
            expires_in=600,
        )
        assert part_url.startswith("https://upload.example.com/mera-files/files/2026/12/abc/video.mp4")
        assert "partNumber=2" in part_url
        assert "uploadId=upload-123" in part_url

        # Verify presign client is reused across subsequent calls rather than rebuilt per part.
        first_client = provider._cached_presign_client
        assert first_client is not None
        part_url_3 = await provider.presign_upload_part(
            "files/2026/12/abc/video.mp4",
            upload_id="upload-123",
            part_number=3,
            expires_in=600,
        )
        assert "partNumber=3" in part_url_3
        assert provider._cached_presign_client is first_client
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_fake_object_storage_single_multipart_range_and_abort() -> None:
    fake = FakeObjectStorage()

    # Single PUT simulation
    put_target = await fake.presign_put_object("files/a.txt", content_type="text/plain", expires_in=300)
    assert "files/a.txt" in put_target.url
    fake.simulate_browser_put("files/a.txt", b"hello world!", content_type="text/plain")
    head = await fake.head_object("files/a.txt")
    assert head is not None
    assert head.size_bytes == 12
    assert await fake.read_object_head("files/a.txt", max_bytes=5) == b"hello"

    # Range stream
    stream = await fake.open_object_stream("files/a.txt", byte_range=(6, 10))
    collected = bytearray()
    try:
        async for chunk in stream.chunks:
            collected.extend(chunk)
    finally:
        await stream.aclose()
    assert bytes(collected) == b"world"
    assert stream.content_length == 5
    assert stream.total_size == 12

    # Invalid range
    with pytest.raises(StorageError) as exc_info:
        await fake.open_object_stream("files/a.txt", byte_range=(100, 200))
    assert exc_info.value.code is StorageErrorCode.INVALID_RANGE

    # Multipart upload
    upload_id = await fake.create_multipart_upload("files/video.mp4", content_type="video/mp4")
    p1_url = await fake.presign_upload_part(
        "files/video.mp4", upload_id=upload_id, part_number=1, expires_in=300
    )
    assert "partNumber=1" in p1_url
    etag1 = fake.simulate_browser_upload_part("files/video.mp4", upload_id, 1, b"AAAA")
    etag2 = fake.simulate_browser_upload_part("files/video.mp4", upload_id, 2, b"BBBBCC")
    completed = await fake.complete_multipart_upload(
        "files/video.mp4",
        upload_id=upload_id,
        parts=[
            CompletedUploadPart(part_number=1, etag=etag1),
            CompletedUploadPart(part_number=2, etag=etag2),
        ],
    )
    assert completed.size_bytes == 10
    assert await fake.read_object_head("files/video.mp4", max_bytes=64) == b"AAAABBBBCC"

    # Abort idempotency + delete idempotency
    upload_id2 = await fake.create_multipart_upload("files/aborted.mp4", content_type="video/mp4")
    await fake.abort_multipart_upload("files/aborted.mp4", upload_id=upload_id2)
    await fake.abort_multipart_upload("files/aborted.mp4", upload_id=upload_id2)
    await fake.delete_object("files/a.txt")
    await fake.delete_object("files/a.txt")
    assert await fake.head_object("files/a.txt") is None
    assert len(fake.aborted_uploads) == 2

    # Keep unused typing import quiet if needed
    _unused: Any = None
    assert _unused is None
