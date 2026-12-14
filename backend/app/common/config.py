"""Validated, grouped Phase 1 application settings."""

from __future__ import annotations

import os
import re
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

import yaml
from backend.app.common.provider import CompatibilityProfile, ProviderName
from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)


class AppEnvironment(StrEnum):
    """Supported Phase 1 runtime environments."""

    DEVELOPMENT = "development"
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    """Supported application log levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class LogOutput(StrEnum):
    """Supported log destinations."""

    CONSOLE = "console"
    FILE = "file"


class LogColor(StrEnum):
    """ANSI colors available to console log levels."""

    BLACK = "black"
    RED = "red"
    GREEN = "green"
    YELLOW = "yellow"
    BLUE = "blue"
    MAGENTA = "magenta"
    CYAN = "cyan"
    WHITE = "white"
    BRIGHT_BLACK = "bright_black"
    BRIGHT_RED = "bright_red"
    BRIGHT_GREEN = "bright_green"
    BRIGHT_YELLOW = "bright_yellow"
    BRIGHT_BLUE = "bright_blue"
    BRIGHT_MAGENTA = "bright_magenta"
    BRIGHT_CYAN = "bright_cyan"
    BRIGHT_WHITE = "bright_white"


class _SettingsGroup(BaseModel):
    """Shared validation behavior for one YAML settings section."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ApplicationWebSettings(_SettingsGroup):
    """SPA distribution settings owned by the web application."""

    spa_dist_dir: Path


class ApplicationSettings(_SettingsGroup):
    """Application runtime settings."""

    environment: AppEnvironment
    debug: bool
    base_url: AnyHttpUrl
    web: ApplicationWebSettings


class DatabaseSettings(_SettingsGroup):
    """PostgreSQL connection, pool, and timeout settings."""

    url: PostgresDsn
    pool_size: int = Field(default=10, ge=1, le=200)
    max_overflow: int = Field(default=20, ge=0, le=200)
    pool_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    pool_recycle_seconds: int = Field(default=1_800, ge=60, le=86_400)
    connect_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    command_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    statement_timeout_ms: int = Field(default=30_000, ge=1_000, le=300_000)
    lock_timeout_ms: int = Field(default=10_000, ge=500, le=120_000)

    @model_validator(mode="after")
    def require_asyncpg_driver(self) -> Self:
        """Prevent a synchronous database driver from entering an async application."""
        if not str(self.url).startswith("postgresql+asyncpg://"):
            raise ValueError("database.url must use the postgresql+asyncpg scheme")
        return self


class RedisSettings(_SettingsGroup):
    """Redis connection, pool, and timeout settings."""

    url: RedisDsn
    max_connections: int = Field(default=64, ge=4, le=1_024)
    sse_max_connections: int = Field(default=128, ge=4, le=4_096)
    socket_connect_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    socket_timeout_seconds: float = Field(default=10.0, gt=0, le=120)


class AuthSecretsSettings(_SettingsGroup):
    """Secrets used to digest sessions and derive CSRF tokens."""

    session_digest_secret: SecretStr = Field(
        default=SecretStr("local-only-session-secret-replace-me"),
        min_length=32,
    )
    csrf_derivation_secret: SecretStr = Field(
        default=SecretStr("local-only-csrf-secret-replace-this"),
        min_length=32,
    )

    @model_validator(mode="after")
    def require_distinct_secrets(self) -> Self:
        if (
            self.session_digest_secret.get_secret_value()
            == self.csrf_derivation_secret.get_secret_value()
        ):
            raise ValueError("authentication secrets must be distinct")
        return self


class AuthCookieSettings(_SettingsGroup):
    """Browser Session Cookie settings."""

    name: str = Field(
        default="mera_session",
        min_length=1,
        max_length=128,
        pattern=r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$",
    )
    secure: bool = False

    @model_validator(mode="after")
    def require_secure_host_cookie(self) -> Self:
        if self.name.startswith("__Host-") and not self.secure:
            raise ValueError("__Host- authentication cookies must be Secure")
        return self


