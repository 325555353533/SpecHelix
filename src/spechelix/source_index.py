"""Disposable SQLite source index, used first in shadow mode only.

The index never owns evidence, report state, or release decisions.  PR-04 can
compare its candidate rows with the strict full read, but no evaluation uses
index conclusions.  The database lives in a per-user cache outside the source
tree and can always be rebuilt by a strict read.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat as stat_module
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .fingerprint import (
    FINGERPRINT_SCHEMA_VERSION,
    POLICY_VERSION,
    SourceSnapshot,
    SourceUnstableError,
    _hash_file_for_snapshot,
    _run_git,
    collect_source,
)
from .workspace_identity import (
    INDEX_DATABASE_VERSION,
    INDEX_DIRNAME,
    WorkspaceIdentity,
    _is_windows_namespaced,
    _is_within,
    compute_workspace_identity,
    index_current_pointer_path,
    index_database_path,
    safe_cache_dir,
)

INDEX_SCHEMA_VERSION = INDEX_DATABASE_VERSION
HASH_ALGORITHM_VERSION = 1
DEFAULT_BUSY_TIMEOUT_MS = 250

STATE_COLUMNS = (
    "workspace_id",
    "canonical_root",
    "filesystem_identity",
    "git_root",
    "git_head",
    "git_index_identity",
    "git_ignore_identity",
    "git_generation",
    "collection_generation",
    "watcher_instance_id",
    "watcher_generation",
    "watcher_continuous",
    "watcher_overflowed",
    "index_schema_version",
    "fingerprint_schema_version",
    "fingerprint_policy_version",
    "generator_version",
    "hash_algorithm_version",
    "rebuild_required",
    "epoch",
)


class IndexUnavailable(RuntimeError):
    """The persistent index cannot be used; callers must use strict recompute."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


class IndexConflict(RuntimeError):
    """An optimistic epoch check failed; discard the candidate and re-read."""

    def __init__(self, expected_epoch: int, actual_epoch: int) -> None:
        self.expected_epoch = expected_epoch
        self.actual_epoch = actual_epoch
        super().__init__(f"index epoch conflict: expected {expected_epoch}, actual {actual_epoch}")


@dataclass(frozen=True, slots=True)
class SourceEntryRow:
    relative_path: str
    kind: str
    size: int | None
    mtime_ns: int | None
    file_id: str | None
    mode: int | None
    content_sha256: str
    hash_algorithm_version: int = HASH_ALGORITHM_VERSION
    git_generation: int = 0
    last_verified_at: str | None = None


@dataclass(frozen=True, slots=True)
class IndexBatch:
    workspace_id: str
    epoch: int
    state: dict[str, Any] | None
    entries: tuple[SourceEntryRow, ...]

    @property
    def rows(self) -> tuple[SourceEntryRow, ...]:
        return self.entries

    def entry_map(self) -> dict[str, SourceEntryRow]:
        return {entry.relative_path: entry for entry in self.entries}


@dataclass(frozen=True, slots=True)
class ShadowOutcome:
    equal: bool
    code_digest: str
    file_count: int
    epoch: int
    rows_inserted: int
    rows_updated: int
    rows_deleted: int
    state_written: bool
    candidate_digest: str
    read_batches: int
    write_transactions: int


