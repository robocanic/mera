"""Strict public HTTP and SSE schemas for File direct uploads, listing, and metadata."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal, Self

from backend.app.schemas.common import (
    MAX_DATABASE_ENTITY_ID,
    ApiModel,
    CursorPageQuery,
    CursorPageResponse,
    EntityId,
    InvalidCursorError,
    UtcDatetime,
    decode_signed_cursor_payload,
    encode_signed_cursor_payload,
)
from pydantic import Field, ValidationError, field_validator

if TYPE_CHECKING:
    from backend.app.db import FileCursor, FileRecord


class _FileCursorPayload(ApiModel):
    version: int = Field(default=1, ge=1, le=1)
    kind: str = Field(default="file", pattern=r"^file$")
    id: int = Field(gt=0, le=MAX_DATABASE_ENTITY_ID)


def encode_file_cursor(cursor: FileCursor) -> str:
    payload = _FileCursorPayload(id=cursor.id)
    return encode_signed_cursor_payload(payload.model_dump_json().encode())


def decode_file_cursor(token: str) -> FileCursor:
    from backend.app.db import FileCursor

    try:
        payload = _FileCursorPayload.model_validate_json(decode_signed_cursor_payload(token))
    except (UnicodeDecodeError, ValidationError, ValueError) as exc:
        raise InvalidCursorError("invalid file cursor") from exc
    return FileCursor(id=payload.id)


class FileListQuery(CursorPageQuery):
    """Query parameters for listing conversation files."""

    kind: Literal["all", "upload", "artifact"] = "all"
    limit: int = Field(default=50, ge=1, le=100)


class FileUploadInitRequest(ApiModel):
    """Initiate a browser direct-to-S3 single or multipart upload session."""

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=0)
    content_type: str | None = Field(default=None, max_length=255)

    @field_validator("filename", mode="before")
    @classmethod
    def strip_filename(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class FileUploadPartTarget(ApiModel):
    part_number: int = Field(ge=1, le=10_000)
    upload_url: str = Field(min_length=1)


class FileUploadInitSingleResponse(ApiModel):
    file_id: EntityId
    mode: Literal["single"] = "single"
    upload_url: str = Field(min_length=1)
    headers: dict[str, str]
    expires_at: UtcDatetime


class FileUploadInitMultipartResponse(ApiModel):
    file_id: EntityId
    mode: Literal["multipart"] = "multipart"
    part_size: int = Field(gt=0)
    part_count: int = Field(gt=0)
    parts: tuple[FileUploadPartTarget, ...]
    expires_at: UtcDatetime


FileUploadInitResponse = Annotated[
    FileUploadInitSingleResponse | FileUploadInitMultipartResponse,
    Field(discriminator="mode"),
]


class FileUploadPartsRequest(ApiModel):
    """Request presigned URLs for a batch of multipart upload part numbers."""

    part_numbers: tuple[int, ...] = Field(min_length=1, max_length=100)

    @field_validator("part_numbers")
    @classmethod
    def validate_positive_unique(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(p < 1 or p > 10_000 for p in value):
            raise ValueError("part_numbers must be between 1 and 10000")
        if len(set(value)) != len(value):
            raise ValueError("part_numbers must be unique")
        return value


class FileUploadPartsResponse(ApiModel):
    file_id: EntityId
    parts: tuple[FileUploadPartTarget, ...]
    expires_at: UtcDatetime


class FileUploadCompletePart(ApiModel):
    part_number: int = Field(ge=1, le=10_000)
    etag: str = Field(min_length=1, max_length=256)


class FileUploadCompleteRequest(ApiModel):
    """Complete a direct-to-S3 single or multipart upload."""

    parts: tuple[FileUploadCompletePart, ...] | None = None


class FileSummary(ApiModel):
    """Canonical public File metadata used across HTTP, Turn hydration, and SSE."""

    id: EntityId
    conversation_id: EntityId | None
    turn_id: EntityId | None
    message_id: EntityId | None
    tool_call_id: str | None
    kind: Literal["upload", "artifact"]
    filename: str = Field(min_length=1, max_length=255)
    source_path: str | None
    mime_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=0)
    etag: str = Field(min_length=1, max_length=128)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    url: str = Field(min_length=1, max_length=1024)
    content_url: str = Field(min_length=1, max_length=256)
    created_at: UtcDatetime

    @classmethod
    def from_record(cls, record: FileRecord) -> Self:
        if record.etag is None:
            raise ValueError("Public FileSummary requires a finalized file with etag")
        kind: Literal["upload", "artifact"] = (
            "upload" if record.kind.value == "upload" else "artifact"
        )
        return cls(
            id=str(record.id),
            conversation_id=(
                str(record.conversation_id) if record.conversation_id is not None else None
            ),
            turn_id=str(record.turn_id) if record.turn_id is not None else None,
            message_id=str(record.message_id) if record.message_id is not None else None,
            tool_call_id=record.tool_call_id,
            kind=kind,
            filename=record.filename,
            source_path=record.source_path,
            mime_type=record.mime_type,
            size_bytes=record.size_bytes,
            etag=record.etag,
            sha256=record.sha256,
            url=record.public_url,
            content_url=f"/api/v1/files/{record.id}/content",
            created_at=record.created_at,
        )


class FileResponse(FileSummary):
    """Single-file HTTP response."""


class FileListResponse(CursorPageResponse[FileSummary]):
    """Cursor-paginated conversation file list."""
