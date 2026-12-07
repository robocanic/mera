"""Direct-to-S3 File upload control plane, metadata listing, secure Range content proxy, and delete."""

from __future__ import annotations

from collections.abc import AsyncIterator
from http import HTTPStatus
from typing import Annotated, Literal

from backend.app.api.dependencies import (
    ConversationIdPath,
    FileIdPath,
    get_current_user,
    require_authenticated_write,
    require_file_service,
)
from backend.app.api.errors import ErrorEnvelopeRoute, document_error_responses
from backend.app.common.errors import AppError
from backend.app.db import FileKind, UserRecord
from backend.app.schemas.common import InvalidCursorError
from backend.app.schemas.file import (
    FileListQuery,
    FileListResponse,
    FileResponse,
    FileSummary,
    FileUploadCompleteRequest,
    FileUploadInitMultipartResponse,
    FileUploadInitRequest,
    FileUploadInitResponse,
    FileUploadInitSingleResponse,
    FileUploadPartsRequest,
    FileUploadPartsResponse,
    FileUploadPartTarget,
    decode_file_cursor,
    encode_file_cursor,
)
from backend.app.services.files import (
    FileService,
    UploadInitSingleResult,
)
from backend.app.storage import CompletedUploadPart
from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

FileListParams = Annotated[FileListQuery, Query()]
ContentDispositionParam = Annotated[
    Literal["inline", "attachment"],
    Query(),
]


