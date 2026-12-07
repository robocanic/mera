# P01: Storage Config, Direct/Multipart Port Contracts, MIME Guard, S3 Adapter & Fake Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lock `aioboto3>=15,<16` (no `python-multipart` needed), add grouped `StorageSettings` (with 512 MiB upload cap, multipart thresholds, optional `presign_endpoint_url`, and production guards), permit `sandbox.network.egress_mode=allow_public` in staging/production, define provider-neutral `ObjectStorageProvider` Port (supporting Presigned PUT, S3 Multipart, `HeadObject`, 8 KiB head read, Range stream, and dev CORS/bucket init) + `mime.py` + `S3ObjectStorageProvider`, and build `FakeObjectStorage`.

**Architecture:** All storage port contracts and pure MIME/filename/key utilities live under `backend/app/storage/` with zero dependency on FastAPI or SQLAlchemy. Only `backend/app/storage/s3.py` imports `aioboto3` / `botocore`, configured with `signature_version="s3v4"` and `request_checksum_calculation="when_required"` for MinIO / Aliyun OSS / S3 / R2 compatibility, and signing browser URLs strictly against `presign_endpoint_url or endpoint_url` without signing `Content-Length`.

**Tech Stack:** Python 3.12, Pydantic v2 / Pydantic Settings, `aioboto3>=15,<16`, uv, pytest.

**Spec & Frozen Inputs:** `docs/specs/phase2.1/SPEC.md` (§4.1, §4.2, §4.7), `docs/contracts/phase2.1/adr-001-storage-and-files.md`, `docs/contracts/phase2.1/config-golden.json`.

**Prerequisites:** Phase 2.0 completed baseline.

**Exclusive Scope:** `pyproject.toml`, `uv.lock`, `backend/app/common/config.py`, `backend/app/storage/*`, `backend/tests/support/fake_storage.py`, `backend/tests/storage/*`, `backend/tests/sandbox/test_sandbox_config.py`.

**Prohibitions:** Do NOT install `python-multipart`. Do NOT touch DB models/migrations, HTTP routers, Agent tools, or frontend code. Do NOT import `aioboto3`/`botocore` outside `backend/app/storage/s3.py`.

## Global Constraints

- `extra="forbid"`, `frozen=True` on all Pydantic models and settings groups.
- `mypy --strict` and `ruff` clean; `aioboto3.*` / `botocore.*` missing stubs handled via `[[tool.mypy.overrides]]` in `pyproject.toml` and narrowed strictly inside `backend/app/storage/s3.py`.
- Presigned PUT and UploadPart URLs MUST NOT sign `Content-Length` (prevents browser `SignatureDoesNotMatch`), and MUST sign using `presign_endpoint_url or endpoint_url` so SigV4 `Host` matches browser requests.
- High-entropy object keys (`{key_prefix}/{yyyy}/{mm}/{secrets.token_hex(16)}/{safe_filename}`) MUST NOT embed `user_id` or `conversation_id`.

## Review Focus

- `StorageSettings` validates `multipart_part_size_bytes >= 5 MiB` (S3 minimum), `multipart_threshold_bytes >= multipart_part_size_bytes` (or valid relation), `max_upload_bytes <= 2 GiB`, and in `staging`/`production` enforces HTTPS on `endpoint_url`, `public_base_url`, and non-null `presign_endpoint_url`, non-placeholder credentials, and `auto_create_bucket=false` / `auto_public_read_policy=false`.
- `staging`/`production` with `sandbox.enabled=true` ALLOWS `egress_mode="allow_public"`, while still rejecting empty `allowed_domains` for `allowlist` and missing/placeholder `opensandbox.api_key`.
- `build_cors_configuration` ALWAYS includes `ExposeHeaders: ["ETag"]` and `AllowedMethods: ["PUT", "GET", "HEAD"]` so browser Multipart uploads can read part ETags.
- `detect_mime_type` identifies MP4/WebM/PNG/JPEG/GIF/WebP/PDF/OOXML `.xlsx`/HTML/SVG/CSV/Markdown/JSON via magic bytes + extension, catching HTML/SVG disguised as `.txt` or `.png`.
- `FakeObjectStorage` faithfully simulates single PUT, multipart create/upload-part/complete/abort, `head_object`, `read_object_head`, ranged `open_object_stream`, and idempotent `delete_object` / `abort_multipart_upload`.

---

### Task 1: `aioboto3` Dependency, `StorageSettings`, and Phase 2.0 `allow_public` Revision

**Files:**
- Modify: `pyproject.toml`
- Modify: `backend/app/common/config.py`
- Modify: `backend/tests/sandbox/test_sandbox_config.py`
- Create: `backend/tests/storage/test_storage_config.py`

**Interfaces:**
- Produces in `backend/app/common/config.py`: `StorageProviderName(StrEnum)`, `StorageSettings(_SettingsGroup)`, `Settings.storage: StorageSettings`.

