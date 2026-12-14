"""FastAPI application assembly with no import-time external I/O."""

import asyncio
import logging
import os
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import cast
from uuid import uuid4

from backend.app.agent import (
    BaseChatModelAdapter,
    BaseCompletionIdFactory,
    BaseToolExecutor,
    BaseToolRegistry,
    ProviderConfig,
)
from backend.app.agent.factory import AgentFactory
from backend.app.agent.persistence import RepositoryMessagePersistence
from backend.app.agent.prompts import build_system_prompt
from backend.app.agent.providers import (
    create_provider_registry,
    resolve_stream_usage,
)
from backend.app.agent.runner import AgentRunner, BaseClock, SystemClock
from backend.app.agent.tools import (
    ToolRegistry,
    build_file_tools,
    create_sandbox_tools,
    create_web_fetch_tool,
)
from backend.app.api import (
    RedisAgentEventSinkFactory,
    RepositoryConversationStreamAccess,
    UUIDCompletionIdFactory,
    build_api_router,
    configure_http_api,
    get_authenticated_session,
)
from backend.app.api.v1 import build_events_router
from backend.app.auth import (
    BasePasswordHasher,
    BoundedArgon2PasswordHasher,
    EmailNormalizer,
    PasswordPolicy,
)
from backend.app.auth.sessions import HmacTokenCodec, RedisSessionStore
from backend.app.common.config import Settings
from backend.app.common.logging import configure_logging, shutdown_logging
from backend.app.db import create_engine, create_session_factory
from backend.app.sandbox.contracts import SandboxProvider
from backend.app.sandbox.opensandbox import OpenSandboxProvider
from backend.app.sandbox.service import SandboxService
from backend.app.services import (
    ConversationStreamingService,
    LoopRecoveryService,
    TaskRegistry,
)
from backend.app.services.authentication import AuthenticationService
from backend.app.services.files import FileService
from backend.app.storage import ObjectStorageProvider
from backend.app.storage.s3 import S3ObjectStorageProvider
from backend.app.web import configure_spa
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

_LOGGER = logging.getLogger(__name__)


def _generate_worker_id() -> str:
    return f"{socket.gethostname()[:64]}-{os.getpid()}-{uuid4().hex[:12]}"


class AgentRuntimeComponents:
    """Explicit replaceable runtime components for production and controlled tests."""

    def __init__(
        self,
        *,
        provider_adapter: BaseChatModelAdapter,
        tool_registry: BaseToolRegistry,
        tool_executor: BaseToolExecutor,
        completion_id_factory: BaseCompletionIdFactory,
        clock: BaseClock,
        agent_factory: AgentFactory,
    ) -> None:
        self.provider_adapter = provider_adapter
        self.tool_registry = tool_registry
        self.tool_executor = tool_executor
        self.completion_id_factory = completion_id_factory
        self.clock = clock
        self.agent_factory = agent_factory


class _ApplicationResources:
    def __init__(
        self,
        *,
        engine: AsyncEngine,
        redis: Redis,
        sse_redis: Redis,
        task_registry: TaskRegistry,
        recovery: LoopRecoveryService,
        password_hasher: BasePasswordHasher,
        lease_recovery_interval_seconds: float,
        sandbox_service: SandboxService | None = None,
        sandbox_reaper_interval_seconds: float | None = None,
        file_service: FileService | None = None,
        file_reaper_interval_seconds: float | None = None,
        storage_auto_create_bucket: bool = False,
        storage_public_read: bool = False,
        storage_cors_allowed_origins: tuple[str, ...] = (),
    ) -> None:
        self.engine = engine
        self.redis = redis
        self.sse_redis = sse_redis
        self.task_registry = task_registry
        self.recovery = recovery
        self.password_hasher = password_hasher
        self.lease_recovery_interval_seconds = lease_recovery_interval_seconds
        self.sandbox_service = sandbox_service
        self.sandbox_reaper_interval_seconds = sandbox_reaper_interval_seconds
        self.file_service = file_service
        self.file_reaper_interval_seconds = file_reaper_interval_seconds
        self.storage_auto_create_bucket = storage_auto_create_bucket
        self.storage_public_read = storage_public_read
        self.storage_cors_allowed_origins = storage_cors_allowed_origins


