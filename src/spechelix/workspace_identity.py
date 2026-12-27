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
import re
from dataclasses import dataclass
from pathlib import Path

from .fingerprint import _run_git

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
    git_probe_uncertain: bool = False


def _normal_path(path: Path) -> str:
    return os.path.normcase(str(path))


def _is_windows_namespaced(path: Path | str) -> bool:
    text = os.fspath(path)
    return os.name == "nt" and (text.startswith("\\\\?\\") or text.startswith("\\\\.\\"))


_GIT_DISCOVERY_ENV = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_CONFIG",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS",
)


def _git_boundary(canonical: Path) -> tuple[Path | None, bool]:
    result = _run_git(canonical, ["rev-parse", "--show-toplevel"])
    if result is not None and result.returncode == 0 and result.stdout:
        text = result.stdout.rstrip(b"\r\n").decode("utf-8", errors="surrogateescape")
        if text:
            try:
                return Path(text).resolve(), False
            except (OSError, ValueError):
                pass
    for candidate in (canonical, *canonical.parents):
        if (candidate / ".git").exists():
            return candidate, True
    if any(os.environ.get(name) for name in _GIT_DISCOVERY_ENV):
        return None, True
    return None, False


def _find_git_root(canonical: Path) -> Path | None:
    return _git_boundary(canonical)[0]


def _filesystem_identity(st: os.stat_result) -> str:
    return f"{getattr(st, 'st_dev', 0)}:{getattr(st, 'st_ino', 0)}"


def compute_workspace_identity(root: Path | str) -> WorkspaceIdentity:
    """Return the stable identity for *root* without touching the source tree."""

    canonical = Path(os.path.realpath(os.fspath(root)))
    st = os.stat(canonical)
    fs_identity = _filesystem_identity(st)
    git_root, git_probe_uncertain = _git_boundary(canonical)
    return WorkspaceIdentity(
        workspace_id=_workspace_digest(canonical, fs_identity, git_root),
        canonical_root=str(canonical),
        filesystem_identity=fs_identity,
        git_root=str(git_root) if git_root is not None else None,
        git_probe_uncertain=git_probe_uncertain,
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


def index_current_pointer_path(database: Path) -> Path:
    if database.name.endswith(".sqlite3"):
        return database.with_name(database.name[: -len(".sqlite3")] + ".current")
    return database.with_name(database.name + ".current")


def safe_cache_dir(root: Path | str, *, cache_dir: Path | str | None = None) -> Path | None:
    """Return a cache directory guaranteed to be outside the source tree.

    An explicit cache override is validated the same way as the default cache;
    a caller cannot accidentally put index files inside the workspace.
    """

    chosen = Path(cache_dir) if cache_dir is not None else user_cache_dir()
    if chosen is None:
        return None
    # A Windows namespace alias cannot be ordered without resolving its
    # filesystem object.  Persistent caching must be safe, so stay strict.
    if _is_windows_namespaced(chosen) or _is_windows_namespaced(root):
        return None
    try:
        resolved = chosen.resolve()
        root_resolved = Path(root).resolve()
    except (OSError, ValueError):
        return None
    if _is_within(resolved, root_resolved):
        return None
    # The source tree also includes the containing Git worktree.  Putting an
    # index beside a nested workspace would dirty that outer repository.
    git_root, git_probe_uncertain = _git_boundary(root_resolved)
    if git_probe_uncertain:
        return None
    if git_root is not None and _is_within(resolved, git_root.resolve()):
        return None
    return resolved


def index_database_path(
    identity: WorkspaceIdentity,
    *,
    root: Path | str,
    cache_dir: Path | str | None = None,
) -> Path | None:
    """Return the per-workspace SQLite path, or None when caching is unsafe."""

    if _is_windows_namespaced(identity.canonical_root):
        return None
    if identity.git_root is not None and _is_windows_namespaced(identity.git_root):
        return None
    if identity.git_probe_uncertain:
        return None
    base = safe_cache_dir(root, cache_dir=cache_dir)
    if base is None:
        return None
    # The schema-version namespace leaves old v1/TEXT caches untouched and lets
    # a fresh shadow index be created without deleting another process's DB.
    database = base / INDEX_DIRNAME / f"{identity.workspace_id}.v{INDEX_DATABASE_VERSION}.sqlite3"
    try:
        resolved_database = database.resolve()
        root_resolved = Path(root).resolve()
    except (OSError, ValueError):
        return None
    if _is_within(resolved_database, root_resolved):
        return None
    if identity.git_root is not None:
        try:
            git_resolved = Path(identity.git_root).resolve()
        except (OSError, ValueError):
            return None
        if _is_within(resolved_database, git_resolved):
            return None
    pointer = index_current_pointer_path(database)
    try:
        pointer_bytes = pointer.read_bytes()
    except FileNotFoundError:
        return database
    except (OSError, ValueError):
        return None
    if len(pointer_bytes) > 4096:
        return None
    try:
        pointer_name = pointer_bytes.decode("utf-8").strip()
    except UnicodeError:
        return None
    expected_name = re.compile(
        rf"{re.escape(identity.workspace_id)}\.v{INDEX_DATABASE_VERSION}"
        r"\.rebuild-[0-9a-f]{32}\.sqlite3"
    )
    if expected_name.fullmatch(pointer_name) is None:
        return None
    candidate = database.with_name(pointer_name)
    try:
        candidate_resolved = candidate.resolve()
    except (OSError, ValueError):
        return None
    if not candidate_resolved.is_file():
        return None
    if _is_within(candidate_resolved, root_resolved) or (
        identity.git_root is not None
        and _is_within(candidate_resolved, git_resolved)
    ):
        return None
    database = candidate
    return database
