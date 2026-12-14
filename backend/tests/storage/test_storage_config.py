"""Unit tests for Phase 2.1 StorageSettings defaults and environment guards."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from backend.app.common.config import Settings
from pydantic import ValidationError

_CONFIG_GOLDEN = json.loads(
    Path("docs/contracts/phase2.1/config-golden.json").read_text(encoding="utf-8")
)


def _prod_config(valid_config: dict[str, Any]) -> dict[str, Any]:
    cfg = deepcopy(valid_config)
    cfg["application"]["environment"] = "production"
    cfg["application"]["base_url"] = "https://mera.example.com"
    cfg["auth"] = {
        "secrets": {
            "session_digest_secret": "a" * 40,
            "csrf_derivation_secret": "b" * 40,
        },
        "cookie": {
            "name": "__Host-mera_session",
            "secure": True,
        },
    }
    return cfg


def _valid_prod_storage() -> dict[str, Any]:
    return {
        "enabled": True,
        "provider": "s3",
        "endpoint_url": "https://oss-cn-hangzhou.aliyuncs.com",
        "presign_endpoint_url": None,
        "public_base_url": "https://cdn.example.com",
        "bucket": "mera-prod-files",
        "region": "cn-hangzhou",
        "access_key_id": "prod-ak-live-987654",
        "secret_access_key": "prod-sk-live-secret-abcdef",
        "force_path_style": False,
        "key_prefix": "files",
        "auto_create_bucket": False,
        "auto_public_read_policy": False,
    }


def test_storage_settings_defaults_match_golden(valid_config: dict[str, Any]) -> None:
    settings = Settings(**valid_config)
    defaults = _CONFIG_GOLDEN["storage_defaults"]

    assert settings.storage.enabled is defaults["enabled"]
    assert settings.storage.provider.value == defaults["provider"]
    assert str(settings.storage.endpoint_url).rstrip("/") == defaults["endpoint_url"]
    assert settings.storage.presign_endpoint_url is None
    assert str(settings.storage.public_base_url).rstrip("/") == defaults["public_base_url"]
    assert settings.storage.bucket == defaults["bucket"]
    assert settings.storage.region == defaults["region"]
    assert settings.storage.force_path_style is defaults["force_path_style"]
    assert settings.storage.key_prefix == defaults["key_prefix"]
    assert settings.storage.auto_create_bucket is defaults["auto_create_bucket"]
    assert settings.storage.auto_public_read_policy is defaults["auto_public_read_policy"]
    assert list(settings.storage.cors_allowed_origins) == defaults["cors_allowed_origins"]
    assert settings.storage.max_upload_bytes == defaults["max_upload_bytes"]
    assert settings.storage.multipart_threshold_bytes == defaults["multipart_threshold_bytes"]
    assert settings.storage.multipart_part_size_bytes == defaults["multipart_part_size_bytes"]
    assert settings.storage.max_persist_bytes == defaults["max_persist_bytes"]
    assert (
        settings.storage.max_attachments_per_message == defaults["max_attachments_per_message"]
    )
    assert settings.storage.max_files_per_conversation == defaults["max_files_per_conversation"]
    assert settings.storage.max_staging_per_user == defaults["max_staging_per_user"]
    assert settings.storage.presign_ttl_seconds == defaults["presign_ttl_seconds"]
    assert settings.storage.upload_ttl_seconds == defaults["upload_ttl_seconds"]
    assert settings.storage.staging_ttl_seconds == defaults["staging_ttl_seconds"]
    assert settings.storage.reaper_interval_seconds == defaults["reaper_interval_seconds"]
    assert settings.storage.request_timeout_seconds == defaults["request_timeout_seconds"]


def test_storage_multipart_bounds_validation(valid_config: dict[str, Any]) -> None:
    cfg = deepcopy(valid_config)
    cfg["storage"] = {
        "multipart_part_size_bytes": 4 * 1024 * 1024,  # below 5 MiB S3 minimum
    }
    with pytest.raises(ValidationError):
        Settings(**cfg)

    cfg2 = deepcopy(valid_config)
    cfg2["storage"] = {
        "multipart_threshold_bytes": 6 * 1024 * 1024,
        "multipart_part_size_bytes": 8 * 1024 * 1024,
    }
    with pytest.raises(ValidationError, match="multipart_threshold_bytes"):
        Settings(**cfg2)


def test_production_allows_disabled_storage_with_defaults(valid_config: dict[str, Any]) -> None:
    cfg = _prod_config(valid_config)
    settings = Settings(**cfg)
    assert settings.storage.enabled is False


def test_production_accepts_hardened_storage_config(valid_config: dict[str, Any]) -> None:
    cfg = _prod_config(valid_config)
    cfg["storage"] = _valid_prod_storage()
    settings = Settings(**cfg)
    assert settings.storage.enabled is True
    assert settings.storage.effective_presign_endpoint_url == str(settings.storage.endpoint_url)


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("endpoint_url", "http://oss-cn-hangzhou.aliyuncs.com", "HTTPS"),
        ("public_base_url", "http://cdn.example.com", "HTTPS"),
        ("presign_endpoint_url", "http://upload.example.com", "HTTPS"),
        ("access_key_id", "minioadmin", "placeholder"),
        ("secret_access_key", "replace-with-secret", "placeholder"),
        ("auto_create_bucket", True, "auto_create_bucket"),
        ("auto_public_read_policy", True, "auto_public_read_policy"),
        ("public_base_url", "https://mera.example.com/files", "cross-origin"),
    ],
)
def test_production_rejects_unsafe_storage_settings(
    valid_config: dict[str, Any],
    field: str,
    value: Any,
    match: str,
) -> None:
    cfg = _prod_config(valid_config)
    storage = _valid_prod_storage()
    storage[field] = value
    cfg["storage"] = storage
    with pytest.raises(ValidationError, match=match):
        Settings(**cfg)