async def _periodic_loop(
    name: str,
    interval_seconds: float,
    step: Callable[[], Awaitable[object]],
) -> None:
    """Run a background periodic task until cancelled, isolating per-pass failures."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await step()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _LOGGER.warning(
                "Periodic %s pass failed (exception_type=%s)",
                name,
                type(exc).__name__,
            )


@asynccontextmanager
async def application_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Repair expired leases before readiness and close every resource safely on shutdown."""
    resources = cast(_ApplicationResources, app.state.resources)
    recovery_task: asyncio.Task[None] | None = None
    sandbox_reaper_task: asyncio.Task[None] | None = None
    file_reaper_task: asyncio.Task[None] | None = None
    try:
        app.state.ready = False
        if resources.file_service is not None and resources.storage_auto_create_bucket:
            try:
                await resources.file_service.storage.ensure_bucket(
                    public_read=resources.storage_public_read,
                    cors_allowed_origins=resources.storage_cors_allowed_origins,
                )
            except Exception as exc:
                _LOGGER.warning(
                    "Storage bucket auto-bootstrap failed (exception_type=%s)",
                    type(exc).__name__,
                )
        await resources.recovery.recover_all_users()
        recovery_task = asyncio.create_task(
            _periodic_loop(
                "lease recovery",
                resources.lease_recovery_interval_seconds,
                resources.recovery.recover_all_users,
            ),
            name="loop-lease-recovery",
        )
        if (
            resources.sandbox_service is not None
            and resources.sandbox_reaper_interval_seconds is not None
        ):
            sandbox_reaper_task = asyncio.create_task(
                _periodic_loop(
                    "sandbox reaper",
                    resources.sandbox_reaper_interval_seconds,
                    resources.sandbox_service.reap_once,
                ),
                name="sandbox-reaper",
            )
        if (
            resources.file_service is not None
            and resources.file_reaper_interval_seconds is not None
        ):
            file_reaper_task = asyncio.create_task(
                _periodic_loop(
                    "file reaper",
                    resources.file_reaper_interval_seconds,
                    resources.file_service.reap_once,
                ),
                name="file-reaper",
            )
        app.state.ready = True
        yield
    finally:
        app.state.ready = False
        bg_tasks = [
            task
            for task in (file_reaper_task, sandbox_reaper_task, recovery_task)
            if task is not None
        ]
        for bg_task in bg_tasks:
            bg_task.cancel()
        if bg_tasks:
            done, pending = await asyncio.wait(bg_tasks, timeout=5.0)
            for finished in done:
                if not finished.cancelled():
                    task_exc = finished.exception()
                    if task_exc is not None:
                        _LOGGER.error(
                            "Background task exited with error on shutdown "
                            "(task=%s, exception_type=%s)",
                            finished.get_name(),
                            type(task_exc).__name__,
                        )
            for stuck in pending:
                _LOGGER.warning(
                    "Background task did not cancel within shutdown timeout (task=%s)",
                    stuck.get_name(),
                )
        closers: list[tuple[str, Callable[[], Awaitable[None]]]] = [
            ("task_registry", resources.task_registry.shutdown),
        ]
        if resources.file_service is not None:
            closers.append(("file_service", resources.file_service.aclose))
        if resources.sandbox_service is not None:
            closers.append(("sandbox_service", resources.sandbox_service.aclose))
        closers.extend(
            [
                ("password_hasher", resources.password_hasher.aclose),
                ("sse_redis", resources.sse_redis.aclose),
                ("redis", resources.redis.aclose),
                ("engine", resources.engine.dispose),
            ]
        )
        for name, closer in closers:
            try:
                await closer()
            except Exception as exc:
                _LOGGER.error(
                    "Application shutdown step failed (resource=%s, exception_type=%s)",
                    name,
                    type(exc).__name__,
                )
        try:
            shutdown_logging(app.state.logging_listener)
        except Exception:
            pass