class AuthSessionSettings(_SettingsGroup):
    """Redis-backed browser Session lifecycle settings."""

    namespace: str = Field(
        default="mera:auth:session:v1:",
        pattern=r"^[a-z0-9][a-z0-9:_-]*:$",
    )
    idle_ttl_seconds: int = Field(default=43_200, ge=60, le=31 * 24 * 60 * 60)
    absolute_ttl_seconds: int = Field(default=604_800, ge=60, le=90 * 24 * 60 * 60)
    last_seen_write_interval_seconds: int = Field(default=300, ge=1, le=3_600)
    redis_operation_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    @model_validator(mode="after")
    def validate_expiry_invariants(self) -> Self:
        if self.absolute_ttl_seconds < self.idle_ttl_seconds:
            raise ValueError("auth absolute TTL must not be shorter than idle TTL")
        if self.last_seen_write_interval_seconds > self.idle_ttl_seconds:
            raise ValueError("auth last-seen interval must not exceed idle TTL")
        return self


class AuthArgon2Settings(_SettingsGroup):
    """Argon2id cost and output settings."""

    memory_cost_kib: int = Field(default=19_456, ge=19_456, le=1_048_576)
    time_cost: int = Field(default=2, ge=2, le=20)
    parallelism: int = Field(default=1, ge=1, le=16)
    hash_length: int = Field(default=32, ge=16, le=128)
    salt_length: int = Field(default=16, ge=16, le=64)


class AuthPasswordExecutorSettings(_SettingsGroup):
    """Bounded password hashing executor settings."""

    workers: int = Field(default=2, ge=1, le=8)
    queue_size: int = Field(default=8, ge=0, le=64)
    queue_timeout_seconds: float = Field(default=0.25, ge=0.05, le=5)
    operation_timeout_seconds: float = Field(default=10, ge=1, le=30)


class AuthPasswordSettings(_SettingsGroup):
    """Password hashing algorithm and executor settings."""

    argon2: AuthArgon2Settings = Field(default_factory=AuthArgon2Settings)
    executor: AuthPasswordExecutorSettings = Field(
        default_factory=AuthPasswordExecutorSettings
    )


class AuthSettings(_SettingsGroup):
    """Local account authentication and browser-session security settings."""

    secrets: AuthSecretsSettings = Field(default_factory=AuthSecretsSettings)
    cookie: AuthCookieSettings = Field(default_factory=AuthCookieSettings)
    session: AuthSessionSettings = Field(default_factory=AuthSessionSettings)
    password: AuthPasswordSettings = Field(default_factory=AuthPasswordSettings)


class LoggingFileSettings(_SettingsGroup):
    """Rotating file destination settings."""

    path: Path
    max_bytes: int = Field(ge=1, le=1024 * 1024 * 1024)
    backup_count: int = Field(ge=0, le=100)


class LoggingSettings(_SettingsGroup):
    """Log formatting, coloring, level, and destination settings."""

    level: LogLevel
    format: str = Field(min_length=1)
    date_format: str = Field(min_length=1)
    outputs: frozenset[LogOutput] = Field(min_length=1)
    colors: dict[LogLevel, LogColor]
    file: LoggingFileSettings | None = None

    @model_validator(mode="after")
    def require_file_settings_for_file_output(self) -> Self:
        """Require rotation settings only when file output is enabled."""
        if LogOutput.FILE in self.outputs and self.file is None:
            raise ValueError("logging.file is required when logging.outputs contains file")
        return self


class LLMConnectionSettings(_SettingsGroup):
    """Provider endpoint, credential, timeout, and retry settings."""

    base_url: AnyHttpUrl
    api_key: SecretStr = Field(min_length=1)
    request_timeout_seconds: float = Field(gt=0, le=300)
    max_retries: int = Field(ge=0, le=10)


class LLMSettings(_SettingsGroup):
    """OpenAI-compatible Chat Completions model settings."""

    provider: Literal[ProviderName.OPENAI_CHAT_COMPLETIONS]
    compatibility_profile: CompatibilityProfile
    model: str = Field(min_length=1, max_length=200)
    connection: LLMConnectionSettings
    stream_usage: bool | None = None


class AgentLoopSettings(_SettingsGroup):
    """Agent loop concurrency, call limits, and multi-worker lease settings."""

    max_active_loops_per_user: int = Field(ge=1, le=100)
    max_model_calls_per_loop: int = Field(ge=1, le=100)
    max_tool_calls_per_loop: int = Field(ge=1, le=1000)
    lease_ttl_seconds: float = Field(default=60.0, gt=0, le=600)
    lease_heartbeat_interval_seconds: float = Field(default=20.0, gt=0, le=300)
    lease_recovery_interval_seconds: float = Field(default=30.0, gt=0, le=600)

    @model_validator(mode="after")
    def validate_lease_timings(self) -> Self:
        if self.lease_ttl_seconds <= self.lease_heartbeat_interval_seconds:
            raise ValueError(
                "agent.loop.lease_ttl_seconds must be greater than "
                "agent.loop.lease_heartbeat_interval_seconds"
            )
        return self


