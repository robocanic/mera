"""Deterministic in-memory ObjectStorageProvider test double."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field

from backend.app.storage.contracts import (
    CompletedUploadPart,
    ObjectHead,
    ObjectStream,
    PresignedPutTarget,
    StorageError,
    StorageErrorCode,
)


@dataclass(slots=True)
class _StoredObject:
    data: bytes
    content_type: str
    etag: str


@dataclass(slots=True)
class _MultipartSession:
    key: str
    content_type: str
    parts: dict[int, tuple[bytes, str]] = field(default_factory=dict)


class FakeObjectStorage:
    """In-memory ObjectStorageProvider supporting single PUT, multipart, Range, and fault injection."""

    def __init__(self, *, base_url: str = "https://storage.test/mera-files") -> None:
        self._base_url = base_url.rstrip("/")
        self._objects: dict[str, _StoredObject] = {}
        self._multiparts: dict[str, _MultipartSession] = {}
        self._next_upload_seq = 1
        self.fail_put: bool = False
        self.fail_delete: bool = False
        self.fail_head: bool = False
        self.fail_multipart: bool = False
        self.deleted_keys: list[str] = []
        self.aborted_uploads: list[tuple[str, str]] = []
        self.put_calls: list[str] = []
        self.ensure_bucket_calls: int = 0
        self.closed: bool = False

    @property
    def provider_name(self) -> str:
        return "s3"

    @property
    def stored_keys(self) -> frozenset[str]:
        return frozenset(self._objects.keys())

    def _compute_etag(self, data: bytes) -> str:
        return f'"{hashlib.md5(data, usedforsecurity=False).hexdigest()}"'

    def simulate_browser_put(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> ObjectHead:
        etag = self._compute_etag(data)
        self._objects[key] = _StoredObject(data=data, content_type=content_type, etag=etag)
        return ObjectHead(size_bytes=len(data), etag=etag, content_type=content_type)

    def simulate_browser_upload_part(
        self,
        key: str,
        upload_id: str,
        part_number: int,
        data: bytes,
    ) -> str:
        session = self._multiparts.get(upload_id)
        if session is None or session.key != key:
            raise StorageError(StorageErrorCode.UPLOAD_NOT_FOUND)
        etag = self._compute_etag(data)
        session.parts[part_number] = (data, etag)
        return etag

    async def presign_put_object(
        self,
        key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> PresignedPutTarget:
        if self.fail_put:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        return PresignedPutTarget(
            url=f"{self._base_url}/{key}?X-Amz-Expires={expires_in}&X-Amz-Signature=fake",
            headers={"Content-Type": content_type},
        )

    async def create_multipart_upload(
        self,
        key: str,
        *,
        content_type: str,
    ) -> str:
        if self.fail_multipart:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        upload_id = f"fake-upload-{self._next_upload_seq}"
        self._next_upload_seq += 1
        self._multiparts[upload_id] = _MultipartSession(key=key, content_type=content_type)
        return upload_id

    async def presign_upload_part(
        self,
        key: str,
        *,
        upload_id: str,
        part_number: int,
        expires_in: int,
    ) -> str:
        if self.fail_multipart:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        session = self._multiparts.get(upload_id)
        if session is None or session.key != key:
            raise StorageError(StorageErrorCode.UPLOAD_NOT_FOUND)
        return (
            f"{self._base_url}/{key}?uploadId={upload_id}&partNumber={part_number}"
            f"&X-Amz-Expires={expires_in}&X-Amz-Signature=fake"
        )

    async def complete_multipart_upload(
        self,
        key: str,
        *,
        upload_id: str,
        parts: Sequence[CompletedUploadPart],
    ) -> ObjectHead:
        if self.fail_multipart:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        session = self._multiparts.get(upload_id)
        if session is None or session.key != key:
            raise StorageError(StorageErrorCode.UPLOAD_NOT_FOUND)
        if not parts:
            raise StorageError(StorageErrorCode.INVALID_MULTIPART)
        ordered = sorted(parts, key=lambda p: p.part_number)
        combined = bytearray()
        for part in ordered:
            stored = session.parts.get(part.part_number)
            if stored is None or stored[1].strip('"') != part.etag.strip('"'):
                raise StorageError(StorageErrorCode.INVALID_MULTIPART)
            combined.extend(stored[0])
        raw = bytes(combined)
        etag = f'"{hashlib.md5(raw, usedforsecurity=False).hexdigest()}-{len(ordered)}"'
        self._objects[key] = _StoredObject(
            data=raw,
            content_type=session.content_type,
            etag=etag,
        )
        del self._multiparts[upload_id]
        return ObjectHead(size_bytes=len(raw), etag=etag, content_type=session.content_type)

    async def abort_multipart_upload(
        self,
        key: str,
        *,
        upload_id: str,
    ) -> None:
        if self.fail_delete:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        self.aborted_uploads.append((key, upload_id))
        self._multiparts.pop(upload_id, None)

    async def head_object(self, key: str) -> ObjectHead | None:
        if self.fail_head:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        obj = self._objects.get(key)
        if obj is None:
            return None
        return ObjectHead(
            size_bytes=len(obj.data),
            etag=obj.etag,
            content_type=obj.content_type,
        )

    async def read_object_head(self, key: str, *, max_bytes: int = 8_192) -> bytes:
        if self.fail_head:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        obj = self._objects.get(key)
        if obj is None:
            raise StorageError(StorageErrorCode.OBJECT_NOT_FOUND)
        return obj.data[:max_bytes]

    async def put_object(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
    ) -> ObjectHead:
        if self.fail_put:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        self.put_calls.append(key)
        return self.simulate_browser_put(key, data, content_type=content_type)

    async def open_object_stream(
        self,
        key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectStream:
        obj = self._objects.get(key)
        if obj is None:
            raise StorageError(StorageErrorCode.OBJECT_NOT_FOUND)
        total = len(obj.data)
        if byte_range is not None:
            start, end = byte_range
            if start < 0 or end < start or start >= total:
                raise StorageError(StorageErrorCode.INVALID_RANGE)
            clamped_end = min(end, total - 1)
            payload = obj.data[start : clamped_end + 1]
        else:
            payload = obj.data

        async def _aclose() -> None:
            return None

        async def _chunks() -> AsyncIterator[bytes]:
            step = 16_384
            for offset in range(0, len(payload), step):
                yield payload[offset : offset + step]

        return ObjectStream(
            content_length=len(payload),
            total_size=total,
            content_type=obj.content_type,
            chunks=_chunks(),
            aclose=_aclose,
        )

    async def delete_object(self, key: str) -> None:
        if self.fail_delete:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        self.deleted_keys.append(key)
        self._objects.pop(key, None)

    async def ensure_bucket(
        self,
        *,
        public_read: bool = False,
        cors_allowed_origins: Sequence[str] = (),
    ) -> None:
        del public_read, cors_allowed_origins
        self.ensure_bucket_calls += 1

    async def aclose(self) -> None:
        self.closed = True