def create_app(
    settings: Settings | None = None,
    *,
    agent_runtime: AgentRuntimeComponents | None = None,
    provider_adapter: BaseChatModelAdapter | None = None,
    sandbox_provider: SandboxProvider | None = None,
    storage_provider: ObjectStorageProvider | None = None,
) -> FastAPI:
    """Create a fully wired app without opening external connections."""
    resolved_settings = settings or Settings.load()
    logging_listener = configure_logging(resolved_settings.logging)
    engine = create_engine(resolved_settings.database)
    session_factory = create_session_factory(engine)
    redis = Redis.from_url(
        str(resolved_settings.redis.url),
        decode_responses=True,
        max_connections=resolved_settings.redis.max_connections,
        socket_connect_timeout=resolved_settings.redis.socket_connect_timeout_seconds,
        socket_timeout=resolved_settings.redis.socket_timeout_seconds,
    )
    sse_redis = Redis.from_url(
        str(resolved_settings.redis.url),
        decode_responses=True,
        max_connections=resolved_settings.redis.sse_max_connections,
        socket_connect_timeout=resolved_settings.redis.socket_connect_timeout_seconds,
        socket_timeout=None,
    )
    worker_id = _generate_worker_id()
    token_codec = HmacTokenCodec(resolved_settings.auth)
    password_hasher = BoundedArgon2PasswordHasher(
        resolved_settings.auth,
        PasswordPolicy(),
    )
    authentication_service = AuthenticationService(
        session_factory,
        EmailNormalizer(),
        password_hasher,
        RedisSessionStore(redis, resolved_settings.auth, token_codec),
        token_codec,
    )
    sandbox_service: SandboxService | None = None
    if resolved_settings.sandbox.enabled:
        resolved_sandbox_provider = sandbox_provider or OpenSandboxProvider(
            resolved_settings.sandbox.opensandbox
        )
        sandbox_service = SandboxService(
            session_factory=session_factory,
            provider=resolved_sandbox_provider,
            settings=resolved_settings.sandbox,
            worker_id=worker_id,
        )

    file_service: FileService | None = None
    if resolved_settings.storage.enabled:
        resolved_storage_provider = storage_provider or S3ObjectStorageProvider(
            resolved_settings.storage
        )
        file_service = FileService(
            session_factory=session_factory,
            storage=resolved_storage_provider,
            settings=resolved_settings.storage,
            sandbox_service=sandbox_service,
        )

    runtime = agent_runtime or _build_default_agent_runtime(
        resolved_settings,
        provider_adapter=provider_adapter,
        sandbox_service=sandbox_service,
        file_service=file_service,
    )
    system_prompt = build_system_prompt(
        sandbox_enabled=sandbox_service is not None,
        storage_enabled=file_service is not None,
    )
    provider_config = _provider_config(resolved_settings)
    persistence = RepositoryMessagePersistence(
        session_factory,
        runtime.provider_adapter,
        context_message_limit=resolved_settings.agent.messages.context_message_limit,
    )
    event_sink_factory = RedisAgentEventSinkFactory(
        redis,
        event_ttl_seconds=resolved_settings.events.redis_stream.ttl_seconds,
        stream_maxlen=resolved_settings.events.redis_stream.maxlen,
    )
    runner = AgentRunner(
        provider_adapter=runtime.provider_adapter,
        provider_config=provider_config,
        persistence=persistence,
        tool_registry=runtime.tool_registry,
        tool_executor=runtime.tool_executor,
        event_sink_factory=event_sink_factory,
        completion_id_factory=runtime.completion_id_factory,
        clock=runtime.clock,
        agent_factory=runtime.agent_factory,
        system_prompt=system_prompt,
        context_message_limit=resolved_settings.agent.messages.context_message_limit,
        max_model_calls=resolved_settings.agent.loop.max_model_calls_per_loop,
        max_tool_calls=resolved_settings.agent.loop.max_tool_calls_per_loop,
        lease_owner=worker_id,
        lease_ttl_seconds=resolved_settings.agent.loop.lease_ttl_seconds,
        lease_heartbeat_interval_seconds=(
            resolved_settings.agent.loop.lease_heartbeat_interval_seconds
        ),
        file_service=file_service,
    )
    task_registry = TaskRegistry(runner)
    recovery = LoopRecoveryService(session_factory, persistence)
    app = FastAPI(
        title="麦芽 (Mera)",
        debug=resolved_settings.application.debug,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        swagger_ui_oauth2_redirect_url="/api/docs/oauth2-redirect",
        redoc_url=None,
        lifespan=application_lifespan,
    )
    app.state.settings = resolved_settings
    app.state.logging_listener = logging_listener
    app.state.ready = False
    app.state.worker_id = worker_id
    app.state.sandbox_service = sandbox_service
    app.state.file_service = file_service
    app.state.resources = _ApplicationResources(
        engine=engine,
        redis=redis,
        sse_redis=sse_redis,
        task_registry=task_registry,
        recovery=recovery,
        password_hasher=password_hasher,
        lease_recovery_interval_seconds=(
            resolved_settings.agent.loop.lease_recovery_interval_seconds
        ),
        sandbox_service=sandbox_service,
        sandbox_reaper_interval_seconds=(
            float(resolved_settings.sandbox.reaper_interval_seconds)
            if sandbox_service is not None
            else None
        ),
        file_service=file_service,
        file_reaper_interval_seconds=(
            float(resolved_settings.storage.reaper_interval_seconds)
            if file_service is not None
            else None
        ),
        storage_auto_create_bucket=(
            resolved_settings.storage.auto_create_bucket
            if file_service is not None
            else False
        ),
        storage_public_read=(
            resolved_settings.storage.auto_public_read_policy
            if file_service is not None
            else False
        ),
        storage_cors_allowed_origins=(
            resolved_settings.storage.cors_allowed_origins
            if file_service is not None
            else ()
        ),
    )
    configure_http_api(
        app,
        session_factory=session_factory,
        redis=redis,
        launcher=task_registry,
        authentication_service=authentication_service,
        token_codec=token_codec,
    )
    streaming_service = ConversationStreamingService(
        sse_redis,
        RepositoryConversationStreamAccess(session_factory),
        heartbeat_seconds=resolved_settings.events.sse.heartbeat_seconds,
        event_ttl_seconds=resolved_settings.events.redis_stream.ttl_seconds,
    )
    events_router = build_events_router(
        streaming_service,
        current_session_dependency=get_authenticated_session,
        route_prefix="",
    )
    app.include_router(build_api_router(events_router=events_router))
    configure_spa(
        app,
        distribution_directory=resolved_settings.application.web.spa_dist_dir,
    )
    return app


