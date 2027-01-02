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
from contextlib import closing, contextmanager, nullcontext, suppress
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
from .index_publication import (
    IndexUnavailable,
    RebuildPlan,
    inspection_uri,
    publication_lock,
    selected_path,
)
from .index_publication import publish_rebuild_pointer as _publish_rebuild_pointer
from .workspace_identity import (
    INDEX_DATABASE_VERSION,
    INDEX_DIRNAME,
    WorkspaceIdentity,
    _has_absolute_roots,
    _is_junction,
    _is_windows_namespaced,
    _is_within,
    _read_pointer_state,
    _source_aliases_overlap_cache,
    compute_workspace_identity,
    safe_cache_dir,
)

_pointer_state = _read_pointer_state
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
        if connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise IndexUnavailable(
                "index-schema-version", "existing objects but pragma user_version is 0"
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


def _assert_index_belongs_to_workspace(
    connection: sqlite3.Connection, identity: WorkspaceIdentity
) -> None:
    for table in ("workspace_state", "source_entries"):
        if connection.execute(
            f"SELECT 1 FROM {table} WHERE workspace_id IS NOT ? LIMIT 1",
            (identity.workspace_id,),
        ).fetchone():
            raise IndexUnavailable("workspace-identity-mismatch", "index contains another workspace")


def _inspect_database(
    db: sqlite3.Connection, identity: WorkspaceIdentity, *, published: bool
) -> int:
    """Read version, contents and binding in a single snapshot before any mode change."""
    db.execute("BEGIN")
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if (
            version == 0 and not published
            and db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None
        ):
            return 0
        if version != INDEX_SCHEMA_VERSION:
            raise IndexUnavailable("index-schema-version", f"database user_version={version}")
        _validate_schema(db)
        _assert_index_belongs_to_workspace(db, identity)
        row = db.execute("SELECT * FROM workspace_state").fetchone()
        if row is None:
            if published or db.execute("SELECT 1 FROM source_entries LIMIT 1").fetchone():
                raise IndexUnavailable("index-target-invalid", "missing workspace state")
            return version
        state = _state_from_db(row)
        problem = _state_identity_problem(state, identity, identity.workspace_id)
        if problem:
            raise IndexUnavailable("workspace-identity-mismatch", problem)
        _validate_state_values(state)
        if published:
            required = {
                "index_schema_version": INDEX_SCHEMA_VERSION,
                "fingerprint_schema_version": FINGERPRINT_SCHEMA_VERSION,
                "fingerprint_policy_version": POLICY_VERSION,
                "hash_algorithm_version": HASH_ALGORITHM_VERSION,
                "generator_version": __version__,
                "rebuild_required": False,
            }
            if state["epoch"] < 1 or any(state[k] != v for k, v in required.items()):
                raise IndexUnavailable("index-target-invalid", "incompatible published state")
            for entry in db.execute("SELECT * FROM source_entries"):
                _row_from_db(entry)
        return version
    except (UnicodeError, ValueError, TypeError, OverflowError) as exc:
        raise IndexUnavailable("invalid-index-state", str(exc)) from exc
    finally:
        db.rollback()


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


def _git_path(context: Path, name: str) -> Path | None:
    result = _run_git(context, ["rev-parse", "--path-format=absolute", "--git-path", name])
    if result is not None and result.returncode == 0 and result.stdout:
        text = result.stdout.rstrip(b"\r\n").decode("utf-8", errors="surrogateescape")
        if text and Path(text).is_absolute():
            with suppress(OSError, ValueError, RuntimeError):
                return Path(text).resolve()
    return None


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


def _visible_children(context: Path, current: Path, *, strict: bool) -> Iterator[Path]:
    """Ask Git once per sibling group, including junctions but not symlinks."""
    children = {}
    try:
        with os.scandir(current) as entries:
            for entry in entries:
                if entry.name == ".git" or (current == context and entry.name == ".spechelix"):
                    continue
                if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                    continue
                child = Path(entry.path)
                key = os.fsencode(child.relative_to(context).as_posix())
                children[key] = child
    except (OSError, ValueError) as exc:
        raise IndexUnavailable("git-metadata-unavailable", str(exc)) from exc
    if not children:
        return
    result = _run_git(
        context, ["check-ignore", "--no-index", "-z", "--stdin"],
        stdin=b"\0".join(children) + b"\0",
    )
    if result is None or result.returncode not in (0, 1):
        if strict:
            raise IndexUnavailable("git-metadata-unavailable", "cannot confirm directory visibility")
        # Synthetic metadata fixtures may have no functioning Git repository.
        # Do not follow directory aliases when Git cannot confirm visibility.
        for child in children.values():
            if not _is_junction(child.lstat()):
                yield child
        return
    ignored = set(result.stdout.split(b"\0"))
    for key, path in children.items():
        if key not in ignored:
            yield path


def _git_ignore_token(
    git_root: str | None, snapshot: SourceSnapshot | None = None
) -> str | None:
    if git_root is None:
        return None
    root = Path(git_root)
    snapshot_root = snapshot.root if snapshot is not None else root
    digest = hashlib.sha256()
    seen = False
    strict = isinstance(snapshot, SourceSnapshot)
    exclude_file = _git_path(snapshot_root, "info/exclude")
    if exclude_file is None:
        if strict:
            raise IndexUnavailable("git-metadata-unavailable", "cannot locate Git info/exclude")
        common_dir = _git_common_dir(_git_metadata_dir(snapshot_root, git_root))
        if common_dir is not None:
            exclude_file = common_dir / "info" / "exclude"
    candidates: dict[str, tuple[Path, str]] = {}

    def add(candidate: Path) -> None:
        try:
            label = candidate.relative_to(root).as_posix()
        except ValueError:
            label = str(candidate)
        candidates.setdefault(str(candidate), (candidate, label))

    # Git can hide the rule file and every file it filters. Walk visible
    # directories even when none of their contents appear in the snapshot.
    directories: set[Path] = {root}
    directory = snapshot_root
    while directory != root and directory.parent != directory:
        try:
            directory.relative_to(root)
        except ValueError:
            break
        directories.add(directory)
        directory = directory.parent
    # Git evaluates exclusions by logical path. Two junctions to one target
    # can have different visible children. Only prune cycles on this branch.
    pending = [(snapshot_root, frozenset({snapshot_root.resolve()}))]
    while pending:
        current, ancestors = pending.pop()
        for child in _visible_children(snapshot_root, current, strict=strict):
            try:
                real_child = child.resolve(strict=True)
            except (OSError, ValueError, RuntimeError) as exc:
                raise IndexUnavailable("git-metadata-unavailable", str(exc)) from exc
            if real_child in ancestors:
                raise IndexUnavailable("git-metadata-unavailable", "directory alias cycle")
            directories.add(child)
            pending.append((child, ancestors | {real_child}))
    for item in sorted(directories, key=lambda path: (len(path.parts), str(path))):
        # Windows uses a case-insensitive lookup, including .GITIGNORE.
        add(item / ".gitignore")
    if exclude_file is not None:
        add(exclude_file)
    excludes = _run_git(
        snapshot_root, ["config", "-z", "--path", "--get", "core.excludesFile"]
    )
    if strict and (excludes is None or excludes.returncode not in (0, 1)):
        raise IndexUnavailable("git-metadata-unavailable", "cannot read core.excludesFile")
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
            if not candidate.is_file() or (candidate.name == ".gitignore" and candidate.is_symlink()):
                continue
            data = candidate.read_bytes()
        except (OSError, ValueError) as exc:
            if strict:
                raise IndexUnavailable("git-metadata-unavailable", str(exc)) from exc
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
    if not _has_absolute_roots(identity):
        raise IndexUnavailable("unsafe-index-path", "workspace identity roots must be absolute")
    if identity.git_probe_uncertain:
        raise IndexUnavailable("unsafe-index-path", "Git worktree boundary is uncertain")
    if _is_windows_namespaced(path):
        raise IndexUnavailable("unsafe-index-path", "Windows namespace path is not allowed")
    try:
        resolved = path.resolve()
        root = Path(identity.canonical_root).resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise IndexUnavailable("unsafe-index-path", str(exc)) from exc
    if _is_windows_namespaced(resolved):
        raise IndexUnavailable("unsafe-index-path", "resolved namespace path is not allowed")
    if _is_within(resolved, root):
        raise IndexUnavailable("unsafe-index-path", "database path is inside the source root")
    git_root = None
    if identity.git_root is not None:
        try:
            git_root = Path(identity.git_root).resolve()
        except (OSError, ValueError) as exc:
            raise IndexUnavailable("unsafe-index-path", str(exc)) from exc
        if _is_within(resolved, git_root):
            raise IndexUnavailable("unsafe-index-path", "database path is inside the Git root")
    if _source_aliases_overlap_cache(root, git_root, resolved.parent):
        raise IndexUnavailable("unsafe-index-path", "worktree alias reaches index storage")
    if path.is_symlink():
        raise IndexUnavailable("unsafe-index-path", "database path is redirected")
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
    git_index = _git_path(snapshot.root, "index") if identity.git_root else None
    if identity.git_root and git_index is None:
        raise IndexUnavailable("git-metadata-unavailable", "cannot locate Git index")
    return {
        "workspace_id": identity.workspace_id,
        "canonical_root": identity.canonical_root,
        "filesystem_identity": identity.filesystem_identity,
        "git_root": identity.git_root,
        "git_head": git_head,
        "git_index_identity": _stat_token(git_index) if git_index is not None else None,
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


def _file_identity(path: Path) -> tuple[int, int]:
    try:
        info = path.stat()
    except OSError as exc:
        raise IndexUnavailable("rebuild-conflict", str(exc)) from exc
    return info.st_dev, info.st_ino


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
        self._default: Path | None = path
        self._file_id = _file_identity(path)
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
        return cls._open(identity, path, busy_timeout_ms=busy_timeout_ms, building=False)

    @classmethod
    def _open(
        cls, identity: WorkspaceIdentity, path: Path, *, busy_timeout_ms: int, building: bool
    ) -> SourceIndex:
        path = _validated_database_path(identity, Path(path))
        default = path.with_name(f"{identity.workspace_id}.v{INDEX_SCHEMA_VERSION}.sqlite3")
        published = not building and path.name.startswith(default.stem + ".rebuild-")
        if not building and (published or path == default) and selected_path(default) != path:
            raise IndexUnavailable("rebuild-conflict", "index is no longer active")
        timeout = busy_timeout_ms / 1000
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not building and path.exists():
                with closing(sqlite3.connect(inspection_uri(path), uri=True, timeout=timeout)) as probe:
                    probe.row_factory = sqlite3.Row
                    _inspect_database(probe, identity, published=published)
            if published or building:
                # A pointer can never authorize creating an empty database.
                connection = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=timeout)
            else:
                connection = sqlite3.connect(str(path), timeout=timeout)
        except sqlite3.DatabaseError as exc:
            if getattr(exc, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise IndexUnavailable("database-busy", str(exc)) from exc
            raise IndexUnavailable("database-open-failed", str(exc)) from exc
        except OSError as exc:
            raise IndexUnavailable("database-open-failed", str(exc)) from exc
        connection.row_factory = sqlite3.Row
        try:
            connection.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
            connection.execute("PRAGMA synchronous = NORMAL")
            version = _inspect_database(connection, identity, published=published)
            if version == 0:
                _initialize_schema(connection)
                _validate_schema(connection)
            elif connection.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                connection.execute("PRAGMA journal_mode = WAL")
            handle = cls(path, identity, connection=connection, busy_timeout_ms=busy_timeout_ms)
            if building:
                handle._default = None
            elif published:
                handle._default = default
            return handle
        except BaseException as exc:
            connection.close()
            if isinstance(exc, sqlite3.Error):
                raise IndexUnavailable("database-error", str(exc)) from exc
            raise

    @contextmanager
    def _writer(self) -> Iterator[None]:
        # Private build files are unreachable until the verified pointer switch.
        default = self._default
        _validated_database_path(self.identity, self.path)
        lock = publication_lock(default, self.busy_timeout_ms) if default else nullcontext()
        with lock:
            if default and (selected_path(default) != self.path or _file_identity(self.path) != self._file_id):
                raise IndexUnavailable("rebuild-conflict", "stale index handle")
            with self._transaction("IMMEDIATE"):
                yield

    def close(self) -> None:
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
                self.connection.execute("COMMIT")
            except BaseException:
                with suppress(sqlite3.Error):
                    self.connection.execute("ROLLBACK")
                raise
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
        with self._writer():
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
        if current.workspace_id != self.identity.workspace_id or current.git_probe_uncertain:
            raise IndexUnavailable("workspace-identity-changed", "canonical identity changed or uncertain")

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
    if exc.reason in {
        "database-open-failed",
        "index-schema-version",
        "index-schema-mismatch",
        "index-target-invalid",
        "workspace-identity-mismatch",
    }:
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


def _workspace_database(
    root: Path, cache_dir: Path | str | None,
) -> tuple[WorkspaceIdentity, Path]:
    identity = compute_workspace_identity(root)
    cache = safe_cache_dir(root, cache_dir=cache_dir)
    if cache is None or identity.git_probe_uncertain:
        raise IndexUnavailable("cache-path-unavailable")
    directory = cache / INDEX_DIRNAME
    # A redirected subdirectory must not separate the lock and the pointer.
    try:
        if directory.resolve() != directory:
            raise IndexUnavailable("unsafe-index-path", "redirected index directory")
        if _is_within(directory, root.resolve()) or (
            identity.git_root and _is_within(directory, Path(identity.git_root))
        ):
            raise IndexUnavailable("cache-path-unavailable")
    except (OSError, ValueError, RuntimeError) as exc:
        raise IndexUnavailable("cache-path-unavailable", str(exc)) from exc
    default = directory / f"{identity.workspace_id}.v{INDEX_SCHEMA_VERSION}.sqlite3"
    return identity, default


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
    identity, default = _workspace_database(root_path, cache_dir)
    active = selected_path(default)
    _validated_database_path(identity, active)
    try:
        default.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise IndexUnavailable("database-open-failed", str(exc)) from exc
    plan = RebuildPlan.capture(default, busy_timeout_ms)
    candidate = default.with_name(f"{default.stem}.rebuild-{uuid.uuid4().hex}.sqlite3")
    try:
        candidate.touch(exist_ok=False)
    except OSError as exc:
        raise IndexUnavailable("database-open-failed", str(exc)) from exc
    try:
        with SourceIndex._open(
            identity, candidate, busy_timeout_ms=busy_timeout_ms, building=True
        ) as index:
            outcome = index.shadow_sync(root_path)
            batch = index.read_consistent_batch(identity.workspace_id)
            if (
                outcome.equal is not True
                or batch.epoch != outcome.epoch
                or len(batch.entries) != outcome.file_count
                or code_digest_from_entries(batch.entries) != outcome.code_digest
            ):
                raise IndexUnavailable("rebuild-verification-failed")
        _publish_rebuild_pointer(plan, candidate)
        return outcome
    finally:
        if not plan.may_be_published:
            _remove_rebuild_files(candidate)


def open_source_index(
    root: Path | str,
    *,
    cache_dir: Path | str | None = None,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> SourceIndex:
    """Open the per-workspace index or raise IndexUnavailable for strict fallback."""
    identity, default = _workspace_database(Path(root), cache_dir)
    database = selected_path(default)
    if database != default and not database.is_file():
        raise IndexUnavailable("index-target-invalid", "missing published database")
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
        with open_source_index(
            root_path, cache_dir=cache_dir, busy_timeout_ms=busy_timeout_ms
        ) as index:
            outcome = index.shadow_sync(root_path)
    except IndexConflict:
        return _strict_fallback(root_path, "epoch-conflict")
    except IndexUnavailable as exc:
        if not _is_rebuildable_unavailable(exc):
            return _strict_fallback(root_path, exc.reason)
        try:
            outcome = rebuild_source_index(
                root_path, cache_dir=cache_dir, busy_timeout_ms=busy_timeout_ms
            )
        except IndexUnavailable as rebuild_exc:
            return _strict_fallback(root_path, rebuild_exc.reason)
    return ShadowRun(
        code_digest=outcome.code_digest,
        file_count=outcome.file_count,
        equal=outcome.equal,
        outcome=outcome,
        fallback_reason=None,
    )


def _strict_fallback(root: Path, reason: str) -> ShadowRun:
    snapshot = collect_source(root)
    return ShadowRun(
        code_digest=snapshot.code_digest,
        file_count=snapshot.file_count,
        equal=None,
        outcome=None,
        fallback_reason=reason,
    )