class AgentMessageSettings(_SettingsGroup):
    """User input and model context limits."""

    max_message_length: int = Field(ge=1, le=1_000_000)
    context_message_limit: int = Field(ge=1, le=10_000)


class ToolDefaultsSettings(_SettingsGroup):
    """Default execution limits shared by registered tools."""

    timeout_seconds: float = Field(gt=0, le=600)
    max_output_bytes: int = Field(ge=1, le=100 * 1024 * 1024)


_WEB_FETCH_DOMAIN = re.compile(
    r"^(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z"
)


def normalize_hostname(raw_host: str) -> str:
    """Normalize a hostname to canonical lowercase ASCII IDNA without trailing dot."""
    host = raw_host.strip().rstrip(".").casefold()
    return host.encode("idna").decode("ascii")


class WebFetchSettings(_SettingsGroup):
    """Outbound HTTP GET Tool settings."""

    enabled: bool = False
    allow_all_public_hosts: bool = False
    allowed_hosts: frozenset[str] = Field(default_factory=frozenset, max_length=100)
    request_timeout_seconds: float = Field(default=10, gt=0, le=60)
    max_response_bytes: int = Field(default=262_144, ge=1, le=10 * 1024 * 1024)

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def normalize_allowed_hosts(cls, value: object) -> object:
        if not isinstance(value, (list, tuple, set, frozenset)):
            return value
        normalized: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("web_fetch allowed hosts must be strings")
            try:
                ascii_host = normalize_hostname(item)
            except UnicodeError as exc:
                raise ValueError("web_fetch allowed host is invalid") from exc
            if not _WEB_FETCH_DOMAIN.fullmatch(ascii_host):
                raise ValueError("web_fetch allowed host is invalid")
            normalized.add(ascii_host)
        return frozenset(normalized)

    @model_validator(mode="after")
    def require_hosts_when_enabled(self) -> Self:
        if self.enabled and not self.allow_all_public_hosts and not self.allowed_hosts:
            raise ValueError(
                "web_fetch requires allowed_hosts unless allow_all_public_hosts is enabled"
            )
        return self


class AgentToolSettings(_SettingsGroup):
    """Tool executor defaults and concrete Tool settings."""

    defaults: ToolDefaultsSettings
    web_fetch: WebFetchSettings = Field(default_factory=WebFetchSettings)


class AgentSettings(_SettingsGroup):
    """Agent loop, message, and Tool settings."""

    loop: AgentLoopSettings
    messages: AgentMessageSettings
    tools: AgentToolSettings


class EventSSESettings(_SettingsGroup):
    """SSE transport heartbeat settings."""

    heartbeat_seconds: float = Field(gt=0, le=60)


class EventRedisStreamSettings(_SettingsGroup):
    """Redis Stream retention settings for Agent events."""

    ttl_seconds: int = Field(ge=60, le=7 * 24 * 60 * 60)
    maxlen: int = Field(ge=100, le=1_000_000)


class EventSettings(_SettingsGroup):
    """Agent event transport and retention settings."""

    sse: EventSSESettings
    redis_stream: EventRedisStreamSettings

    @model_validator(mode="after")
    def require_ttl_longer_than_heartbeat(self) -> Self:
        """Ensure an active stream cannot expire between heartbeats."""
        if self.redis_stream.ttl_seconds <= self.sse.heartbeat_seconds:
            raise ValueError(
                "events.redis_stream.ttl_seconds must be greater than "
                "events.sse.heartbeat_seconds"
            )
        return self


class SandboxProviderName(StrEnum):
    """Supported isolated sandbox execution providers."""

    OPENSANDBOX = "opensandbox"


class SandboxEgressMode(StrEnum):
    """Supported outbound network egress policies for sandboxes."""

    ALLOW_PUBLIC = "allow_public"
    DENY_ALL = "deny_all"
    ALLOWLIST = "allowlist"


