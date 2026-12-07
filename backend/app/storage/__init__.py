"""Provider-neutral object storage contracts, MIME utilities, and S3 adapter."""

from backend.app.storage.contracts import (
    CompletedUploadPart,
    ObjectHead,
    ObjectStorageProvider,
    ObjectStream,
    PresignedPutTarget,
    StorageError,
    StorageErrorCode,
    build_object_key,
    build_public_url,
    compute_multipart_plan,
)
from backend.app.storage.mime import (
    SAFE_MEDIA_AND_PDF_CSP,
    UNTRUSTED_CSP,
    build_content_disposition,
    content_security_policy_for_mime,
    detect_mime_type,
    sanitize_display_filename,
    sanitize_key_filename,
)

__all__ = [
    "CompletedUploadPart",
    "ObjectHead",
    "ObjectStorageProvider",
    "ObjectStream",
    "PresignedPutTarget",
    "SAFE_MEDIA_AND_PDF_CSP",
    "StorageError",
    "StorageErrorCode",
    "UNTRUSTED_CSP",
    "build_content_disposition",
    "build_object_key",
    "build_public_url",
    "compute_multipart_plan",
    "content_security_policy_for_mime",
    "detect_mime_type",
    "sanitize_display_filename",
    "sanitize_key_filename",
]
