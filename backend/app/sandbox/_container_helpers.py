"""Container-side Python helper scripts for OpenSandbox file operations."""

from __future__ import annotations

import json

_COMMON_PREAMBLE = r"""
import json, os, sys
p = json.loads(os.environ["MERA_HELPER_PAYLOAD"])
root = os.path.realpath(p["workspace_root"])
def _fail(code):
    print(json.dumps({"ok": False, "error_code": code}))
    sys.exit(0)
def _in_root(path):
    return path == root or path.startswith(root + os.sep)
"""

_GLOB_MATCH_HELPER = r"""
import fnmatch
def _glob_matches(rel_path, name, pat):
    return (
        fnmatch.fnmatchcase(rel_path, pat)
        or (pat.startswith("**/") and fnmatch.fnmatchcase(rel_path, pat[3:]))
        or ("/" not in pat and fnmatch.fnmatchcase(name, pat))
    )
"""

_PREPARE_READ_SCRIPT = _COMMON_PREAMBLE + r"""
target = os.path.realpath(p["path"])
if not _in_root(target):
    _fail("path_outside_workspace")
if not os.path.exists(target):
    _fail("file_not_found")
if not os.path.isfile(target):
    _fail("not_a_file")
size = os.path.getsize(target)
if size > int(p["max_bytes"]):
    _fail("file_too_large")
print(json.dumps({"ok": True, "resolved_path": target, "size_bytes": size}))
"""

_PREPARE_WRITE_SCRIPT = _COMMON_PREAMBLE + r"""
raw_target = p["path"]
parent = os.path.dirname(raw_target)
ancestor = parent
while ancestor and not os.path.lexists(ancestor):
    next_ancestor = os.path.dirname(ancestor)
    if next_ancestor == ancestor:
        break
    ancestor = next_ancestor
real_ancestor = os.path.realpath(ancestor) if ancestor else root
if not _in_root(real_ancestor):
    _fail("path_outside_workspace")
os.makedirs(parent, exist_ok=True)
real_parent = os.path.realpath(parent)
if not _in_root(real_parent):
    _fail("path_outside_workspace")
target = os.path.join(real_parent, os.path.basename(raw_target))
if os.path.islink(target) or os.path.exists(target):
    real_target = os.path.realpath(target)
    if not _in_root(real_target):
        _fail("path_outside_workspace")
    if os.path.isdir(real_target):
        _fail("not_a_file")
    target = real_target
print(json.dumps({"ok": True, "resolved_path": target}))
"""

_READ_SLICE_SCRIPT = _COMMON_PREAMBLE + r"""
_MAX_SCAN_BYTES = 32 * 1024 * 1024
target = os.path.realpath(p["path"])
if not _in_root(target):
    _fail("path_outside_workspace")
if not os.path.exists(target):
    _fail("file_not_found")
if not os.path.isfile(target):
    _fail("not_a_file")
with open(target, "rb") as fh:
    sample = fh.read(8192)
    if b"\x00" in sample:
        _fail("binary_file_not_supported")
offset = int(p["offset"])
limit = int(p["limit"])
max_bytes = int(p["max_bytes"])
lines_out = []
used_bytes = 0
total_lines = 0
truncated = False
start_line = 0
end_line = 0
scanned_bytes = 0
try:
    with open(target, "rb") as fh:
        for idx, raw_line in enumerate(fh, start=1):
            scanned_bytes += len(raw_line)
            total_lines = idx
            if idx < offset:
                if b"\x00" in raw_line:
                    _fail("binary_file_not_supported")
                if scanned_bytes > _MAX_SCAN_BYTES:
                    truncated = True
                    break
                continue
            if idx >= offset + limit or truncated:
                truncated = True
                if scanned_bytes > _MAX_SCAN_BYTES:
                    break
                continue
            if b"\x00" in raw_line:
                _fail("binary_file_not_supported")
            decoded = raw_line.decode("utf-8").rstrip("\r\n")
            entry = f"{idx}|{decoded}"
            piece = entry if not lines_out else "\n" + entry
            piece_len = len(piece.encode("utf-8"))
            if used_bytes + piece_len > max_bytes:
                truncated = True
                continue
            if not lines_out:
                start_line = idx
            lines_out.append(entry)
            used_bytes += piece_len
            end_line = idx
except UnicodeDecodeError:
    _fail("binary_file_not_supported")
rel = os.path.relpath(target, root).replace(os.sep, "/")
print(json.dumps({
    "ok": True,
    "path": rel,
    "content": "\n".join(lines_out),
    "start_line": start_line,
    "end_line": end_line,
    "total_lines": total_lines,
    "truncated": truncated,
}))
"""

