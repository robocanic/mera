"""Unit tests for Phase 2.0 SandboxSettings defaults and environment guards."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from backend.app.common.config import Settings
from pydantic import ValidationError

_CONFIG_GOLDEN = json.loads(
    Path("docs/contracts/phase2.0/config-golden.json").read_text(encoding="utf-8")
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


def test_sandbox_settings_defaults_match_golden(valid_config: dict[str, Any]) -> None:
    settings = Settings(**valid_config)
    defaults = _CONFIG_GOLDEN["defaults"]

    assert settings.sandbox.enabled is defaults["enabled"]
    assert settings.sandbox.provider.value == defaults["provider"]
    assert settings.sandbox.default_image == defaults["default_image"]
    assert settings.sandbox.workspace_root == defaults["workspace_root"]
    assert settings.sandbox.idle_ttl_seconds == defaults["idle_ttl_seconds"]
    assert settings.sandbox.creating_timeout_seconds == defaults["creating_timeout_seconds"]
    assert settings.sandbox.reaper_interval_seconds == defaults["reaper_interval_seconds"]
    assert (
        settings.sandbox.max_active_sandboxes_per_user
        == defaults["max_active_sandboxes_per_user"]
    )
    assert settings.sandbox.resources.cpu == defaults["resources"]["cpu"]
    assert settings.sandbox.resources.memory == defaults["resources"]["memory"]
    assert settings.sandbox.network.egress_mode.value == defaults["network"]["egress_mode"]
    assert settings.sandbox.network.allowed_domains == frozenset()
    assert (
        settings.sandbox.limits.exec_default_timeout_seconds
        == defaults["limits"]["exec_default_timeout_seconds"]
    )
    assert (
        settings.sandbox.limits.exec_max_timeout_seconds
        == defaults["limits"]["exec_max_timeout_seconds"]
    )
    assert (
        settings.sandbox.limits.exec_max_output_bytes
        == defaults["limits"]["exec_max_output_bytes"]
    )
    assert settings.sandbox.limits.read_max_lines == defaults["limits"]["read_max_lines"]
    assert settings.sandbox.limits.read_max_bytes == defaults["limits"]["read_max_bytes"]
    assert settings.sandbox.limits.write_max_bytes == defaults["limits"]["write_max_bytes"]
    assert settings.sandbox.limits.glob_max_results == defaults["limits"]["glob_max_results"]
    assert settings.sandbox.limits.grep_max_results == defaults["limits"]["grep_max_results"]
    assert settings.sandbox.opensandbox.domain == defaults["opensandbox"]["domain"]
    assert settings.sandbox.opensandbox.protocol == defaults["opensandbox"]["protocol"]
    assert settings.sandbox.opensandbox.api_key is None
    assert (
        settings.sandbox.opensandbox.request_timeout_seconds
        == defaults["opensandbox"]["request_timeout_seconds"]
    )


def test_allowlist_mode_requires_non_empty_domains_when_enabled(
    valid_config: dict[str, Any],
) -> None:
    cfg = deepcopy(valid_config)
    cfg["sandbox"] = {
        "enabled": True,
        "network": {
            "egress_mode": "allowlist",
            "allowed_domains": [],
        },
    }
    with pytest.raises(ValidationError, match="allowed_domains"):
        Settings(**cfg)


def test_exec_default_timeout_cannot_exceed_max_timeout(
    valid_config: dict[str, Any],
) -> None:
    cfg = deepcopy(valid_config)
    cfg["sandbox"] = {
        "enabled": True,
        "limits": {
            "exec_default_timeout_seconds": 150,
            "exec_max_timeout_seconds": 120,
        },
    }
    with pytest.raises(ValidationError, match="exec_default_timeout_seconds"):
        Settings(**cfg)


def test_workspace_root_must_be_absolute_clean_posix_path(
    valid_config: dict[str, Any],
) -> None:
    cfg = deepcopy(valid_config)
    cfg["sandbox"] = {"workspace_root": "workspace"}
    with pytest.raises(ValidationError, match="workspace_root"):
        Settings(**cfg)


def test_production_allows_disabled_sandbox_with_defaults(
    valid_config: dict[str, Any],
) -> None:
    cfg = _prod_config(valid_config)
    settings = Settings(**cfg)
    assert settings.sandbox.enabled is False


def test_production_permits_allow_public_when_sandbox_enabled(
    valid_config: dict[str, Any],
) -> None:
    cfg = _prod_config(valid_config)
    cfg["sandbox"] = {
        "enabled": True,
        "network": {"egress_mode": "allow_public"},
        "opensandbox": {"api_key": "prod-live-token-value-12345"},
    }
    settings = Settings(**cfg)
    assert settings.sandbox.enabled is True
    assert settings.sandbox.network.egress_mode.value == "allow_public"


@pytest.mark.parametrize(
    "api_key",
    [None, "replace-with-opensandbox-key", "example-key-123", "development-key"],
)
def test_production_requires_non_placeholder_opensandbox_api_key(
    valid_config: dict[str, Any],
    api_key: str | None,
) -> None:
    cfg = _prod_config(valid_config)
    cfg["sandbox"] = {
        "enabled": True,
        "network": {"egress_mode": "deny_all"},
        "opensandbox": {"api_key": api_key},
    }
    with pytest.raises(ValidationError, match="opensandbox.api_key"):
        Settings(**cfg)


def test_production_accepts_deny_all_or_allowlist_with_real_api_key(
    valid_config: dict[str, Any],
) -> None:
    cfg = _prod_config(valid_config)
    cfg["sandbox"] = {
        "enabled": True,
        "network": {
            "egress_mode": "allowlist",
            "allowed_domains": ["pypi.org", "*.pythonhosted.org"],
        },
        "opensandbox": {
            "domain": "sandbox.internal:8080",
            "protocol": "https",
            "api_key": "osb-prod-secret-token-98765",
        },
    }
    settings = Settings(**cfg)
    assert settings.sandbox.enabled is True
    assert settings.sandbox.network.allowed_domains == frozenset(
        {"pypi.org", "*.pythonhosted.org"}
    )
