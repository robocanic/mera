"""Shared domain AppError factories reused across application services."""

from __future__ import annotations

from http import HTTPStatus

from backend.app.common.errors import AppError


def conversation_not_found() -> AppError:
    return AppError(
        code="conversation_not_found",
        message="Conversation not found.",
        http_status=HTTPStatus.NOT_FOUND,
    )


def turn_not_found() -> AppError:
    return AppError(
        code="turn_not_found",
        message="Turn not found.",
        http_status=HTTPStatus.NOT_FOUND,
    )


def turn_data_inconsistent() -> AppError:
    return AppError(
        code="turn_data_inconsistent",
        message="The requested turn data is inconsistent.",
        http_status=HTTPStatus.INTERNAL_SERVER_ERROR,
    )


def current_user_unavailable() -> AppError:
    return AppError(
        code="current_user_unavailable",
        message="The current user is unavailable.",
        http_status=HTTPStatus.SERVICE_UNAVAILABLE,
    )


def conversation_busy() -> AppError:
    return AppError(
        code="conversation_agent_busy",
        message="This conversation already has a running agent loop.",
        http_status=HTTPStatus.CONFLICT,
    )


def storage_disabled() -> AppError:
    return AppError(
        code="storage_disabled",
        message="File storage is currently disabled.",
        http_status=HTTPStatus.SERVICE_UNAVAILABLE,
    )


def storage_unavailable() -> AppError:
    return AppError(
        code="storage_unavailable",
        message="Object storage is temporarily unavailable. Please retry.",
        http_status=HTTPStatus.SERVICE_UNAVAILABLE,
    )


def file_not_found() -> AppError:
    return AppError(
        code="file_not_found",
        message="File not found.",
        http_status=HTTPStatus.NOT_FOUND,
    )


def file_too_large(max_bytes: int) -> AppError:
    return AppError(
        code="file_too_large",
        message=f"File exceeds the maximum allowed size of {max_bytes} bytes.",
        http_status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    )


def file_quota_exceeded() -> AppError:
    return AppError(
        code="file_quota_exceeded",
        message="File storage quota exceeded.",
        http_status=HTTPStatus.TOO_MANY_REQUESTS,
    )


def file_upload_incomplete() -> AppError:
    return AppError(
        code="file_upload_incomplete",
        message="The file upload has not finished in object storage.",
        http_status=HTTPStatus.BAD_REQUEST,
    )


def file_upload_expired() -> AppError:
    return AppError(
        code="file_upload_expired",
        message="The file upload session has expired. Please start a new upload.",
        http_status=HTTPStatus.GONE,
    )


def invalid_file_range(total_size: int) -> AppError:
    return AppError(
        code="invalid_file_range",
        message=f"Requested byte range cannot be satisfied (total size: {total_size}).",
        http_status=HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
    )


def invalid_cursor() -> AppError:
    return AppError(
        code="invalid_cursor",
        message="The pagination cursor is invalid.",
        http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
    )


def validate_page_limit(limit: int, *, maximum: int) -> None:
    if limit <= 0 or limit > maximum:
        raise AppError(
            code="invalid_page_size",
            message=f"limit must be between 1 and {maximum}.",
            http_status=HTTPStatus.UNPROCESSABLE_ENTITY,
        )
