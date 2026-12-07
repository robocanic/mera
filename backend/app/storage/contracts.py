"""Provider-neutral Object Storage Port contracts, domain models, and key helpers."""

from __future__ import annotations

import math
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from backend.app.storage.mime import sanitize_key_filename
from pydantic import BaseModel, ConfigDict, Field

_MAX_S3_MULTIPART_PARTS = 10_000
_MIN_S3_PART_SIZE_BYTES = 5 * 1024 * 1024
_MIB = 1024 * 1024


class StorageModel(BaseModel):
    """Immutable, strictly validated value crossing storage boundaries."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class StorageErrorCode(StrEnum):
    """Stable storage errors mapped at the Adapter boundary."""

    STORAGE_UNAVAILABLE = "storage_unavailable"
    OBJECT_NOT_FOUND = "object_not_found"
    INVALID_RANGE = "invalid_range"
    UPLOAD_NOT_FOUND = "upload_not_found"
    INVALID_MULTIPART = "invalid_multipart"


STORAGE_ERROR_MESSAGES: dict[StorageErrorCode, str] = {
    StorageErrorCode.STORAGE_UNAVAILABLE: (
        "Object storage is temporarily unavailable. Please retry."
    ),
    StorageErrorCode.OBJECT_NOT_FOUND: "The requested object does not exist.",
    StorageErrorCode.INVALID_RANGE: "The requested byte range cannot be satisfied.",
    StorageErrorCode.UPLOAD_NOT_FOUND: "The multipart upload session no longer exists.",
    StorageErrorCode.INVALID_MULTIPART: "The submitted multipart upload parts are invalid.",
}


class StorageError(RuntimeError):
    """Stable domain error raised by ObjectStorageProvider implementations."""

    def __init__(self, code: StorageErrorCode, message: str | None = None) -> None:
        safe_message = message or STORAGE_ERROR_MESSAGES[code]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class PresignedPutTarget(StorageModel):
    """Presigned direct HTTP PUT upload target."""

    url: str = Field(min_length=1)
    headers: dict[str, str] = Field(default_factory=dict)


class CompletedUploadPart(StorageModel):
    """One uploaded part identifier submitted to CompleteMultipartUpload."""

    part_number: int = Field(ge=1, le=_MAX_S3_MULTIPART_PARTS)
    etag: str = Field(min_length=1, max_length=256)


class ObjectHead(StorageModel):
    """Authoritative metadata returned by S3 HeadObject / PutObject / CompleteMultipartUpload."""

    size_bytes: int = Field(ge=0)
    etag: str = Field(min_length=1, max_length=128)
    content_type: str = Field(min_length=1, max_length=255)


@dataclass(slots=True)
class ObjectStream:
    """Async chunked byte stream opened from object storage."""

    content_length: int
    total_size: int
    content_type: str
    chunks: AsyncIterator[bytes]
    aclose: Callable[[], Awaitable[None]]


def build_object_key(
    *,
    key_prefix: str,
    filename: str,
    now: datetime,
    token_hex: str | None = None,
) -> str:
    """Build a high-entropy, non-enumerable S3 object key without tenant/session IDs."""
    prefix = key_prefix.strip("/") or "files"
    token = token_hex if token_hex is not None else secrets.token_hex(16)
    safe_name = sanitize_key_filename(filename)
    return f"{prefix}/{now.year:04d}/{now.month:02d}/{token}/{safe_name}"


def build_public_url(*, public_base_url: str, object_key: str) -> str:
    """Join configured public base URL and object key into a short direct URL."""
    base = public_base_url.rstrip("/")
    clean_key = object_key.lstrip("/")
    return f"{base}/{clean_key}"


def compute_multipart_plan(*, size_bytes: int, default_part_size: int) -> tuple[int, int]:
    """Compute (part_size, part_count) obeying S3 5 MiB min and 10,000 max part limits."""
    if size_bytes <= 0:
        return max(default_part_size, _MIN_S3_PART_SIZE_BYTES), 1
    part_size = max(default_part_size, _MIN_S3_PART_SIZE_BYTES)
    part_count = math.ceil(size_bytes / part_size)
    if part_count > _MAX_S3_MULTIPART_PARTS:
        min_needed = math.ceil(size_bytes / _MAX_S3_MULTIPART_PARTS)
        part_size = max(_MIN_S3_PART_SIZE_BYTES, math.ceil(min_needed / _MIB) * _MIB)
        part_count = math.ceil(size_bytes / part_size)
    return part_size, part_count


class ObjectStorageProvider(Protocol):
    """Provider-neutral async Port implemented by concrete S3/OSS adapters."""

    @property
    def provider_name(self) -> str: ...

    async def presign_put_object(
        self,
        key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> PresignedPutTarget: ...

    async def create_multipart_upload(
        self,
        key: str,
        *,
        content_type: str,
    ) -> str: ...

    async def presign_upload_part(
        self,
        key: str,
        *,
        upload_id: str,
        part_number: int,
        expires_in: int,
    ) -> str: ...

    async def complete_multipart_upload(
        self,
        key: str,
        *,
        upload_id: str,
        parts: Sequence[CompletedUploadPart],
    ) -> ObjectHead: ...

    async def abort_multipart_upload(
        self,
        key: str,
        *,
        upload_id: str,
    ) -> None: ...

    async def head_object(self, key: str) -> ObjectHead | None: ...

    async def read_object_head(self, key: str, *, max_bytes: int = 8_192) -> bytes: ...

    async def put_object(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
    ) -> ObjectHead: ...

    async def open_object_stream(
        self,
        key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectStream: ...

    async def delete_object(self, key: str) -> None: ...

    async def ensure_bucket(
        self,
        *,
        public_read: bool = False,
        cors_allowed_origins: Sequence[str] = (),
    ) -> None: ...

    async def aclose(self) -> None: ...