- [ ] **Step 1: Add `aioboto3>=15,<16` via `uv add "aioboto3>=15,<16"` and add `[[tool.mypy.overrides]]` for `aioboto3.*` and `botocore.*` in `pyproject.toml`**
- [ ] **Step 2: Write failing tests in `backend/tests/storage/test_storage_config.py` and update `backend/tests/sandbox/test_sandbox_config.py`**
  - Assert `StorageSettings` defaults match `docs/contracts/phase2.1/config-golden.json` (`max_upload_bytes == 536_870_912`, `multipart_threshold_bytes == 16_777_216`, `multipart_part_size_bytes == 8_388_608`, `presign_endpoint_url is None`, `presign_ttl_seconds == 900`, `upload_ttl_seconds == 3600`, etc.).
  - Assert `staging`/`production` with `storage.enabled=True` rejects HTTP URLs (including non-null `presign_endpoint_url`), placeholder credentials, `auto_create_bucket=True`, `auto_public_read_policy=True`; passes when `enabled=False`.
  - Update `test_sandbox_config.py`: assert `staging`/`production` with `sandbox.enabled=True` + `allow_public` + valid `api_key` PASSES.
- [ ] **Step 3: Run tests and confirm RED**
  Run: `uv run pytest backend/tests/storage/test_storage_config.py backend/tests/sandbox/test_sandbox_config.py -v`
- [ ] **Step 4: Implement `StorageSettings` and update `Settings.validate_auth_environment`**
- [ ] **Step 5: Run tests and confirm GREEN**

### Task 2: `ObjectStorageProvider` Port Contracts & MIME / Filename / Key Pure Utilities

**Files:**
- Create: `backend/app/storage/__init__.py`
- Create: `backend/app/storage/contracts.py`
- Create: `backend/app/storage/mime.py`
- Create: `backend/tests/storage/test_storage_mime_and_keys.py`

**Interfaces:**
- Produces in `backend/app/storage/contracts.py`:
  - `StorageErrorCode(StrEnum)`: `STORAGE_UNAVAILABLE`, `OBJECT_NOT_FOUND`, `INVALID_RANGE`, `UPLOAD_NOT_FOUND`, `INVALID_MULTIPART`
  - `StorageError(RuntimeError)` with `.code`, `.safe_message`
  - Immutable models: `PresignedPutTarget(url, headers)`, `CompletedUploadPart(part_number, etag)`, `ObjectHead(size_bytes, etag, content_type)`, `ObjectStream`
  - `ObjectStorageProvider(Protocol)`: `provider_name`, async `presign_put_object`, `create_multipart_upload`, `presign_upload_part`, `complete_multipart_upload`, `abort_multipart_upload`, `head_object`, `read_object_head`, `put_object`, `open_object_stream`, `delete_object`, `ensure_bucket`, `aclose`
  - `build_object_key(...)`, `build_public_url(...)`, `compute_multipart_plan(*, size_bytes: int, default_part_size: int) -> tuple[int, int]` (returns `(part_size, part_count)` with `part_count <= 10_000`)
- Produces in `backend/app/storage/mime.py`: `sanitize_display_filename`, `sanitize_key_filename`, `detect_mime_type`, `content_security_policy_for_mime`, `build_content_disposition`.

- [ ] **Step 1: Write failing tests in `backend/tests/storage/test_storage_mime_and_keys.py`**
  - Verify key format, filename sanitization, MP4/WebM/PNG/PDF/OOXML/HTML/SVG magic-byte MIME detection, MIME-tiered CSP headers matching `http-golden.json`, RFC 5987 Content-Disposition, and `compute_multipart_plan` (including 512 MiB and 2 GiB edge cases).
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement `contracts.py`, `mime.py`, and `__init__.py`**
- [ ] **Step 4: Run tests and confirm GREEN**

### Task 3: `S3ObjectStorageProvider` Adapter & `FakeObjectStorage` Test Double

**Files:**
- Create: `backend/app/storage/s3.py`
- Create: `backend/tests/support/fake_storage.py`
- Create: `backend/tests/storage/test_s3_and_fake_storage.py`

**Interfaces:**
- Produces in `backend/app/storage/s3.py`: `S3ObjectStorageProvider(settings: StorageSettings)`, `build_s3_client_config`, `build_public_read_bucket_policy`, `build_cors_configuration`.
- Produces in `backend/tests/support/fake_storage.py`: `FakeObjectStorage` implementing full `ObjectStorageProvider` (single PUT simulation helper `simulate_browser_put`, multipart part helper `simulate_browser_upload_part`, `complete`/`abort`, `head_object`, `read_object_head`, ranged stream, failure injection, counters).

- [ ] **Step 1: Write failing tests in `backend/tests/storage/test_s3_and_fake_storage.py`**
  - Verify `build_s3_client_config` (`s3v4`, `when_required` checksums), `build_public_read_bucket_policy`, `build_cors_configuration` (`ExposeHeaders: ["ETag"]`), presign endpoint selection (`presign_endpoint_url or endpoint_url`), botocore error mapping (`NoSuchKey`, `NoSuchUpload`, `InvalidPart`, `InvalidRange`), and `FakeObjectStorage` single + multipart lifecycles.
- [ ] **Step 2: Run tests and confirm RED**
- [ ] **Step 3: Implement `backend/app/storage/s3.py` and `backend/tests/support/fake_storage.py`**
- [ ] **Step 4: Run verification gates**
  Run: `uv run ruff check backend && uv run mypy backend/app && uv run pytest backend/tests/storage/ backend/tests/sandbox/test_sandbox_config.py -v`
  Expected: All checks and tests PASS.

## Handoff

Record modified files, locked `aioboto3` version, and exact ruff/mypy/pytest output before proceeding to P02.