@dataclass(frozen=True, slots=True)
class ShadowRun:
    """Result of one opt-in shadow comparison; the strict digest is authoritative."""

    code_digest: str
    file_count: int
    equal: bool | None
    outcome: ShadowOutcome | None
    fallback_reason: str | None


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workspace_state (
    workspace_id TEXT PRIMARY KEY NOT NULL,
    canonical_root TEXT NOT NULL,
    filesystem_identity TEXT NOT NULL,
    git_root TEXT,
    git_head TEXT,
    git_index_identity TEXT,
    git_ignore_identity TEXT,
    git_generation INTEGER NOT NULL DEFAULT 0,
    collection_generation INTEGER NOT NULL DEFAULT 0,
    watcher_instance_id TEXT,
    watcher_generation INTEGER,
    watcher_continuous INTEGER,
    watcher_overflowed INTEGER,
    index_schema_version INTEGER NOT NULL,
    fingerprint_schema_version INTEGER NOT NULL,
    fingerprint_policy_version INTEGER NOT NULL,
    generator_version TEXT,
    hash_algorithm_version INTEGER NOT NULL,
    rebuild_required INTEGER NOT NULL DEFAULT 0,
    epoch INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS source_entries (
    workspace_id TEXT NOT NULL,
    relative_path BLOB NOT NULL,
    kind TEXT NOT NULL,
    size INTEGER,
    mtime_ns INTEGER,
    file_id TEXT,
    mode INTEGER,
    content_sha256 TEXT NOT NULL,
    hash_algorithm_version INTEGER NOT NULL,
    git_generation INTEGER NOT NULL,
    last_verified_at TEXT,
    PRIMARY KEY (workspace_id, relative_path)
);
"""

_ENTRY_COLUMNS = (
    "relative_path",
    "kind",
    "size",
    "mtime_ns",
    "file_id",
    "mode",
    "content_sha256",
    "hash_algorithm_version",
    "git_generation",
    "last_verified_at",
)


_STATE_REQUIRED_NOT_NULL = frozenset(
    {
        "workspace_id",
        "canonical_root",
        "filesystem_identity",
        "git_generation",
        "collection_generation",
        "index_schema_version",
        "fingerprint_schema_version",
        "fingerprint_policy_version",
        "hash_algorithm_version",
        "rebuild_required",
        "epoch",
    }
)
_ENTRY_REQUIRED_NOT_NULL = frozenset(
    {
        "workspace_id",
        "relative_path",
        "kind",
        "content_sha256",
        "hash_algorithm_version",
        "git_generation",
    }
)
_STATE_COLUMN_TYPES = {
    "workspace_id": "TEXT",
    "canonical_root": "TEXT",
    "filesystem_identity": "TEXT",
    "git_root": "TEXT",
    "git_head": "TEXT",
    "git_index_identity": "TEXT",
    "git_ignore_identity": "TEXT",
    "git_generation": "INTEGER",
    "collection_generation": "INTEGER",
    "watcher_instance_id": "TEXT",
    "watcher_generation": "INTEGER",
    "watcher_continuous": "INTEGER",
    "watcher_overflowed": "INTEGER",
    "index_schema_version": "INTEGER",
    "fingerprint_schema_version": "INTEGER",
    "fingerprint_policy_version": "INTEGER",
    "generator_version": "TEXT",
    "hash_algorithm_version": "INTEGER",
    "rebuild_required": "INTEGER",
    "epoch": "INTEGER",
}
_ENTRY_COLUMN_TYPES = {
    "workspace_id": "TEXT",
    "relative_path": "BLOB",
    "kind": "TEXT",
    "size": "INTEGER",
    "mtime_ns": "INTEGER",
    "file_id": "TEXT",
    "mode": "INTEGER",
    "content_sha256": "TEXT",
    "hash_algorithm_version": "INTEGER",
    "git_generation": "INTEGER",
    "last_verified_at": "TEXT",
}
_STATE_PK = ("workspace_id",)
_ENTRY_PK = ("workspace_id", "relative_path")


def _validate_schema(connection: sqlite3.Connection) -> None:
    """Check columns, declared types, NOT NULL flags and key order."""

    expectations = (
        ("workspace_state", _STATE_COLUMN_TYPES, _STATE_REQUIRED_NOT_NULL, _STATE_PK),
        ("source_entries", _ENTRY_COLUMN_TYPES, _ENTRY_REQUIRED_NOT_NULL, _ENTRY_PK),
    )
    for table, types, required_not_null, expected_pk in expectations:
        rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
        info = {row[1]: row for row in rows}
        if set(info) != set(types):
            missing = set(types) - set(info)
            extra = set(info) - set(types)
            raise IndexUnavailable(
                "index-schema-mismatch",
                f"{table} columns mismatch: missing={sorted(missing)} extra={sorted(extra)}",
            )
        for column, expected_type in types.items():
            if str(info[column][2]).upper() != expected_type:
                raise IndexUnavailable(
                    "index-schema-mismatch",
                    f"{table}.{column} type is {info[column][2]!r}, expected {expected_type}",
                )
            is_not_null = bool(info[column][3])
            if column in required_not_null and not is_not_null:
                raise IndexUnavailable(
                    "index-schema-mismatch", f"{table}.{column} must be NOT NULL"
                )
            if column not in required_not_null and is_not_null:
                raise IndexUnavailable(
                    "index-schema-mismatch", f"{table}.{column} unexpected NOT NULL"
                )
        pk_order = tuple(
            name for _, name in sorted((int(row[5]), name) for name, row in info.items() if row[5])
        )
        if pk_order != expected_pk:
            raise IndexUnavailable(
                "index-schema-mismatch", f"{table} primary key is {pk_order}, expected {expected_pk}"
            )


def _initialize_schema(connection: sqlite3.Connection) -> bool:
    """Recheck under the write lock and initialize in one durable transaction.

    Returns False when a concurrent opener already initialized the database.
    """

    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("BEGIN IMMEDIATE")
    try:
        version_row = connection.execute("PRAGMA user_version").fetchone()
        version = int(version_row[0]) if version_row is not None else 0
        if version == INDEX_SCHEMA_VERSION:
            connection.execute("COMMIT")
            return False
        if version != 0:
            raise IndexUnavailable("index-schema-version", f"database user_version={version}")
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        if tables:
            raise IndexUnavailable(
                "index-schema-version", "existing tables but pragma user_version is 0"
            )
        for statement in _SCHEMA_SQL.split(";"):
            if statement.strip():
                connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {INDEX_SCHEMA_VERSION}")
        connection.execute("COMMIT")
        return True
    except BaseException:
        with suppress(sqlite3.Error):
            connection.execute("ROLLBACK")
        raise


def _path_value(relative_path: str) -> bytes:
    """Round-trip surrogate-escaped paths losslessly as one canonical BLOB key."""

    return os.fsencode(relative_path)


def _path_from_db(value: Any) -> str:
    if isinstance(value, bytes):
        return os.fsdecode(value)
    return str(value)


def _row_from_db(row: sqlite3.Row) -> SourceEntryRow:
    raw_path = row["relative_path"]
    if not isinstance(raw_path, bytes):
        raise ValueError(f"invalid stored path type: {type(raw_path).__name__}")
    checksum = row["content_sha256"]
    if (
        not isinstance(checksum, str)
        or len(checksum) != 64
        or any(character not in "0123456789abcdef" for character in checksum)
    ):
        raise ValueError("content_sha256 must be 64 lowercase hexadecimal characters")
    return SourceEntryRow(
        relative_path=_path_from_db(raw_path),
        kind=row["kind"],
        size=row["size"],
        mtime_ns=row["mtime_ns"],
        file_id=row["file_id"],
        mode=row["mode"],
        content_sha256=checksum,
        hash_algorithm_version=row["hash_algorithm_version"],
        git_generation=row["git_generation"],
        last_verified_at=row["last_verified_at"],
    )


def _state_from_db(row: sqlite3.Row) -> dict[str, Any]:
    state = dict(row)
    for key in ("watcher_continuous", "watcher_overflowed"):
        raw = state.get(key)
        if raw is not None:
            if isinstance(raw, bool) or not isinstance(raw, int) or raw not in (0, 1):
                raise ValueError(f"{key} must be 0 or 1")
            state[key] = bool(raw)
    if state.get("rebuild_required") is not None:
        raw = state["rebuild_required"]
        if isinstance(raw, bool) or not isinstance(raw, int) or raw not in (0, 1):
            raise ValueError("rebuild_required must be 0 or 1")
        state["rebuild_required"] = bool(raw)
    return state


_MAX_GENERATION_VALUE = 2**63 - 2
_SQLITE_INTEGER_MIN = -(2**63)
_SQLITE_INTEGER_MAX = 2**63 - 1


def _validate_state_values(state: dict[str, Any]) -> None:
    """Reject malformed counters before they can be incremented or converted."""

    for field in ("epoch", "git_generation", "collection_generation"):
        value = state.get(field)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            or value > _MAX_GENERATION_VALUE
        ):
            raise ValueError(f"{field} must be an integer in [0, {_MAX_GENERATION_VALUE}]")
    watcher_generation = state.get("watcher_generation")
    if watcher_generation is not None and (
        isinstance(watcher_generation, bool)
        or not isinstance(watcher_generation, int)
        or watcher_generation < 0
    ):
        raise ValueError("watcher_generation must be null or a non-negative integer")


def _next_generation(previous: dict[str, Any], field: str, *, changed: bool) -> int:
    current = int(previous.get(field, 0))
    if not changed:
        return current
    if current >= _MAX_GENERATION_VALUE:
        raise IndexUnavailable("invalid-index-state", f"{field} is exhausted")
    return current + 1


def _next_git_generation(
    previous: dict[str, Any], snapshot: SourceSnapshot
) -> int:
    return _next_generation(
        previous,
        "git_generation",
        changed=previous.get("git_head") != snapshot.git_context.head,
    )


def _state_identity_problem(
    state: dict[str, Any], identity: WorkspaceIdentity, workspace_id: str
) -> str | None:
    for field in ("workspace_id", "canonical_root", "filesystem_identity", "git_root"):
        if field not in state:
            return f"{field} is missing"
    if state.get("workspace_id") != workspace_id:
        return "workspace_id does not match"
    if state.get("canonical_root") != identity.canonical_root:
        return "canonical_root does not match"
    if state.get("filesystem_identity") != identity.filesystem_identity:
        return "filesystem_identity does not match"
    if state.get("git_root") != identity.git_root:
        return "git_root does not match"
    return None


def code_digest_from_entries(entries: Iterable[SourceEntryRow]) -> str:
    """Recompose the v2 code digest using Python string order, never SQL order."""

    digest = hashlib.sha256()
    for entry in sorted(entries, key=lambda item: item.relative_path):
        digest.update(entry.relative_path.encode("utf-8", errors="surrogateescape"))
        digest.update(b"\0")
        digest.update(entry.content_sha256.encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _stat_token(path: Path) -> str | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return f"{st.st_size}:{st.st_mtime_ns}:{getattr(st, 'st_ino', 0)}"


def _git_dir(git_root: str | None) -> Path | None:
    if git_root is None:
        return None
    dotgit = Path(git_root) / ".git"
    if dotgit.is_dir():
        return dotgit
    if dotgit.is_file():
        try:
            first = dotgit.read_text(encoding="utf-8").strip().splitlines()[0]
        except (OSError, UnicodeError, IndexError):
            return None
        if first.startswith("gitdir:"):
            try:
                return (Path(git_root) / first[len("gitdir:") :].strip()).resolve()
            except (OSError, ValueError):
                return None
    return None


def _git_metadata_dir(context: Path, git_root: str | None) -> Path | None:
    result = _run_git(context, ["rev-parse", "--absolute-git-dir"])
    if result is not None and result.returncode == 0 and result.stdout:
        text = result.stdout.rstrip(b"\r\n").decode("utf-8", errors="surrogateescape")
        if text:
            try:
                return Path(text).resolve()
            except (OSError, ValueError):
                pass
    return _git_dir(git_root)


def _git_common_dir(git_dir: Path | None) -> Path | None:
    if git_dir is None:
        return None
    commondir = git_dir / "commondir"
    try:
        relative = commondir.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return git_dir
    if not relative:
        return git_dir
    try:
        return (git_dir / relative).resolve()
    except (OSError, ValueError):
        return None


def _is_directory_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        return bool(isjunction(path)) if isjunction is not None else False
    except OSError:
        return True


def _is_git_ignored_directory(context: Path, child: Path) -> bool:
    try:
        relative = child.relative_to(context).as_posix()
    except ValueError:
        return False
    result = _run_git(context, ["check-ignore", "--no-index", "-q", "--", relative])
    return result is not None and result.returncode == 0


def _git_ignore_token(
    git_root: str | None, snapshot: SourceSnapshot | None = None
) -> str | None:
    if git_root is None:
        return None
    root = Path(git_root)
    snapshot_root = snapshot.root if snapshot is not None else root
    digest = hashlib.sha256()
    seen = False
    git_dir = _git_metadata_dir(snapshot_root, git_root)
    common_dir = _git_common_dir(git_dir)
    candidates: dict[str, tuple[Path, str]] = {}

    def add(candidate: Path) -> None:
        try:
            label = candidate.relative_to(root).as_posix()
        except ValueError:
            label = str(candidate)
        candidates.setdefault(str(candidate), (candidate, label))

    # Probe rule files only in directories that Git actually visits: the
    # snapshot's ancestor directories.  Never walk ignored directories or
    # follow junctions merely to look for .gitignore files.
    directories: set[Path] = {root}
    directory = snapshot_root
    while directory != root and directory.parent != directory:
        try:
            directory.relative_to(root)
        except ValueError:
            break
        directories.add(directory)
        directory = directory.parent
    pending = [snapshot_root]
    while pending:
        current = pending.pop()
        try:
            child_entries = list(os.scandir(current))
        except (OSError, ValueError):
            continue
        for entry in child_entries:
            try:
                is_directory = entry.is_dir()
            except OSError:
                continue
            if not is_directory:
                continue
            name = entry.name
            if name == ".git":
                continue
            if current == snapshot_root and name == ".spechelix":
                continue
            child = Path(entry.path)
            if child in directories or _is_directory_link(child):
                continue
            if _is_git_ignored_directory(snapshot_root, child):
                continue
            directories.add(child)
            pending.append(child)
    for item in sorted(directories, key=lambda path: (len(path.parts), str(path))):
        try:
            entries = list(os.scandir(item))
        except (OSError, ValueError):
            continue
        for entry in entries:
            name = entry.name
            match = name.lower() == ".gitignore" if os.name == "nt" else name == ".gitignore"
            if match:
                add(Path(entry.path))
    if common_dir is not None:
        add(common_dir / "info" / "exclude")
    excludes = _run_git(root, ["config", "-z", "--path", "--get", "core.excludesFile"])
    excludes_path: Path | None = None
    if excludes is not None and excludes.returncode == 0:
        raw = excludes.stdout[:-1] if excludes.stdout.endswith(b"\0") else excludes.stdout
        text = raw.decode("utf-8", errors="surrogateescape")
        if text:
            excludes_path = Path(text)
            if not excludes_path.is_absolute():
                excludes_path = root / excludes_path
    if excludes_path is None:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        if xdg:
            excludes_path = Path(xdg) / "git" / "ignore"
        else:
            home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
            if home:
                excludes_path = Path(home) / ".config" / "git" / "ignore"
    if excludes_path is not None:
        add(excludes_path)
    for candidate, label in candidates.values():
        try:
            data = candidate.read_bytes()
        except (OSError, ValueError):
            continue
        seen = True
        digest.update(b"\0ignore\0")
        digest.update(os.fsencode(label))
        digest.update(b"\0")
        digest.update(data)
    return digest.hexdigest() if seen else None


def _validated_database_path(identity: WorkspaceIdentity, path: Path) -> Path:
    """Reject any path that can alias or hard-link into the source tree."""

    if _is_windows_namespaced(identity.canonical_root) or (
        identity.git_root is not None and _is_windows_namespaced(identity.git_root)
    ):
        raise IndexUnavailable("unsafe-index-path", "workspace uses a Windows namespace path")
    if identity.git_probe_uncertain:
        raise IndexUnavailable("unsafe-index-path", "Git worktree boundary is uncertain")
    if _is_windows_namespaced(path):
        raise IndexUnavailable("unsafe-index-path", "Windows namespace path is not allowed")
    try:
        resolved = path.resolve()
        root = Path(identity.canonical_root).resolve()
    except (OSError, ValueError) as exc:
        raise IndexUnavailable("unsafe-index-path", str(exc)) from exc
    if _is_windows_namespaced(resolved):
        raise IndexUnavailable("unsafe-index-path", "resolved namespace path is not allowed")
    if _is_within(resolved, root):
        raise IndexUnavailable("unsafe-index-path", "database path is inside the source root")
    if identity.git_root is not None:
        try:
            git_root = Path(identity.git_root).resolve()
        except (OSError, ValueError) as exc:
            raise IndexUnavailable("unsafe-index-path", str(exc)) from exc
        if _is_within(resolved, git_root):
            raise IndexUnavailable("unsafe-index-path", "database path is inside the Git root")
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = resolved if not suffix else resolved.with_name(resolved.name + suffix)
        try:
            info = os.lstat(candidate)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise IndexUnavailable("unsafe-index-path", str(exc)) from exc
        if stat_module.S_ISLNK(info.st_mode) or not stat_module.S_ISREG(info.st_mode):
            raise IndexUnavailable("unsafe-index-path", f"{candidate.name} is not a regular file")
        if getattr(info, "st_nlink", 1) > 1:
            raise IndexUnavailable(
                "unsafe-index-path", f"{candidate.name} has multiple hard links"
            )
    return resolved


def entries_for_snapshot(
    root: Path, snapshot: SourceSnapshot, *, git_generation: int = 0
) -> tuple[SourceEntryRow, ...]:
    """Build source rows from one strict SourceSnapshot (full content read)."""

    now = _timestamp()
    rows: list[SourceEntryRow] = []
    for relative_path in snapshot.paths:
        path = root / relative_path
        st = os.lstat(path)
        kind = "symlink" if stat_module.S_ISLNK(st.st_mode) else "file"
        mtime_ns = int(st.st_mtime_ns)
        size = int(st.st_size)
        if not _SQLITE_INTEGER_MIN <= mtime_ns <= _SQLITE_INTEGER_MAX:
            raise IndexUnavailable(
                "unsupported-file-metadata", "mtime_ns is outside SQLite INTEGER range"
            )
        if not _SQLITE_INTEGER_MIN <= size <= _SQLITE_INTEGER_MAX:
            raise IndexUnavailable(
                "unsupported-file-metadata", "size is outside SQLite INTEGER range"
            )
        file_id = (
            f"{getattr(st, 'st_dev', 0)}:{st.st_ino}"
            if getattr(st, "st_ino", 0) not in (0, None)
            else None
        )
        rows.append(
            SourceEntryRow(
                relative_path=relative_path,
                kind=kind,
                size=size,
                mtime_ns=mtime_ns,
                file_id=file_id,
                mode=int(st.st_mode),
                content_sha256=_hash_file_for_snapshot(path),
                git_generation=git_generation,
                last_verified_at=now,
            )
        )
    return tuple(rows)


def _state_for_epoch(
    identity: WorkspaceIdentity,
    snapshot: SourceSnapshot,
    previous: dict[str, Any] | None,
    *,
    epoch: int,
) -> dict[str, Any]:
    previous = previous or {}
    git_head = snapshot.git_context.head
    git_generation = _next_git_generation(previous, snapshot)
    git_dir = _git_metadata_dir(snapshot.root, identity.git_root)
    return {
        "workspace_id": identity.workspace_id,
        "canonical_root": identity.canonical_root,
        "filesystem_identity": identity.filesystem_identity,
        "git_root": identity.git_root,
        "git_head": git_head,
        "git_index_identity": _stat_token(git_dir / "index") if git_dir is not None else None,
        "git_ignore_identity": _git_ignore_token(identity.git_root, snapshot),
        "git_generation": git_generation,
        "collection_generation": int(previous.get("collection_generation", 0)),
        "watcher_instance_id": previous.get("watcher_instance_id"),
        "watcher_generation": previous.get("watcher_generation"),
        "watcher_continuous": previous.get("watcher_continuous"),
        "watcher_overflowed": previous.get("watcher_overflowed"),
        "index_schema_version": INDEX_SCHEMA_VERSION,
        "fingerprint_schema_version": FINGERPRINT_SCHEMA_VERSION,
        "fingerprint_policy_version": POLICY_VERSION,
        "generator_version": __version__,
        "hash_algorithm_version": HASH_ALGORITHM_VERSION,
        "rebuild_required": False,
        "epoch": epoch,
    }


class SourceIndex:
    """One disposable SQLite handle bound to a single workspace identity."""

    def __init__(
        self,
        path: Path,
        identity: WorkspaceIdentity,
        *,
        connection: sqlite3.Connection,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> None:
        self.path = path
        self.identity = identity
        self.connection = connection
        self.busy_timeout_ms = busy_timeout_ms
        self.sql_trace: list[str] = []
        self.connection.set_trace_callback(self.sql_trace.append)

    @classmethod
    def open(
        cls,
        identity: WorkspaceIdentity,
        path: Path,
        *,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> SourceIndex:
        path = Path(path)
        path = _validated_database_path(identity, path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(str(path), timeout=busy_timeout_ms / 1000)
        except (OSError, sqlite3.Error) as exc:
            raise IndexUnavailable("database-open-failed", str(exc)) from exc
        connection.row_factory = sqlite3.Row
        try:
            connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
            connection.execute("PRAGMA synchronous = NORMAL")
            version_row = connection.execute("PRAGMA user_version").fetchone()
            version = int(version_row[0]) if version_row is not None else 0
            if version not in (0, INDEX_SCHEMA_VERSION):
                raise IndexUnavailable("index-schema-version", f"database user_version={version}")
            if version == 0:
                _initialize_schema(connection)
                _validate_schema(connection)
            else:
                _validate_schema(connection)
                mode_row = connection.execute("PRAGMA journal_mode").fetchone()
                mode = str(mode_row[0]).lower() if mode_row is not None else ""
                if mode != "wal":
                    connection.execute("PRAGMA journal_mode = WAL")
        except IndexUnavailable:
            connection.close()
            raise
        except sqlite3.Error as exc:
            connection.close()
            raise IndexUnavailable("database-error", str(exc)) from exc
        return cls(path, identity, connection=connection, busy_timeout_ms=busy_timeout_ms)

    def close(self) -> None:
        from contextlib import suppress

        with suppress(sqlite3.Error):
            self.connection.set_trace_callback(None)
        self.connection.close()

    def __enter__(self) -> SourceIndex:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @contextmanager
    def _transaction(self, kind: str) -> Iterator[None]:
        try:
            self.connection.execute(f"BEGIN {kind}")
            try:
                yield
            except Exception:
                self.connection.execute("ROLLBACK")
                raise
            else:
                self.connection.execute("COMMIT")
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            reason = "database-busy" if "locked" in message or "busy" in message else "database-error"
            raise IndexUnavailable(reason, str(exc)) from exc
        except sqlite3.Error as exc:
            raise IndexUnavailable("database-error", str(exc)) from exc
        except (UnicodeError, ValueError, TypeError, OverflowError) as exc:
            raise IndexUnavailable("invalid-index-state", str(exc)) from exc

    def read_consistent_batch(self, workspace_id: str) -> IndexBatch:
        """Read state + every row for a workspace in one read transaction."""

        if workspace_id != self.identity.workspace_id:
            raise ValueError("workspace_id does not match this index handle's identity")
        try:
            with self._transaction("DEFERRED"):
                state_rows = self.connection.execute(
                    "SELECT * FROM workspace_state WHERE workspace_id = ?", (workspace_id,)
                ).fetchall()
                rows = self.connection.execute(
                    f"SELECT {', '.join(_ENTRY_COLUMNS)} FROM source_entries "
                    "WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchall()
            if len(state_rows) > 1:
                raise ValueError("duplicate workspace_state rows for one workspace_id")
            state = _state_from_db(state_rows[0]) if state_rows else None
            if state is not None:
                problem = _state_identity_problem(state, self.identity, workspace_id)
                if problem is not None:
                    raise ValueError(f"workspace_state identity mismatch: {problem}")
                _validate_state_values(state)
            entries = tuple(_row_from_db(row) for row in rows)
            if len({entry.relative_path for entry in entries}) != len(entries):
                raise ValueError("duplicate logical path after decoding stored rows")
            epoch = 0
            if state is not None:
                epoch = state["epoch"]
            return IndexBatch(workspace_id=workspace_id, epoch=epoch, state=state, entries=entries)
        except IndexUnavailable:
            raise
        except (sqlite3.Error, KeyError, TypeError, ValueError, UnicodeError) as exc:
            raise IndexUnavailable("invalid-index-state", str(exc)) from exc

    def _upsert_rows(
        self, workspace_id: str, rows: Sequence[SourceEntryRow]
    ) -> None:
        if not rows:
            return
        statement = (
            "INSERT INTO source_entries (workspace_id, "
            + ", ".join(_ENTRY_COLUMNS)
            + ") VALUES ("
            + ", ".join("?" for _ in range(len(_ENTRY_COLUMNS) + 1))
            + ") ON CONFLICT(workspace_id, relative_path) DO UPDATE SET "
            + ", ".join(f"{column}=excluded.{column}" for column in _ENTRY_COLUMNS[1:])
        )
        self.connection.executemany(
            statement,
            tuple(
                (
                    workspace_id,
                    _path_value(row.relative_path),
                    row.kind,
                    row.size,
                    row.mtime_ns,
                    row.file_id,
                    row.mode,
                    row.content_sha256,
                    row.hash_algorithm_version,
                    row.git_generation,
                    row.last_verified_at,
                )
                for row in rows
            ),
        )

    def _delete_rows(self, workspace_id: str, paths: Sequence[str]) -> None:
        if not paths:
            return
        self.connection.executemany(
            "DELETE FROM source_entries WHERE workspace_id = ? AND relative_path = ?",
            [(workspace_id, _path_value(path)) for path in paths],
        )

    def _publish_state(self, state: dict[str, Any]) -> None:
        placeholders = ", ".join("?" for _ in STATE_COLUMNS)
        self.connection.execute(
            f"INSERT OR REPLACE INTO workspace_state ({', '.join(STATE_COLUMNS)}) "
            f"VALUES ({placeholders})",
            tuple(state.get(column) for column in STATE_COLUMNS),
        )

    def publish_shadow(
        self,
        workspace_id: str,
        *,
        expected_epoch: int,
        upserts: Sequence[SourceEntryRow],
        deletes: Sequence[str],
        state: dict[str, Any],
        expected_entries: Sequence[SourceEntryRow] | None = None,
    ) -> int:
        """Upsert only changed rows and publish state after an epoch check."""

        if workspace_id != self.identity.workspace_id:
            raise ValueError("workspace_id does not match this index handle's identity")
        problem = _state_identity_problem(state, self.identity, workspace_id)
        if problem is not None:
            raise ValueError(f"state {problem}")
        _validate_state_values(state)
        if (
            isinstance(expected_epoch, bool)
            or not isinstance(expected_epoch, int)
            or expected_epoch < 0
            or expected_epoch >= _MAX_GENERATION_VALUE
        ):
            raise IndexUnavailable("invalid-index-state", "expected_epoch is invalid or exhausted")
        if expected_entries is None:
            raise ValueError("expected_entries is required to publish a shadow batch")
        with self._transaction("IMMEDIATE"):
            epoch_rows = self.connection.execute(
                "SELECT epoch FROM workspace_state WHERE workspace_id = ?", (workspace_id,)
            ).fetchall()
            if len(epoch_rows) > 1:
                raise IndexUnavailable(
                    "invalid-index-state", "duplicate workspace_state rows for one workspace_id"
                )
            raw_epoch = epoch_rows[0][0] if epoch_rows else 0
            if (
                isinstance(raw_epoch, bool)
                or not isinstance(raw_epoch, int)
                or raw_epoch < 0
                or raw_epoch > _MAX_GENERATION_VALUE
            ):
                raise IndexUnavailable("invalid-index-state", "workspace_state.epoch is invalid")
            actual_epoch = raw_epoch
            if actual_epoch != expected_epoch:
                raise IndexConflict(expected_epoch, actual_epoch)
            self._upsert_rows(workspace_id, upserts)
            self._delete_rows(workspace_id, deletes)
            new_state = dict(state)
            new_state["epoch"] = expected_epoch + 1
            self._publish_state(new_state)
            state_rows = self.connection.execute(
                "SELECT * FROM workspace_state WHERE workspace_id = ?", (workspace_id,)
            ).fetchall()
            if len(state_rows) != 1:
                raise IndexUnavailable(
                    "post-write-verification-failed",
                    f"persisted workspace_state row count is {len(state_rows)}",
                )
            saved_state = _state_from_db(state_rows[0])
            if any(saved_state.get(column) != new_state.get(column) for column in STATE_COLUMNS):
                raise IndexUnavailable(
                    "post-write-verification-failed",
                    "persisted workspace_state does not match the published state",
                )
            if expected_entries is not None:
                saved_rows = self.connection.execute(
                    f"SELECT {', '.join(_ENTRY_COLUMNS)} FROM source_entries "
                    "WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchall()
                persisted = tuple(_row_from_db(row) for row in saved_rows)
                persisted_map = {entry.relative_path: entry for entry in persisted}
                if (
                    len(persisted) != len(expected_entries)
                    or len(persisted_map) != len(persisted)
                    or code_digest_from_entries(persisted)
                    != code_digest_from_entries(expected_entries)
                    or {
                        path: _entry_signature(entry) for path, entry in persisted_map.items()
                    }
                    != {
                        entry.relative_path: _entry_signature(entry)
                        for entry in expected_entries
                    }
                ):
                    raise IndexUnavailable(
                        "post-write-verification-failed",
                        "persisted rows do not match the strict candidate",
                    )
        return expected_epoch + 1

    def shadow_sync(self, root: Path | str) -> ShadowOutcome:
        """Read the base epoch first, then compare a fresh strict source snapshot."""

        root = Path(root).resolve()
        if root != Path(self.identity.canonical_root).resolve():
            raise ValueError("root does not match this index handle's workspace identity")
        try:
            current = compute_workspace_identity(root)
        except OSError as exc:
            raise IndexUnavailable("workspace-identity-unavailable", str(exc)) from exc
        if current.workspace_id != self.identity.workspace_id:
            raise IndexUnavailable("workspace-identity-changed", "canonical identity changed")

        before_count = len(self.sql_trace)
        # Order is part of the consistency protocol: base epoch -> strict scan.
        base = self.read_consistent_batch(self.identity.workspace_id)
        if base.epoch >= _MAX_GENERATION_VALUE:
            raise IndexUnavailable("invalid-index-state", "epoch is too large to advance")
        previous = base.state or {}
        try:
            snapshot = collect_source(root)
            git_generation = _next_git_generation(previous, snapshot)
            rows = entries_for_snapshot(root, snapshot, git_generation=git_generation)
        except (OSError, ValueError, UnicodeError, SourceUnstableError) as exc:
            raise IndexUnavailable("source-unstable", str(exc)) from exc
        candidate_digest = code_digest_from_entries(rows)
        equal = candidate_digest == snapshot.code_digest and len(rows) == snapshot.file_count
        if not equal:
            raise IndexUnavailable(
                "candidate-digest-mismatch",
                "candidate rows do not reproduce the strict snapshot digest",
            )
        old = base.entry_map()
        upserts = tuple(
            row
            for row in rows
            if old.get(row.relative_path) is None
            or _entry_changed(old[row.relative_path], row)
        )
        inserted = sum(1 for row in upserts if row.relative_path not in old)
        updated = len(upserts) - inserted
        current_paths = {row.relative_path for row in rows}
        deletes = tuple(sorted(path for path in old if path not in current_paths))
        collection_changed = base.state is None or bool(inserted or deletes)
        if collection_changed:
            _next_generation(previous, "collection_generation", changed=True)
        try:
            state = _state_for_epoch(
                self.identity, snapshot, base.state, epoch=base.epoch + 1
            )
            if collection_changed:
                state["collection_generation"] = _next_generation(
                    previous, "collection_generation", changed=True
                )
            state_changed = base.state is not None and any(
                state.get(column) != base.state.get(column)
                for column in STATE_COLUMNS
                if column not in {"epoch", "collection_generation"}
            )
        except (UnicodeError, ValueError, OverflowError) as exc:
            raise IndexUnavailable("invalid-index-state", str(exc)) from exc
        write_transactions = 0
        epoch = base.epoch
        state_written = False
        if upserts or deletes or base.state is None or state_changed:
            epoch = self.publish_shadow(
                self.identity.workspace_id,
                expected_epoch=base.epoch,
                upserts=upserts,
                deletes=deletes,
                state=state,
                expected_entries=rows,
            )
            write_transactions = 1
            state_written = True
        read_batches = _count_selects(self.sql_trace[before_count:])
        return ShadowOutcome(
            equal=equal,
            code_digest=snapshot.code_digest,
            file_count=snapshot.file_count,
            epoch=epoch,
            rows_inserted=inserted,
            rows_updated=updated,
            rows_deleted=len(deletes),
            state_written=state_written,
            candidate_digest=candidate_digest,
            read_batches=read_batches,
            write_transactions=write_transactions,
        )


def _entry_changed(old: SourceEntryRow, new: SourceEntryRow) -> bool:
    return (
        old.kind,
        old.size,
        old.mtime_ns,
        old.file_id,
        old.mode,
        old.content_sha256,
        old.hash_algorithm_version,
        old.git_generation,
    ) != (
        new.kind,
        new.size,
        new.mtime_ns,
        new.file_id,
        new.mode,
        new.content_sha256,
        new.hash_algorithm_version,
        new.git_generation,
    )


def _entry_signature(entry: SourceEntryRow) -> tuple[object, ...]:
    return (
        entry.kind,
        entry.size,
        entry.mtime_ns,
        entry.file_id,
        entry.mode,
        entry.content_sha256,
        entry.hash_algorithm_version,
        entry.git_generation,
    )


def _count_selects(trace: Sequence[str]) -> int:
    return sum(1 for statement in trace if statement.lstrip().upper().startswith("SELECT "))


def _is_rebuildable_unavailable(exc: IndexUnavailable) -> bool:
    if exc.reason in {"database-open-failed", "index-schema-version", "index-schema-mismatch"}:
        return True
    if exc.reason == "database-error":
        detail = exc.detail.lower()
        return any(
            marker in detail
            for marker in ("malformed", "not a database", "corrupt", "integrity")
        )
    return False


def _remove_rebuild_files(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(str(path) + suffix)
        with suppress(OSError):
            candidate.unlink(missing_ok=True)


def _publish_rebuild_pointer(default: Path, candidate: Path) -> None:
    pointer = index_current_pointer_path(default)
    expected = _REBUILD_POINTER_EXPECTATIONS.get(str(pointer))
    if expected is not None and _pointer_state(pointer) != expected:
        raise IndexUnavailable("rebuild-conflict", "index pointer changed before publish")
    temporary = pointer.with_name(
        pointer.name + f".{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    try:
        with temporary.open("wb") as stream:
            stream.write(candidate.name.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, pointer)
    except OSError as exc:
        with suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise IndexUnavailable("rebuild-publish-failed", str(exc)) from exc


def _pointer_state(pointer: Path) -> tuple[str, bytes]:
    try:
        return ("file", pointer.read_bytes())
    except FileNotFoundError:
        return ("missing", b"")
    except OSError:
        return ("unreadable", b"")


_REBUILD_POINTER_EXPECTATIONS: dict[str, tuple[str, bytes]] = {}


def rebuild_source_index(
    root: Path | str,
    *,
    cache_dir: Path | str | None = None,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> ShadowOutcome:
    """Build a fresh checked index in a new file, then switch the pointer.

    Existing database/WAL/SHM files remain untouched for readers that still
    hold them.  The pointer is replaced atomically after full population.
    """

    root_path = Path(root)
    identity = compute_workspace_identity(root_path)
    base = safe_cache_dir(root_path, cache_dir=cache_dir)
    if base is None or index_database_path(identity, root=root_path, cache_dir=cache_dir) is None:
        raise IndexUnavailable("cache-path-unavailable")
    default = base / INDEX_DIRNAME / f"{identity.workspace_id}.v{INDEX_SCHEMA_VERSION}.sqlite3"
    candidate = default.with_name(
        default.name[:-len(".sqlite3")] + f".rebuild-{uuid.uuid4().hex}.sqlite3"
    )
    pointer = index_current_pointer_path(default)
    before_pointer = _pointer_state(pointer)
    try:
        with SourceIndex.open(identity, candidate, busy_timeout_ms=busy_timeout_ms) as index:
            outcome = index.shadow_sync(root_path)
            batch = index.read_consistent_batch(identity.workspace_id)
            if (
                outcome.equal is not True
                or batch.epoch != outcome.epoch
                or len(batch.entries) != outcome.file_count
                or code_digest_from_entries(batch.entries) != outcome.code_digest
            ):
                raise IndexUnavailable("rebuild-verification-failed")
    except BaseException:
        _remove_rebuild_files(candidate)
        raise
    if _pointer_state(pointer) != before_pointer:
        _remove_rebuild_files(candidate)
        raise IndexUnavailable("rebuild-conflict", "index pointer changed during rebuild")
    _REBUILD_POINTER_EXPECTATIONS[str(pointer)] = before_pointer
    try:
        _publish_rebuild_pointer(default, candidate)
    except BaseException:
        _remove_rebuild_files(candidate)
        raise
    finally:
        _REBUILD_POINTER_EXPECTATIONS.pop(str(pointer), None)
    return outcome


def open_source_index(
    root: Path | str,
    *,
    cache_dir: Path | str | None = None,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> SourceIndex:
    """Open the per-workspace index or raise ``IndexUnavailable`` for fallback."""

    root_path = Path(root)
    identity = compute_workspace_identity(root_path)
    cache = safe_cache_dir(root_path, cache_dir=cache_dir)
    if cache is None:
        raise IndexUnavailable("cache-path-unavailable")
    database = index_database_path(identity, root=root_path, cache_dir=cache)
    if database is None:
        raise IndexUnavailable("cache-path-unavailable")
    return SourceIndex.open(identity, database, busy_timeout_ms=busy_timeout_ms)


def strict_only_reason(root: Path | str, *, cache_dir: Path | str | None = None) -> str | None:
    """Explain why a persistent index would be disabled (None when available)."""

    try:
        root_path = Path(root)
        if safe_cache_dir(root_path, cache_dir=cache_dir) is None:
            return "cache-path-unavailable"
        return None
    except OSError as exc:
        return f"cache-path-unavailable: {exc}"


def run_shadow(
    root: Path | str,
    *,
    cache_dir: Path | str | None = None,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> ShadowRun:
    """Strict read plus one shadow comparison; never lets the index decide."""

    root_path = Path(root)
    try:
        index = open_source_index(
            root_path, cache_dir=cache_dir, busy_timeout_ms=busy_timeout_ms
        )
    except IndexUnavailable as exc:
        if _is_rebuildable_unavailable(exc):
            try:
                outcome = rebuild_source_index(
                    root_path, cache_dir=cache_dir, busy_timeout_ms=busy_timeout_ms
                )
            except IndexUnavailable as rebuild_exc:
                reason = rebuild_exc.reason
            else:
                return ShadowRun(
                    code_digest=outcome.code_digest,
                    file_count=outcome.file_count,
                    equal=outcome.equal,
                    outcome=outcome,
                    fallback_reason=None,
                )
        else:
            reason = exc.reason
        snapshot = collect_source(root_path)
        return ShadowRun(
            code_digest=snapshot.code_digest,
            file_count=snapshot.file_count,
            equal=None,
            outcome=None,
            fallback_reason=reason,
        )
    try:
        with index:
            outcome = index.shadow_sync(root_path)
    except IndexConflict:
        snapshot = collect_source(root_path)
        return ShadowRun(
            code_digest=snapshot.code_digest,
            file_count=snapshot.file_count,
            equal=None,
            outcome=None,
            fallback_reason="epoch-conflict",
        )
    except IndexUnavailable as exc:
        if _is_rebuildable_unavailable(exc):
            try:
                outcome = rebuild_source_index(
                    root_path, cache_dir=cache_dir, busy_timeout_ms=busy_timeout_ms
                )
            except IndexUnavailable as rebuild_exc:
                reason = rebuild_exc.reason
            else:
                return ShadowRun(
                    code_digest=outcome.code_digest,
                    file_count=outcome.file_count,
                    equal=outcome.equal,
                    outcome=outcome,
                    fallback_reason=None,
                )
        else:
            reason = exc.reason
        snapshot = collect_source(root_path)
        return ShadowRun(
            code_digest=snapshot.code_digest,
            file_count=snapshot.file_count,
            equal=None,
            outcome=None,
            fallback_reason=reason,
        )
    return ShadowRun(
        code_digest=outcome.code_digest,
        file_count=outcome.file_count,
        equal=outcome.equal,
        outcome=outcome,
        fallback_reason=None,
    )