_SANDBOX_DOMAIN_PATTERN = re.compile(
    r"^(?:\*\.)?(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z"
)


class SandboxResourceSettings(_SettingsGroup):
    """Per-sandbox CPU and memory resource quotas."""

    cpu: str = Field(default="1", min_length=1, max_length=32)
    memory: str = Field(default="1Gi", min_length=1, max_length=32)


class SandboxNetworkSettings(_SettingsGroup):
    """Outbound network policy settings for isolated sandboxes."""

    egress_mode: SandboxEgressMode = SandboxEgressMode.ALLOW_PUBLIC
    allowed_domains: frozenset[str] = Field(default_factory=frozenset, max_length=200)

    @field_validator("allowed_domains", mode="before")
    @classmethod
    def normalize_allowed_domains(cls, value: object) -> object:
        if not isinstance(value, (list, tuple, set, frozenset)):
            return value
        normalized: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("sandbox allowed_domains entries must be strings")
            cleaned = item.strip().rstrip(".").casefold()
            wildcard = cleaned.startswith("*.")
            host_part = cleaned[2:] if wildcard else cleaned
            try:
                ascii_host = normalize_hostname(host_part)
            except UnicodeError as exc:
                raise ValueError("sandbox allowed_domains entry is invalid") from exc
            candidate = f"*.{ascii_host}" if wildcard else ascii_host
            if not _SANDBOX_DOMAIN_PATTERN.fullmatch(candidate):
                raise ValueError("sandbox allowed_domains entry is invalid")
            normalized.add(candidate)
        return frozenset(normalized)


class SandboxLimitSettings(_SettingsGroup):
    """Execution timeout and file/output bounds for sandbox tools."""

    exec_default_timeout_seconds: int = Field(default=30, ge=1, le=300)
    exec_max_timeout_seconds: int = Field(default=120, ge=1, le=600)
    exec_max_output_bytes: int = Field(default=65_536, ge=256, le=2 * 1024 * 1024)
    read_max_lines: int = Field(default=500, ge=1, le=5_000)
    read_max_bytes: int = Field(default=131_072, ge=1_024, le=4 * 1024 * 1024)
    write_max_bytes: int = Field(default=524_288, ge=1_024, le=10 * 1024 * 1024)
    glob_max_results: int = Field(default=200, ge=1, le=2_000)
    grep_max_results: int = Field(default=100, ge=1, le=1_000)

    @model_validator(mode="after")
    def validate_timeout_bounds(self) -> Self:
        if self.exec_default_timeout_seconds > self.exec_max_timeout_seconds:
            raise ValueError(
                "sandbox.limits.exec_default_timeout_seconds must not exceed "
                "sandbox.limits.exec_max_timeout_seconds"
            )
        return self


class OpenSandboxConnectionSettings(_SettingsGroup):
    """Connection settings for the OpenSandbox lifecycle server."""

    domain: str = Field(default="localhost:8080", min_length=1, max_length=255)
    protocol: Literal["http", "https"] = "http"
    api_key: SecretStr | None = None
    request_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    use_server_proxy: bool = False


class SandboxSettings(_SettingsGroup):
    """Isolated sandbox execution settings."""

    enabled: bool = False
    provider: SandboxProviderName = SandboxProviderName.OPENSANDBOX
    default_image: str = Field(default="python:3.12-slim", min_length=1, max_length=256)
    workspace_root: str = Field(default="/workspace", min_length=2, max_length=256)
    idle_ttl_seconds: int = Field(default=1_800, ge=60, le=86_400)
    creating_timeout_seconds: int = Field(default=60, ge=5, le=300)
    reaper_interval_seconds: int = Field(default=30, ge=5, le=600)
    max_active_sandboxes_per_user: int = Field(default=3, ge=1, le=20)
    resources: SandboxResourceSettings = Field(default_factory=SandboxResourceSettings)
    network: SandboxNetworkSettings = Field(default_factory=SandboxNetworkSettings)
    limits: SandboxLimitSettings = Field(default_factory=SandboxLimitSettings)
    opensandbox: OpenSandboxConnectionSettings = Field(
        default_factory=OpenSandboxConnectionSettings
    )

    @field_validator("workspace_root")
    @classmethod
    def validate_workspace_root(cls, value: str) -> str:
        if (
            not value.startswith("/")
            or "\x00" in value
            or ".." in value.split("/")
            or value == "/"
        ):
            raise ValueError("sandbox.workspace_root must be a clean absolute non-root POSIX path")
        return value.rstrip("/")

    @model_validator(mode="after")
    def validate_network_invariants(self) -> Self:
        if (
            self.enabled
            and self.network.egress_mode is SandboxEgressMode.ALLOWLIST
            and not self.network.allowed_domains
        ):
            raise ValueError(
                "sandbox.network.allowed_domains must not be empty when egress_mode is allowlist"
            )
        return self


