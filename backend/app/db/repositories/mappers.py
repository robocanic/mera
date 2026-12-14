"""ORM-to-value mapping kept inside the database adapter."""

from backend.app.agent import PersistedToolCall, ProviderState
from backend.app.db.entities import (
    ConversationRecord,
    FileRecord,
    MessageRecord,
    SandboxRecord,
    TurnRecord,
    UserRecord,
)
from backend.app.db.models import Conversation, File, Message, Sandbox, Turn, User
from pydantic import SecretStr


def to_user_record(model: User) -> UserRecord:
    return UserRecord(
        id=model.id,
        email=model.email,
        display_name=model.display_name,
        role=model.role,
        status=model.status,
        created_at=model.created_at,
        updated_at=model.updated_at,
        password_hash=(SecretStr(model.password_hash) if model.password_hash is not None else None),
    )


def to_conversation_record(model: Conversation) -> ConversationRecord:
    return ConversationRecord(
        id=model.id,
        user_id=model.user_id,
        title=model.title,
        agent_status=model.agent_status,
        last_error_code=model.last_error_code,
        last_error_message=model.last_error_message,
        agent_started_at=model.agent_started_at,
        agent_finished_at=model.agent_finished_at,
        status=model.status,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def to_turn_record(model: Turn) -> TurnRecord:
    return TurnRecord(
        id=model.id,
        user_id=model.user_id,
        conversation_id=model.conversation_id,
        turn_no=model.turn_no,
        parent_turn_id=model.parent_turn_id,
        request_message_id=model.request_message_id,
        attempt_no=model.attempt_no,
        is_active=model.is_active,
        final_message_id=model.final_message_id,
        turn_status=model.turn_status,
        provider=model.provider,
        model=model.model,
        started_at=model.started_at,
        first_token_at=model.first_token_at,
        finished_at=model.finished_at,
        model_calls=model.model_calls,
        tool_calls=model.tool_calls,
        input_tokens=model.input_tokens,
        output_tokens=model.output_tokens,
        total_tokens=model.total_tokens,
        error_code=model.error_code,
        error_message=model.error_message,
        lease_owner=model.lease_owner,
        lease_expires_at=model.lease_expires_at,
        status=model.status,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def to_message_record(model: Message) -> MessageRecord:
    tool_calls = (
        tuple(PersistedToolCall.model_validate(item) for item in model.tool_calls)
        if model.tool_calls is not None
        else None
    )
    provider_state = (
        ProviderState.model_validate(model.provider_state)
        if model.provider_state is not None
        else None
    )
    return MessageRecord(
        id=model.id,
        user_id=model.user_id,
        conversation_id=model.conversation_id,
        sequence_no=model.sequence_no,
        role=model.role,
        content=model.content,
        tool_calls=tool_calls,
        tool_call_id=model.tool_call_id,
        request_message_id=model.request_message_id,
        turn_id=model.turn_id,
        client_message_id=model.client_message_id,
        provider_state=provider_state,
        metadata=dict(model.message_metadata),
        status=model.status,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def to_sandbox_record(model: Sandbox) -> SandboxRecord:
    return SandboxRecord(
        id=model.id,
        user_id=model.user_id,
        conversation_id=model.conversation_id,
        provider=model.provider,
        external_sandbox_id=model.external_sandbox_id,
        image=model.image,
        workspace_root=model.workspace_root,
        sandbox_status=model.sandbox_status,
        lease_owner=model.lease_owner,
        creating_expires_at=model.creating_expires_at,
        expires_at=model.expires_at,
        last_used_at=model.last_used_at,
        destroyed_at=model.destroyed_at,
        error_code=model.error_code,
        status=model.status,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def to_file_record(row: File) -> FileRecord:
    return FileRecord(
        id=row.id,
        user_id=row.user_id,
        conversation_id=row.conversation_id,
        turn_id=row.turn_id,
        message_id=row.message_id,
        tool_call_id=row.tool_call_id,
        kind=row.kind,
        binding_status=row.binding_status,
        filename=row.filename,
        source_path=row.source_path,
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        etag=row.etag,
        sha256=row.sha256,
        multipart_upload_id=row.multipart_upload_id,
        storage_provider=row.storage_provider,
        storage_bucket=row.storage_bucket,
        object_key=row.object_key,
        public_url=row.public_url,
        uploading_expires_at=row.uploading_expires_at,
        staging_expires_at=row.staging_expires_at,
        object_deleted_at=row.object_deleted_at,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )
