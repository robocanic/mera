"""S3-compatible ObjectStorageProvider adapter wrapping aioboto3."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from typing import Protocol, cast

import aioboto3
from backend.app.common.config import StorageSettings
from backend.app.storage.contracts import (
    CompletedUploadPart,
    ObjectHead,
    ObjectStream,
    PresignedPutTarget,
    StorageError,
    StorageErrorCode,
)
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

_LOGGER = logging.getLogger(__name__)
_STREAM_CHUNK_SIZE = 65_536


def build_s3_client_config(settings: StorageSettings) -> Config:
    """Build botocore Config compatible with MinIO, Aliyun OSS, AWS S3, and Cloudflare R2."""
    addressing_style = "path" if settings.force_path_style else "virtual"
    return Config(
        signature_version="s3v4",
        s3={"addressing_style": addressing_style},
        connect_timeout=min(10.0, settings.request_timeout_seconds),
        read_timeout=settings.request_timeout_seconds,
        retries={"max_attempts": 2},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    )


def build_public_read_bucket_policy(*, bucket: str, key_prefix: str) -> str:
    """Build a scoped public-read S3 bucket policy for local development buckets."""
    clean_prefix = key_prefix.strip("/") or "files"
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "MeraPublicReadFilesPrefix",
                "Effect": "Allow",
                "Principal": {"AWS": ["*"]},
                "Action": ["s3:GetObject"],
                "Resource": [f"arn:aws:s3:::{bucket}/{clean_prefix}/*"],
            }
        ],
    }
    return json.dumps(policy, separators=(",", ":"))


def build_cors_configuration(allowed_origins: Sequence[str]) -> dict[str, object]:
    """Build S3 CORS configuration exposing ETag for browser multipart uploads."""
    origins = [origin.strip() for origin in allowed_origins if origin.strip()]
    if not origins:
        origins = ["*"]
    return {
        "CORSRules": [
            {
                "AllowedOrigins": origins,
                "AllowedMethods": ["PUT", "GET", "HEAD"],
                "AllowedHeaders": ["Content-Type"],
                "ExposeHeaders": ["ETag"],
                "MaxAgeSeconds": 3600,
            }
        ]
    }


def _extract_client_error_code(exc: ClientError) -> tuple[str, int | None]:
    raw_response = cast(Mapping[str, object], getattr(exc, "response", {}) or {})
    raw_error = raw_response.get("Error")
    code = ""
    if isinstance(raw_error, Mapping):
        raw_code = raw_error.get("Code")
        if isinstance(raw_code, str):
            code = raw_code
    raw_meta = raw_response.get("ResponseMetadata")
    status_code: int | None = None
    if isinstance(raw_meta, Mapping):
        raw_status = raw_meta.get("HTTPStatusCode")
        if isinstance(raw_status, int):
            status_code = raw_status
    return code, status_code


def map_botocore_error(exc: Exception) -> StorageError:
    """Map botocore/aioboto3 exceptions into sanitized domain StorageErrors."""
    if isinstance(exc, StorageError):
        return exc
    if isinstance(exc, ClientError):
        code, status_code = _extract_client_error_code(exc)
        if code == "NoSuchUpload":
            return StorageError(StorageErrorCode.UPLOAD_NOT_FOUND)
        if code in {"InvalidPart", "InvalidPartOrder", "EntityTooSmall", "MalformedXML"}:
            return StorageError(StorageErrorCode.INVALID_MULTIPART)
        if code == "InvalidRange" or status_code == 416:
            return StorageError(StorageErrorCode.INVALID_RANGE)
        if code in {"NoSuchKey", "NotFound", "404"} or status_code == 404:
            return StorageError(StorageErrorCode.OBJECT_NOT_FOUND)
        return StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
    if isinstance(exc, (BotoCoreError, TimeoutError, OSError)):
        return StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
    return StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)


def _as_str(value: object, *, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _as_int(value: object, *, default: int = 0) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _parse_total_size_from_content_range(content_range: str, fallback: int) -> int:
    if "/" not in content_range:
        return fallback
    total_part = content_range.rsplit("/", maxsplit=1)[1].strip()
    if total_part.isdigit():
        return int(total_part)
    return fallback


class _AsyncS3Body(Protocol):
    async def read(self, amt: int = ...) -> bytes: ...
    def close(self) -> None: ...


class _AsyncS3Client(Protocol):
    async def generate_presigned_url(
        self,
        ClientMethod: str,
        Params: dict[str, object] = ...,
        ExpiresIn: int = ...,
        HttpMethod: str | None = ...,
    ) -> str: ...
    async def create_multipart_upload(self, **kwargs: object) -> dict[str, object]: ...
    async def complete_multipart_upload(self, **kwargs: object) -> dict[str, object]: ...
    async def abort_multipart_upload(self, **kwargs: object) -> dict[str, object]: ...
    async def head_object(self, **kwargs: object) -> dict[str, object]: ...
    async def get_object(self, **kwargs: object) -> dict[str, object]: ...
    async def put_object(self, **kwargs: object) -> dict[str, object]: ...
    async def delete_object(self, **kwargs: object) -> dict[str, object]: ...
    async def head_bucket(self, **kwargs: object) -> dict[str, object]: ...
    async def create_bucket(self, **kwargs: object) -> dict[str, object]: ...
    async def put_bucket_policy(self, **kwargs: object) -> dict[str, object]: ...
    async def put_bucket_cors(self, **kwargs: object) -> dict[str, object]: ...


class S3ObjectStorageProvider:
    """Async S3-compatible storage adapter backed by aioboto3."""

    def __init__(self, settings: StorageSettings) -> None:
        self._settings = settings
        self._session = aioboto3.Session()
        self._config = build_s3_client_config(settings)
        self._closed = False

    @property
    def provider_name(self) -> str:
        return self._settings.provider.value

    def _client_kwargs(self, *, endpoint_url: str) -> dict[str, object]:
        return {
            "endpoint_url": endpoint_url.rstrip("/"),
            "region_name": self._settings.region,
            "aws_access_key_id": self._settings.access_key_id.get_secret_value(),
            "aws_secret_access_key": self._settings.secret_access_key.get_secret_value(),
            "config": self._config,
        }

    def _api_client(self) -> AbstractAsyncContextManager[_AsyncS3Client]:
        return cast(
            AbstractAsyncContextManager[_AsyncS3Client],
            self._session.client(
                "s3",
                **self._client_kwargs(endpoint_url=str(self._settings.endpoint_url)),
            ),
        )

    def _presign_client(self) -> AbstractAsyncContextManager[_AsyncS3Client]:
        return cast(
            AbstractAsyncContextManager[_AsyncS3Client],
            self._session.client(
                "s3",
                **self._client_kwargs(endpoint_url=self._settings.effective_presign_endpoint_url),
            ),
        )

    async def presign_put_object(
        self,
        key: str,
        *,
        content_type: str,
        expires_in: int,
    ) -> PresignedPutTarget:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._presign_client() as client:
                    url = await client.generate_presigned_url(
                        "put_object",
                        Params={
                            "Bucket": self._settings.bucket,
                            "Key": key,
                            "ContentType": content_type,
                        },
                        ExpiresIn=expires_in,
                        HttpMethod="PUT",
                    )
        except Exception as exc:
            _LOGGER.warning("S3 presign_put_object failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        return PresignedPutTarget(
            url=_as_str(url),
            headers={"Content-Type": content_type},
        )

    async def create_multipart_upload(
        self,
        key: str,
        *,
        content_type: str,
    ) -> str:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    response = await client.create_multipart_upload(
                        Bucket=self._settings.bucket,
                        Key=key,
                        ContentType=content_type,
                    )
        except Exception as exc:
            _LOGGER.warning("S3 create_multipart_upload failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        upload_id = _as_str(cast(Mapping[str, object], response).get("UploadId"))
        if not upload_id:
            raise StorageError(StorageErrorCode.STORAGE_UNAVAILABLE)
        return upload_id

    async def presign_upload_part(
        self,
        key: str,
        *,
        upload_id: str,
        part_number: int,
        expires_in: int,
    ) -> str:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._presign_client() as client:
                    url = await client.generate_presigned_url(
                        "upload_part",
                        Params={
                            "Bucket": self._settings.bucket,
                            "Key": key,
                            "UploadId": upload_id,
                            "PartNumber": part_number,
                        },
                        ExpiresIn=expires_in,
                        HttpMethod="PUT",
                    )
        except Exception as exc:
            _LOGGER.warning("S3 presign_upload_part failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        return _as_str(url)

    async def complete_multipart_upload(
        self,
        key: str,
        *,
        upload_id: str,
        parts: Sequence[CompletedUploadPart],
    ) -> ObjectHead:
        ordered = sorted(parts, key=lambda item: item.part_number)
        multipart_payload = {
            "Parts": [
                {"PartNumber": part.part_number, "ETag": part.etag}
                for part in ordered
            ]
        }
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    complete_resp = await client.complete_multipart_upload(
                        Bucket=self._settings.bucket,
                        Key=key,
                        UploadId=upload_id,
                        MultipartUpload=multipart_payload,
                    )
                    head_resp = await client.head_object(
                        Bucket=self._settings.bucket,
                        Key=key,
                    )
        except Exception as exc:
            _LOGGER.warning("S3 complete_multipart_upload failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        head_map = cast(Mapping[str, object], head_resp)
        complete_map = cast(Mapping[str, object], complete_resp)
        etag = _as_str(head_map.get("ETag")) or _as_str(complete_map.get("ETag"), default='"unknown"')
        content_type = _as_str(head_map.get("ContentType"), default="application/octet-stream")
        size_bytes = _as_int(head_map.get("ContentLength"))
        return ObjectHead(size_bytes=size_bytes, etag=etag, content_type=content_type)

    async def abort_multipart_upload(
        self,
        key: str,
        *,
        upload_id: str,
    ) -> None:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    await client.abort_multipart_upload(
                        Bucket=self._settings.bucket,
                        Key=key,
                        UploadId=upload_id,
                    )
        except ClientError as exc:
            code, status_code = _extract_client_error_code(exc)
            if code == "NoSuchUpload" or status_code == 404:
                return
            _LOGGER.warning("S3 abort_multipart_upload failed (%s)", code)
            raise map_botocore_error(exc) from exc
        except Exception as exc:
            _LOGGER.warning("S3 abort_multipart_upload failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc

    async def head_object(self, key: str) -> ObjectHead | None:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    response = await client.head_object(
                        Bucket=self._settings.bucket,
                        Key=key,
                    )
        except ClientError as exc:
            code, status_code = _extract_client_error_code(exc)
            if code in {"NoSuchKey", "NotFound", "404"} or status_code == 404:
                return None
            _LOGGER.warning("S3 head_object failed (%s)", code)
            raise map_botocore_error(exc) from exc
        except Exception as exc:
            _LOGGER.warning("S3 head_object failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        resp_map = cast(Mapping[str, object], response)
        return ObjectHead(
            size_bytes=_as_int(resp_map.get("ContentLength")),
            etag=_as_str(resp_map.get("ETag"), default='"unknown"'),
            content_type=_as_str(resp_map.get("ContentType"), default="application/octet-stream"),
        )

    async def read_object_head(self, key: str, *, max_bytes: int = 8_192) -> bytes:
        if max_bytes <= 0:
            return b""
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    response = await client.get_object(
                        Bucket=self._settings.bucket,
                        Key=key,
                        Range=f"bytes=0-{max_bytes - 1}",
                    )
                    body = cast(_AsyncS3Body, response["Body"])
                    chunks = bytearray()
                    try:
                        while len(chunks) < max_bytes:
                            chunk = await body.read(max_bytes - len(chunks))
                            if not chunk:
                                break
                            chunks.extend(chunk)
                    finally:
                        body.close()
                    raw = bytes(chunks)
        except ClientError as exc:
            code, status_code = _extract_client_error_code(exc)
            # Empty 0-byte objects return InvalidRange on bytes=0-N requests.
            if code == "InvalidRange" or status_code == 416:
                head = await self.head_object(key)
                if head is not None and head.size_bytes == 0:
                    return b""
            _LOGGER.warning("S3 read_object_head failed (%s)", code)
            raise map_botocore_error(exc) from exc
        except Exception as exc:
            _LOGGER.warning("S3 read_object_head failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        return bytes(raw[:max_bytes]) if isinstance(raw, (bytes, bytearray)) else b""

    async def put_object(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
    ) -> ObjectHead:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    response = await client.put_object(
                        Bucket=self._settings.bucket,
                        Key=key,
                        Body=data,
                        ContentType=content_type,
                    )
        except Exception as exc:
            _LOGGER.warning("S3 put_object failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        resp_map = cast(Mapping[str, object], response)
        return ObjectHead(
            size_bytes=len(data),
            etag=_as_str(resp_map.get("ETag"), default='"unknown"'),
            content_type=content_type,
        )

    async def open_object_stream(
        self,
        key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectStream:
        stack = AsyncExitStack()
        try:
            client = await stack.enter_async_context(self._api_client())
            params: dict[str, object] = {
                "Bucket": self._settings.bucket,
                "Key": key,
            }
            if byte_range is not None:
                start, end = byte_range
                params["Range"] = f"bytes={start}-{end}"
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                response = await client.get_object(**params)
        except Exception as exc:
            await stack.aclose()
            _LOGGER.warning("S3 open_object_stream failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc
        except BaseException:
            await stack.aclose()
            raise

        resp_map = cast(Mapping[str, object], response)
        body = cast(_AsyncS3Body, resp_map["Body"])
        content_length = _as_int(resp_map.get("ContentLength"))
        content_range = _as_str(resp_map.get("ContentRange"))
        total_size = _parse_total_size_from_content_range(content_range, content_length)
        content_type = _as_str(resp_map.get("ContentType"), default="application/octet-stream")
        closed = False

        async def _aclose() -> None:
            nonlocal closed
            if closed:
                return
            closed = True
            try:
                close_fn = getattr(body, "close", None)
                if callable(close_fn):
                    close_fn()
            finally:
                await stack.aclose()

        async def _iter_chunks() -> AsyncIterator[bytes]:
            try:
                while True:
                    chunk = await body.read(_STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    yield bytes(chunk)
            finally:
                await _aclose()

        return ObjectStream(
            content_length=content_length,
            total_size=total_size,
            content_type=content_type,
            chunks=_iter_chunks(),
            aclose=_aclose,
        )

    async def delete_object(self, key: str) -> None:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    await client.delete_object(
                        Bucket=self._settings.bucket,
                        Key=key,
                    )
        except ClientError as exc:
            code, status_code = _extract_client_error_code(exc)
            if code in {"NoSuchKey", "NotFound", "404"} or status_code == 404:
                return
            _LOGGER.warning("S3 delete_object failed (%s)", code)
            raise map_botocore_error(exc) from exc
        except Exception as exc:
            _LOGGER.warning("S3 delete_object failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc

    async def ensure_bucket(
        self,
        *,
        public_read: bool = False,
        cors_allowed_origins: Sequence[str] = (),
    ) -> None:
        try:
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                async with self._api_client() as client:
                    try:
                        await client.head_bucket(Bucket=self._settings.bucket)
                    except ClientError as exc:
                        code, status_code = _extract_client_error_code(exc)
                        if code in {"404", "NoSuchBucket", "NotFound"} or status_code == 404:
                            create_kwargs: dict[str, object] = {"Bucket": self._settings.bucket}
                            if self._settings.region != "us-east-1":
                                create_kwargs["CreateBucketConfiguration"] = {
                                    "LocationConstraint": self._settings.region
                                }
                            await client.create_bucket(**create_kwargs)
                        else:
                            raise
                    if public_read:
                        await client.put_bucket_policy(
                            Bucket=self._settings.bucket,
                            Policy=build_public_read_bucket_policy(
                                bucket=self._settings.bucket,
                                key_prefix=self._settings.key_prefix,
                            ),
                        )
                    if cors_allowed_origins:
                        await client.put_bucket_cors(
                            Bucket=self._settings.bucket,
                            CORSConfiguration=build_cors_configuration(cors_allowed_origins),
                        )
        except Exception as exc:
            _LOGGER.warning("S3 ensure_bucket failed (%s)", type(exc).__name__)
            raise map_botocore_error(exc) from exc

    async def aclose(self) -> None:
        self._closed = True