def _build_default_agent_runtime(
    settings: Settings,
    *,
    provider_adapter: BaseChatModelAdapter | None = None,
    sandbox_service: SandboxService | None = None,
    file_service: FileService | None = None,
) -> AgentRuntimeComponents:
    if provider_adapter is None:
        registry = create_provider_registry()
        resolved_adapter = registry.resolve(
            settings.llm.provider.value,
            settings.llm.compatibility_profile.value,
        )
    else:
        resolved_adapter = provider_adapter
    tool_settings = settings.agent.tools
    tools = ToolRegistry(
        default_timeout_seconds=tool_settings.defaults.timeout_seconds,
        default_max_output_bytes=tool_settings.defaults.max_output_bytes,
    )
    if tool_settings.web_fetch.enabled:
        tools.register(
            create_web_fetch_tool(
                allowed_hosts=tool_settings.web_fetch.allowed_hosts,
                allow_all_public_hosts=tool_settings.web_fetch.allow_all_public_hosts,
                request_timeout_seconds=tool_settings.web_fetch.request_timeout_seconds,
                max_response_bytes=tool_settings.web_fetch.max_response_bytes,
            )
        )
    if sandbox_service is not None:
        for sandbox_tool in create_sandbox_tools(sandbox_service, settings.sandbox):
            tools.register(sandbox_tool)
        if file_service is not None:
            persist_timeout = float(
                settings.sandbox.creating_timeout_seconds
                + settings.storage.request_timeout_seconds
                + 15
            )
            for file_tool in build_file_tools(file_service, timeout_seconds=persist_timeout):
                tools.register(file_tool)
    return AgentRuntimeComponents(
        provider_adapter=resolved_adapter,
        tool_registry=tools,
        tool_executor=tools.executor,
        completion_id_factory=UUIDCompletionIdFactory(),
        clock=SystemClock(),
        agent_factory=AgentFactory(),
    )


def _provider_config(settings: Settings) -> ProviderConfig:
    connection = settings.llm.connection
    return ProviderConfig(
        provider=settings.llm.provider,
        compatibility_profile=settings.llm.compatibility_profile,
        model=settings.llm.model,
        base_url=connection.base_url,
        api_key=connection.api_key,
        request_timeout_seconds=connection.request_timeout_seconds,
        max_retries=connection.max_retries,
        stream_usage=resolve_stream_usage(
            settings.llm.compatibility_profile,
            settings.llm.stream_usage,
        ),
    )