class StorageProviderName(StrEnum):
    """Supported object storage provider identifiers."""

    S3 = "s3"


_STORAGE_KEY_PREFIX_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_-]{0,63}$")


class StorageSettings(_SettingsGroup):
    """S3-compatible object storage and direct-upload settings."""

    enabled: bool = False
    provider: StorageProviderName = StorageProviderName.S3
    endpoint_url: AnyHttpUrl = Field(default=AnyHttpUrl("http://127.0.0.1:9000"))
    presign_endpoint_url: AnyHttpUrl | None = None
    public_base_url: AnyHttpUrl = Field(default=AnyHttpUrl("http://localhost:9000/mera-files"))
    bucket: str = Field(default="mera-files", min_length=1, max_length=128)
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    access_key_id: SecretStr = Field(default=SecretStr("minioadmin"), min_length=1)
    secret_access_key: SecretStr = Field(default=SecretStr("minioadmin"), min_length=1)
    force_path_style: bool = True
    key_prefix: str = Field(default="files", min_length=1, max_length=64)
    auto_create_bucket: bool = True
    auto_public_read_policy: bool = True
    cors_allowed_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:8000",
    )
    max_upload_bytes: int = Field(default=536_870_912, ge=1_024, le=2 * 1024 * 1024 * 1024)
    multipart_threshold_bytes: int = Field(
        default=16_777_216,
        ge=5 * 1024 * 1024,
        le=100 * 1024 * 1024,
    )
    multipart_part_size_bytes: int = Field(
        default=8_388_608,
        ge=5 * 1024 * 1024,
        le=64 * 1024 * 1024,
    )
    max_persist_bytes: int = Field(default=52_428_800, ge=1_024, le=200 * 1024 * 1024)
    max_attachments_per_message: int = Field(default=10, ge=1, le=20)
    max_files_per_conversation: int = Field(default=200, ge=1, le=1_000)
    max_staging_per_user: int = Field(default=50, ge=1, le=200)
    presign_ttl_seconds: int = Field(default=900, ge=60, le=3_600)
    upload_ttl_seconds: int = Field(default=3_600, ge=300, le=86_400)
    staging_ttl_seconds: int = Field(default=86_400, ge=300, le=604_800)
    reaper_interval_seconds: int = Field(default=60, ge=5, le=600)
    request_timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)

    @property
    def effective_presign_endpoint_url(self) -> str:
        """Return the endpoint URL used when signing browser direct-upload URLs."""
        target = self.presign_endpoint_url or self.endpoint_url
        return str(target)

    @field_validator("key_prefix")
    @classmethod
    def validate_key_prefix(cls, value: str) -> str:
        cleaned = value.strip("/")
        if not cleaned or ".." in cleaned.split("/") or not _STORAGE_KEY_PREFIX_PATTERN.fullmatch(
            cleaned
        ):
            raise ValueError("storage.key_prefix must be a clean relative S3 prefix")
        return cleaned

    @model_validator(mode="after")
    def validate_multipart_bounds(self) -> Self:
        if self.multipart_threshold_bytes < self.multipart_part_size_bytes:
            raise ValueError(
                "storage.multipart_threshold_bytes must not be smaller than "
                "storage.multipart_part_size_bytes"
            )
        return self