def build_files_router() -> APIRouter:
    router = APIRouter(route_class=ErrorEnvelopeRoute)

    @router.post(
        "/files/uploads",
        response_model=FileUploadInitResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["files"],
    )
    async def init_file_upload(
        body: FileUploadInitRequest,
        _: Annotated[None, Depends(require_authenticated_write)],
        user: Annotated[UserRecord, Depends(get_current_user)],
        service: Annotated[FileService, Depends(require_file_service)],
    ) -> FileUploadInitResponse:
        result = await service.init_upload(
            user_id=user.id,
            filename=body.filename,
            size_bytes=body.size_bytes,
            content_type=body.content_type,
        )
        if isinstance(result, UploadInitSingleResult):
            return FileUploadInitSingleResponse(
                file_id=str(result.file_id),
                upload_url=result.upload_url,
                headers=result.headers,
                expires_at=result.expires_at,
            )
        return FileUploadInitMultipartResponse(
            file_id=str(result.file_id),
            part_size=result.part_size,
            part_count=result.part_count,
            parts=tuple(
                FileUploadPartTarget(
                    part_number=part.part_number,
                    upload_url=part.upload_url,
                )
                for part in result.parts
            ),
            expires_at=result.expires_at,
        )

    @router.post(
        "/files/{file_id}/upload-parts",
        response_model=FileUploadPartsResponse,
        tags=["files"],
    )
    async def presign_upload_parts(
        file_id: FileIdPath,
        body: FileUploadPartsRequest,
        _: Annotated[None, Depends(require_authenticated_write)],
        user: Annotated[UserRecord, Depends(get_current_user)],
        service: Annotated[FileService, Depends(require_file_service)],
    ) -> FileUploadPartsResponse:
        result = await service.presign_upload_parts(
            user_id=user.id,
            file_id=int(file_id),
            part_numbers=body.part_numbers,
        )
        return FileUploadPartsResponse(
            file_id=str(result.file_id),
            parts=tuple(
                FileUploadPartTarget(
                    part_number=part.part_number,
                    upload_url=part.upload_url,
                )
                for part in result.parts
            ),
            expires_at=result.expires_at,
        )

    @router.post(
        "/files/{file_id}/complete",
        response_model=FileResponse,
        tags=["files"],
    )
    async def complete_file_upload(
        file_id: FileIdPath,
        _: Annotated[None, Depends(require_authenticated_write)],
        user: Annotated[UserRecord, Depends(get_current_user)],
        service: Annotated[FileService, Depends(require_file_service)],
        body: FileUploadCompleteRequest | None = None,
    ) -> FileResponse:
        completed_parts = (
            tuple(
                CompletedUploadPart(part_number=part.part_number, etag=part.etag)
                for part in body.parts
            )
            if body is not None and body.parts is not None
            else None
        )
        record = await service.complete_upload(
            user_id=user.id,
            file_id=int(file_id),
            parts=completed_parts,
        )
        return FileResponse.from_record(record)

    @router.get(
        "/conversations/{conversation_id}/files",
        response_model=FileListResponse,
        tags=["files"],
    )
    async def list_conversation_files(
        conversation_id: ConversationIdPath,
        page_query: FileListParams,
        user: Annotated[UserRecord, Depends(get_current_user)],
        service: Annotated[FileService, Depends(require_file_service)],
    ) -> FileListResponse:
        cursor = None
        if page_query.cursor is not None:
            try:
                cursor = decode_file_cursor(page_query.cursor)
            except InvalidCursorError as exc:
                raise _invalid_cursor() from exc
        kind_filter: FileKind | None
        if page_query.kind == "upload":
            kind_filter = FileKind.UPLOAD
        elif page_query.kind == "artifact":
            kind_filter = FileKind.ARTIFACT
        else:
            kind_filter = None
        page = await service.list_conversation_files(
            user_id=user.id,
            conversation_id=int(conversation_id),
            kind=kind_filter,
            cursor=cursor,
            limit=page_query.limit,
        )
        return FileListResponse(
            items=tuple(FileSummary.from_record(item) for item in page.items),
            next_cursor=(
                encode_file_cursor(page.next_cursor)
                if page.next_cursor is not None
                else None
            ),
        )

    @router.get(
        "/files/{file_id}",
        response_model=FileResponse,
        tags=["files"],
    )
    async def get_file(
        file_id: FileIdPath,
        user: Annotated[UserRecord, Depends(get_current_user)],
        service: Annotated[FileService, Depends(require_file_service)],
    ) -> FileResponse:
        record = await service.get_file(user_id=user.id, file_id=int(file_id))
        return FileResponse.from_record(record)

    @router.get(
        "/files/{file_id}/content",
        tags=["files"],
    )
    async def get_file_content(
        file_id: FileIdPath,
        request: Request,
        user: Annotated[UserRecord, Depends(get_current_user)],
        service: Annotated[FileService, Depends(require_file_service)],
        disposition: ContentDispositionParam = "inline",
    ) -> StreamingResponse:
        content = await service.open_content_stream(
            user_id=user.id,
            file_id=int(file_id),
            disposition=disposition,
            range_header=request.headers.get("range"),
        )
        headers: dict[str, str] = {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Accept-Ranges": "bytes",
            "Content-Disposition": content.content_disposition,
            "Content-Security-Policy": content.csp_header,
        }
        headers["Content-Length"] = str(content.stream.content_length)
        if content.byte_range is not None:
            start, end = content.byte_range
            headers["Content-Range"] = f"bytes {start}-{end}/{content.stream.total_size}"
        if content.file.etag is not None:
            headers["ETag"] = content.file.etag

        closed = False

        async def close_once() -> None:
            nonlocal closed
            if not closed:
                closed = True
                await content.stream.aclose()

        async def stream_body() -> AsyncIterator[bytes]:
            try:
                async for chunk in content.stream.chunks:
                    yield chunk
            finally:
                await close_once()

        return StreamingResponse(
            stream_body(),
            status_code=content.status_code,
            media_type=content.file.mime_type,
            headers=headers,
            background=BackgroundTask(close_once),
        )

    @router.delete(
        "/files/{file_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["files"],
    )
    async def delete_file(
        file_id: FileIdPath,
        _: Annotated[None, Depends(require_authenticated_write)],
        user: Annotated[UserRecord, Depends(get_current_user)],
        service: Annotated[FileService, Depends(require_file_service)],
    ) -> Response:
        await service.delete_file(user_id=user.id, file_id=int(file_id))
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    document_error_responses(
        router,
        HTTPStatus.BAD_REQUEST,
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.GONE,
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.SERVICE_UNAVAILABLE,
    )
    return router


def _invalid_cursor() -> AppError:
    return AppError(
        code="invalid_cursor",
        message="The pagination cursor is invalid.",
        http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
    )
