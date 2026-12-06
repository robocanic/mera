"""Pure POSIX /workspace path confinement and UTF-8 head-tail truncation helpers."""

from __future__ import annotations

import posixpath

from backend.app.sandbox.contracts import SandboxError, SandboxErrorCode


def resolve_workspace_path(
    raw_path: str | None,
    *,
    workspace_root: str = "/workspace",
) -> str:
    """Resolve a relative or absolute POSIX path strictly inside workspace_root."""
    root = posixpath.normpath(workspace_root)
    if not root.startswith("/") or root == "/" or "\x00" in root:
        raise ValueError("workspace_root must be a clean absolute non-root POSIX path")

    if raw_path is None:
        return root
    if "\x00" in raw_path:
        raise SandboxError(SandboxErrorCode.PATH_OUTSIDE_WORKSPACE)

    stripped = raw_path.strip()
    if not stripped or stripped == ".":
        return root

    joined = stripped if stripped.startswith("/") else posixpath.join(root, stripped)
    normalized = posixpath.normpath(joined)
    if normalized != root and not normalized.startswith(f"{root}/"):
        raise SandboxError(SandboxErrorCode.PATH_OUTSIDE_WORKSPACE)
    return normalized


def to_workspace_relative(
    absolute_path: str,
    *,
    workspace_root: str = "/workspace",
) -> str:
    """Format an already-validated workspace path relative to workspace_root."""
    root = posixpath.normpath(workspace_root)
    normalized = resolve_workspace_path(absolute_path, workspace_root=root)
    if normalized == root:
        return "."
    return normalized[len(root) + 1 :]


def truncate_head_tail(text: str, *, max_bytes: int) -> tuple[str, bool]:
    """Bound UTF-8 output by preserving both head and tail context."""
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive")
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, False

    placeholder_probe = f"\n... [truncated {len(encoded)} bytes] ...\n".encode()
    if max_bytes <= len(placeholder_probe) + 16:
        clipped = _decode_prefix(encoded, max_bytes)
        return clipped, True

    budget = max_bytes - len(placeholder_probe)
    head_budget = budget // 2
    tail_budget = budget - head_budget

    head_text = _decode_prefix(encoded, head_budget)
    tail_text = _decode_suffix(encoded, tail_budget)
    omitted = max(
        0,
        len(encoded) - len(head_text.encode("utf-8")) - len(tail_text.encode("utf-8")),
    )
    marker = f"\n... [truncated {omitted} bytes] ...\n"
    combined = f"{head_text}{marker}{tail_text}"
    if len(combined.encode("utf-8")) > max_bytes:
        # Guard against rare digit-count variance in marker length.
        overflow = len(combined.encode("utf-8")) - max_bytes
        head_text = _decode_prefix(encoded, max(0, head_budget - overflow))
        combined = f"{head_text}{marker}{tail_text}"
    return combined, True


def _decode_prefix(data: bytes, max_bytes: int) -> str:
    if max_bytes <= 0:
        return ""
    slice_bytes = data[:max_bytes]
    while slice_bytes:
        try:
            return slice_bytes.decode("utf-8")
        except UnicodeDecodeError:
            slice_bytes = slice_bytes[:-1]
    return ""


def _decode_suffix(data: bytes, max_bytes: int) -> str:
    if max_bytes <= 0:
        return ""
    slice_bytes = data[-max_bytes:]
    while slice_bytes:
        try:
            return slice_bytes.decode("utf-8")
        except UnicodeDecodeError:
            slice_bytes = slice_bytes[1:]
    return ""