class Settings(BaseSettings):
    """Complete Phase 1 settings loaded from a grouped YAML document."""

    model_config = SettingsConfigDict(
        extra="forbid",
        frozen=True,
        env_prefix="MERA_",
        env_nested_delimiter="__",
    )

    application: ApplicationSettings
    database: DatabaseSettings
    redis: RedisSettings
    auth: AuthSettings = Field(default_factory=AuthSettings)
    logging: LoggingSettings
    llm: LLMSettings
    agent: AgentSettings
    events: EventSettings
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)

    @model_validator(mode="after")
    def validate_auth_environment(self) -> Self:
        """Reject unsafe authentication, sandbox, and storage settings in production."""
        production_like = self.application.environment in {
            AppEnvironment.STAGING,
            AppEnvironment.PRODUCTION,
        }
        if production_like:
            if str(self.application.base_url).split(":", maxsplit=1)[0] != "https":
                raise ValueError("staging and production authentication require an HTTPS base URL")
            if not self.auth.cookie.secure or self.auth.cookie.name != "__Host-mera_session":
                raise ValueError(
                    "staging and production require the Secure __Host-mera_session cookie"
                )
            for secret in (
                self.auth.secrets.session_digest_secret,
                self.auth.secrets.csrf_derivation_secret,
            ):
                lowered = secret.get_secret_value().casefold()
                if any(marker in lowered for marker in ("replace", "example", "development")):
                    raise ValueError("staging and production require non-example auth secrets")
            web_fetch = self.agent.tools.web_fetch
            if web_fetch.enabled and web_fetch.allow_all_public_hosts:
                raise ValueError(
                    "staging and production forbid "
                    "agent.tools.web_fetch.allow_all_public_hosts"
                )
            if self.sandbox.enabled:
                api_key = self.sandbox.opensandbox.api_key
                if api_key is None or not api_key.get_secret_value().strip():
                    raise ValueError(
                        "staging and production require sandbox.opensandbox.api_key"
                    )
                lowered_key = api_key.get_secret_value().casefold()
                if any(marker in lowered_key for marker in ("replace", "example", "development")):
                    raise ValueError(
                        "staging and production require a non-placeholder "
                        "sandbox.opensandbox.api_key"
                    )
            if self.storage.enabled:
                urls_to_check: list[tuple[str, AnyHttpUrl]] = [
                    ("storage.endpoint_url", self.storage.endpoint_url),
                    ("storage.public_base_url", self.storage.public_base_url),
                ]
                if self.storage.presign_endpoint_url is not None:
                    urls_to_check.append(
                        ("storage.presign_endpoint_url", self.storage.presign_endpoint_url)
                    )
                for field_name, url_val in urls_to_check:
                    if str(url_val).split(":", maxsplit=1)[0] != "https":
                        raise ValueError(
                            f"staging and production require an HTTPS {field_name}"
                        )
                app_origin = (
                    self.application.base_url.scheme,
                    (self.application.base_url.host or "").casefold(),
                    self.application.base_url.port or 443,
                )
                public_origin = (
                    self.storage.public_base_url.scheme,
                    (self.storage.public_base_url.host or "").casefold(),
                    self.storage.public_base_url.port or 443,
                )
                if public_origin == app_origin:
                    raise ValueError(
                        "staging and production require storage.public_base_url to be "
                        "cross-origin from application.base_url"
                    )
                placeholder_markers = ("minioadmin", "replace", "example", "development")
                for secret_name, secret_val in (
                    ("storage.access_key_id", self.storage.access_key_id),
                    ("storage.secret_access_key", self.storage.secret_access_key),
                ):
                    lowered_secret = secret_val.get_secret_value().casefold()
                    if not lowered_secret.strip() or any(
                        marker in lowered_secret for marker in placeholder_markers
                    ):
                        raise ValueError(
                            f"staging and production require a non-placeholder {secret_name}"
                        )
                if self.storage.auto_create_bucket:
                    raise ValueError(
                        "staging and production forbid storage.auto_create_bucket=true"
                    )
                if self.storage.auto_public_read_policy:
                    raise ValueError(
                        "staging and production forbid storage.auto_public_read_policy=true"
                    )
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Let deployment environment variables override YAML values."""
        del cls, settings_cls, dotenv_settings
        return env_settings, init_settings, file_secret_settings

    @classmethod
    def load(cls, *, config_file: str | Path | None = None) -> Self:
        """Load and validate YAML, using MERA_CONFIG_FILE when no path is supplied."""
        configured_path = config_file or os.environ.get("MERA_CONFIG_FILE", "backend/config.yaml")
        path = Path(configured_path)

        with path.open(encoding="utf-8") as stream:
            document: object = yaml.safe_load(stream)

        if not isinstance(document, dict) or any(not isinstance(key, str) for key in document):
            raise ValueError(f"{path} must contain a YAML mapping at its document root")

        return cls(**document)
