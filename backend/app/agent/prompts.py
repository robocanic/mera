"""System prompt assembly for the Mera Agent Loop."""

from __future__ import annotations

_BASE_SYSTEM_PROMPT = "You are a helpful assistant, name is 麦芽(mera)."
_SANDBOX_SYSTEM_PROMPT_ADDENDUM = (
    "\n\nYou have access to an isolated per-conversation execution sandbox rooted at "
    "/workspace via the bash, read_file, write_file, edit_file, glob, and grep tools. "
    "Use write_file/edit_file for creating and editing files, read_file/glob/grep for "
    "inspecting files, and bash for running scripts or generating deliverables (code, "
    "documents, spreadsheets, data analysis). Keep all file paths inside /workspace. "
    "The sandbox is ephemeral: if a tool returns sandbox_reset=true, previous files in "
    "/workspace were cleared after expiration and must be recreated if still needed."
)
_FILE_SYSTEM_PROMPT_ADDENDUM = (
    "\n\nUser-uploaded files appear in <attached_files> blocks with their direct public URLs. "
    "To read or process an uploaded file inside the sandbox, fetch it directly with curl or Python "
    "using the provided url (do not guess local paths). When you produce a deliverable file in "
    "/workspace that the user should inspect, preview, or download (such as reports, charts, HTML "
    "pages, spreadsheets, PDFs, images, or processed media), call persist_and_show_file to save it "
    "to object storage and display an interactive file card in the conversation."
)


def build_system_prompt(*, sandbox_enabled: bool, storage_enabled: bool) -> str:
    """Compose the runtime system prompt based on enabled capabilities."""
    parts = [_BASE_SYSTEM_PROMPT]
    if sandbox_enabled:
        parts.append(_SANDBOX_SYSTEM_PROMPT_ADDENDUM)
        if storage_enabled:
            parts.append(_FILE_SYSTEM_PROMPT_ADDENDUM)
    return "".join(parts)