_GLOB_SCRIPT = _COMMON_PREAMBLE + _GLOB_MATCH_HELPER + r"""
_MAX_SCAN_ENTRIES = 20000
base = os.path.realpath(p["base_path"])
if not _in_root(base):
    _fail("path_outside_workspace")
if not os.path.exists(base):
    _fail("file_not_found")
if not os.path.isdir(base):
    _fail("not_a_directory")
pattern = p["pattern"]
max_results = int(p["max_results"])
matches = []
scanned = 0
scan_capped = False
for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
    dirnames.sort()
    filenames.sort()
    for name in filenames:
        scanned += 1
        if scanned > _MAX_SCAN_ENTRIES:
            scan_capped = True
            break
        full = os.path.join(dirpath, name)
        if os.path.islink(full) and not _in_root(os.path.realpath(full)):
            continue
        rel_base = os.path.relpath(full, base).replace(os.sep, "/")
        if _glob_matches(rel_base, name, pattern):
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            rel_root = os.path.relpath(full, root).replace(os.sep, "/")
            matches.append({"path": rel_root, "entry_type": "file", "size_bytes": size})
    if scan_capped:
        break
base_rel = "." if base == root else os.path.relpath(base, root).replace(os.sep, "/")
print(json.dumps({
    "ok": True,
    "base_path": base_rel,
    "matches": matches[:max_results],
    "total_matches": len(matches),
    "truncated": scan_capped or len(matches) > max_results,
}))
"""

_GREP_SCRIPT = _COMMON_PREAMBLE + _GLOB_MATCH_HELPER + r"""
import re
_MAX_SCAN_FILES = 5000
_MAX_SCAN_BYTES = 16 * 1024 * 1024
target = os.path.realpath(p["target_path"])
if not _in_root(target):
    _fail("path_outside_workspace")
if not os.path.exists(target):
    _fail("file_not_found")
flags = 0 if p["case_sensitive"] else re.IGNORECASE
try:
    regex = re.compile(p["pattern"], flags)
except re.error:
    _fail("invalid_pattern")
glob_pat = p["glob"]
max_results = int(p["max_results"])
max_line_chars = int(p["max_line_chars"])
candidates = []
scan_capped = False
if os.path.isfile(target):
    candidates.append(target)
else:
    for dirpath, dirnames, filenames in os.walk(target, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for name in filenames:
            if len(candidates) >= _MAX_SCAN_FILES:
                scan_capped = True
                break
            full = os.path.join(dirpath, name)
            if os.path.islink(full) and not _in_root(os.path.realpath(full)):
                continue
            candidates.append(full)
        if scan_capped:
            break
matches = []
total = 0
scanned_bytes = 0
for full in candidates:
    if scanned_bytes >= _MAX_SCAN_BYTES:
        scan_capped = True
        break
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    if glob_pat is not None and not _glob_matches(rel, os.path.basename(rel), glob_pat):
        continue
    try:
        with open(full, "rb") as fh:
            head = fh.read(4096)
            if b"\x00" in head:
                continue
            fh.seek(0)
            for idx, raw_line in enumerate(fh, start=1):
                scanned_bytes += len(raw_line)
                if scanned_bytes > _MAX_SCAN_BYTES:
                    scan_capped = True
                    break
                if b"\x00" in raw_line:
                    break
                try:
                    line = raw_line.decode("utf-8").rstrip("\r\n")
                except UnicodeDecodeError:
                    break
                if regex.search(line):
                    total += 1
                    if len(matches) < max_results:
                        matches.append({
                            "path": rel,
                            "line_number": idx,
                            "line": line[:max_line_chars],
                        })
                    elif total > max_results:
                        scan_capped = True
                        break
    except OSError:
        continue
    if scan_capped and len(matches) >= max_results:
        break
print(json.dumps({
    "ok": True,
    "matches": matches,
    "total_matches": total,
    "truncated": scan_capped or total > max_results,
}))
"""


def _encode_payload(payload: dict[str, object]) -> str:
    return json.dumps(payload, separators=(",", ":"))


def build_prepare_read_helper(
    *, workspace_root: str, path: str, max_bytes: int
) -> tuple[str, str]:
    return _PREPARE_READ_SCRIPT, _encode_payload(
        {"workspace_root": workspace_root, "path": path, "max_bytes": max_bytes}
    )


def build_prepare_write_helper(*, workspace_root: str, path: str) -> tuple[str, str]:
    return _PREPARE_WRITE_SCRIPT, _encode_payload(
        {"workspace_root": workspace_root, "path": path}
    )


def build_read_slice_helper(
    *,
    workspace_root: str,
    path: str,
    offset: int,
    limit: int,
    max_bytes: int,
) -> tuple[str, str]:
    return _READ_SLICE_SCRIPT, _encode_payload(
        {
            "workspace_root": workspace_root,
            "path": path,
            "offset": offset,
            "limit": limit,
            "max_bytes": max_bytes,
        }
    )


def build_glob_helper(
    *,
    workspace_root: str,
    base_path: str,
    pattern: str,
    max_results: int,
) -> tuple[str, str]:
    return _GLOB_SCRIPT, _encode_payload(
        {
            "workspace_root": workspace_root,
            "base_path": base_path,
            "pattern": pattern,
            "max_results": max_results,
        }
    )


def build_grep_helper(
    *,
    workspace_root: str,
    target_path: str,
    pattern: str,
    glob: str | None,
    case_sensitive: bool,
    max_results: int,
    max_line_chars: int = 512,
) -> tuple[str, str]:
    return _GREP_SCRIPT, _encode_payload(
        {
            "workspace_root": workspace_root,
            "target_path": target_path,
            "pattern": pattern,
            "glob": glob,
            "case_sensitive": case_sensitive,
            "max_results": max_results,
            "max_line_chars": max_line_chars,
        }
    )
