"""Stable workspace identity and user-cache path selection for the source index.

The identity is deliberately derived from the canonical root, its filesystem
identity and the containing Git worktree.  The user cache lives outside the
source tree; when that cannot be established safely the persistent index is
disabled and callers fall back to the strict full read.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

CACHE_ENV = "SPECHELIX_CACHE_DIR"
CACHE_DIRNAME = "spechelix"
INDEX_DIRNAME = "source-index"
INDEX_DATABASE_VERSION = 2  # v2: BLOB path keys + explicit key constraints


@dataclass(frozen=True, slots=True)
class WorkspaceIdentity:
    workspace_id: str
    canonical_root: str
    filesystem_identity: str
    git_root: str | None


def _normal_path(path: Path) -> str:
    return os.path.normcase(str(path))


def _strip_windows_extended(text: str) -> str:
    if os.name != "nt":
        return text
    if text.startswith("\\\\?\\UNC\\"):
        return "\\\\" + text[8:]
    if text.startswith("\\\\?\\") or text.startswith("\\\\.\\"):
        return text[4:]
    return text


def resolved_comparable_path(path: Path | str) -> Path:
    """Resolve Windows extended/UNC aliases to one comparable path form."""

    return Path(_strip_windows_extended(os.fspath(path))).resolve()


def _find_git_root(canonical: Path) -> Path | None:
    for candidate in (canonical, *canonical.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _filesystem_identity(st: os.stat_result) -> str:
    return f"{getattr(st, 'st_dev', 0)}:{getattr(st, 'st_ino', 0)}"


def compute_workspace_identity(root: Path | str) -> WorkspaceIdentity:
    """Return the stable identity for *root* without touching the source tree."""

    canonical_text = _strip_windows_extended(os.fspath(root))
    canonical = Path(_strip_windows_extended(os.path.realpath(canonical_text)))
    st = os.stat(canonical)
    fs_identity = _filesystem_identity(st)
    git_root = _find_git_root(canonical)
    return WorkspaceIdentity(
        workspace_id=_workspace_digest(canonical, fs_identity, git_root),
        canonical_root=str(canonical),
        filesystem_identity=fs_identity,
        git_root=str(git_root) if git_root is not None else None,
    )


def _workspace_digest(
    canonical: Path, filesystem_identity: str, git_root: Path | None
) -> str:
    material = json.dumps(
        {
            "canonical_root": _normal_path(canonical),
            "filesystem_identity": filesystem_identity,
            "git_root": _normal_path(git_root) if git_root is not None else None,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")
    return hashlib.sha256(material).hexdigest()


def user_cache_dir() -> Path | None:
    """Best-effort per-user cache base for SpecHelix; None if undeterminable."""

    override = os.environ.get(CACHE_ENV, "").strip()
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if not base:
            return None
        return Path(base) / CACHE_DIRNAME
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / CACHE_DIRNAME
    home = Path.home()
    return home / ".cache" / CACHE_DIRNAME


def _is_within(path: Path, ancestor: Path) -> bool:
    try:
        return path == ancestor or path.is_relative_to(ancestor)
    except ValueError:
        return False


def safe_cache_dir(root: Path | str, *, cache_dir: Path | str | None = None) -> Path | None:
    """Return a cache directory guaranteed to be outside the source tree.

    An explicit cache override is validated the same way as the default cache;
    a caller cannot accidentally put index files inside the workspace.
    """

    chosen = Path(cache_dir) if cache_dir is not None else user_cache_dir()
    if chosen is None:
        return None
    try:
        resolved = resolved_comparable_path(chosen)
        root_resolved = resolved_comparable_path(root)
    except (OSError, ValueError):
        return None
    if _is_within(resolved, root_resolved):
        return None
    # The source tree also includes the containing Git worktree.  Putting an
    # index beside a nested workspace would dirty that outer repository.
    git_root = _find_git_root(root_resolved)
    if git_root is not None and _is_within(resolved, resolved_comparable_path(git_root)):
        return None
    return resolved


def index_database_path(
    identity: WorkspaceIdentity,
    *,
    root: Path | str,
    cache_dir: Path | str | None = None,
) -> Path | None:
    """Return the per-workspace SQLite path, or None when caching is unsafe."""

    base = safe_cache_dir(root, cache_dir=cache_dir)
    if base is None:
        return None
    # The schema-version namespace leaves old v1/TEXT caches untouched and lets
    # a fresh shadow index be created without deleting another process's DB.
    database = base / INDEX_DIRNAME / f"{identity.workspace_id}.v{INDEX_DATABASE_VERSION}.sqlite3"
    try:
        resolved_database = resolved_comparable_path(database)
        root_resolved = resolved_comparable_path(root)
    except (OSError, ValueError):
        return None
    if _is_within(resolved_database, root_resolved):
        return None
    if identity.git_root is not None:
        try:
            git_resolved = resolved_comparable_path(identity.git_root)
        except (OSError, ValueError):
            return None
        if _is_within(resolved_database, git_resolved):
            return None
    return database
