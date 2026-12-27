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
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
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
    collect_source,
)
from .workspace_identity import (
    WorkspaceIdentity,
    compute_workspace_identity,
    index_database_path,
    safe_cache_dir,
)

INDEX_SCHEMA_VERSION = 1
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
    workspace_id TEXT PRIMARY KEY,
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
    relative_path NOT NULL,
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


def _validate_schema(connection: sqlite3.Connection) -> None:
    expected = {
        "workspace_state": set(STATE_COLUMNS),
        "source_entries": {"workspace_id", *_ENTRY_COLUMNS},
    }
    for table, columns in expected.items():
        rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
        actual = {row[1] for row in rows}
        missing = columns - actual
        if missing:
            raise IndexUnavailable(
                "index-schema-mismatch", f"{table} missing columns: {', '.join(sorted(missing))}"
            )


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
    return SourceEntryRow(
        relative_path=_path_from_db(raw_path),
        kind=row["kind"],
        size=row["size"],
        mtime_ns=row["mtime_ns"],
        file_id=row["file_id"],
        mode=row["mode"],
        content_sha256=row["content_sha256"],
        hash_algorithm_version=row["hash_algorithm_version"],
        git_generation=row["git_generation"],
        last_verified_at=row["last_verified_at"],
    )


def _state_from_db(row: sqlite3.Row) -> dict[str, Any]:
    state = dict(row)
    for key in ("watcher_continuous", "watcher_overflowed"):
        if state.get(key) is not None:
            state[key] = bool(state[key])
    if state.get("rebuild_required") is not None:
        state["rebuild_required"] = bool(state["rebuild_required"])
    return state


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
        except (OSError, IndexError):
            return None
        if first.startswith("gitdir:"):
            return (Path(git_root) / first[len("gitdir:") :].strip()).resolve()
    return None


def _git_ignore_token(git_root: str | None) -> str | None:
    if git_root is None:
        return None
    root = Path(git_root)
    digest = hashlib.sha256()
    seen = False
    git_dir = _git_dir(git_root)
    candidates = [root / ".gitignore"]
    if git_dir is not None:
        candidates.append(git_dir / "info" / "exclude")
    for candidate in candidates:
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        seen = True
        digest.update(b"\0")
        digest.update(data)
    return digest.hexdigest() if seen else None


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
        file_id = (
            f"{getattr(st, 'st_dev', 0)}:{st.st_ino}"
            if getattr(st, "st_ino", 0) not in (0, None)
            else None
        )
        rows.append(
            SourceEntryRow(
                relative_path=relative_path,
                kind=kind,
                size=int(st.st_size),
                mtime_ns=int(st.st_mtime_ns),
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
    git_generation = int(previous.get("git_generation", 0))
    if previous.get("git_head") != git_head:
        git_generation += 1
    git_dir = _git_dir(identity.git_root)
    return {
        "workspace_id": identity.workspace_id,
        "canonical_root": identity.canonical_root,
        "filesystem_identity": identity.filesystem_identity,
        "git_root": identity.git_root,
        "git_head": git_head,
        "git_index_identity": _stat_token(git_dir / "index") if git_dir is not None else None,
        "git_ignore_identity": _git_ignore_token(identity.git_root),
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
                tables = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
                if tables:
                    raise IndexUnavailable(
                        "index-schema-version", "existing tables but pragma user_version is 0"
                    )
                connection.execute("PRAGMA journal_mode = WAL")
                connection.executescript(_SCHEMA_SQL)
                connection.execute(f"PRAGMA user_version = {INDEX_SCHEMA_VERSION}")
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
        except (UnicodeError, ValueError, TypeError) as exc:
            raise IndexUnavailable("invalid-index-state", str(exc)) from exc

    def read_consistent_batch(self, workspace_id: str) -> IndexBatch:
        """Read state + every row for a workspace in one read transaction."""

        if workspace_id != self.identity.workspace_id:
            raise ValueError("workspace_id does not match this index handle's identity")
        try:
            with self._transaction("DEFERRED"):
                state_row = self.connection.execute(
                    "SELECT * FROM workspace_state WHERE workspace_id = ?", (workspace_id,)
                ).fetchone()
                rows = self.connection.execute(
                    f"SELECT {', '.join(_ENTRY_COLUMNS)} FROM source_entries "
                    "WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchall()
            state = _state_from_db(state_row) if state_row is not None else None
            entries = tuple(_row_from_db(row) for row in rows)
            if len({entry.relative_path for entry in entries}) != len(entries):
                raise ValueError("duplicate logical path after decoding stored rows")
            epoch = 0
            if state is not None:
                raw_epoch = state.get("epoch")
                if (
                    isinstance(raw_epoch, bool)
                    or not isinstance(raw_epoch, int)
                    or raw_epoch < 0
                ):
                    raise ValueError("workspace_state.epoch must be a non-negative integer")
                epoch = raw_epoch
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
        if state.get("workspace_id") not in (None, workspace_id):
            raise ValueError("state workspace_id does not match the index handle")
        if state.get("canonical_root") not in (None, self.identity.canonical_root):
            raise ValueError("state canonical_root does not match the index handle")
        with self._transaction("IMMEDIATE"):
            row = self.connection.execute(
                "SELECT epoch FROM workspace_state WHERE workspace_id = ?", (workspace_id,)
            ).fetchone()
            raw_epoch = row[0] if row is not None else 0
            if isinstance(raw_epoch, bool) or not isinstance(raw_epoch, int) or raw_epoch < 0:
                raise IndexUnavailable("invalid-index-state", "workspace_state.epoch is invalid")
            actual_epoch = raw_epoch
            if actual_epoch != expected_epoch:
                raise IndexConflict(expected_epoch, actual_epoch)
            self._upsert_rows(workspace_id, upserts)
            self._delete_rows(workspace_id, deletes)
            new_state = dict(state)
            new_state["epoch"] = expected_epoch + 1
            self._publish_state(new_state)
            if expected_entries is not None:
                saved_rows = self.connection.execute(
                    f"SELECT {', '.join(_ENTRY_COLUMNS)} FROM source_entries "
                    "WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchall()
                persisted = tuple(_row_from_db(row) for row in saved_rows)
                expected_paths = [entry.relative_path for entry in expected_entries]
                if (
                    len(persisted) != len(expected_entries)
                    or [entry.relative_path for entry in persisted] != expected_paths
                    or code_digest_from_entries(persisted)
                    != code_digest_from_entries(expected_entries)
                    or {entry.relative_path: _entry_signature(entry) for entry in persisted}
                    != {entry.relative_path: _entry_signature(entry) for entry in expected_entries}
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
        previous = base.state or {}
        try:
            snapshot = collect_source(root)
            git_generation = int(previous.get("git_generation", 0))
            if previous.get("git_head") != snapshot.git_context.head:
                git_generation += 1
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
        candidate_state = _state_for_epoch(self.identity, snapshot, base.state, epoch=base.epoch)
        state_changed = base.state is not None and any(
            candidate_state.get(column) != base.state.get(column)
            for column in STATE_COLUMNS
            if column not in {"epoch", "collection_generation"}
        )
        state = _state_for_epoch(self.identity, snapshot, base.state, epoch=base.epoch + 1)
        collection_changed = base.state is None or bool(inserted or deletes)
        if collection_changed:
            state["collection_generation"] = int(previous.get("collection_generation", 0)) + 1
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
        with open_source_index(
            root_path, cache_dir=cache_dir, busy_timeout_ms=busy_timeout_ms
        ) as index:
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
        snapshot = collect_source(root_path)
        return ShadowRun(
            code_digest=snapshot.code_digest,
            file_count=snapshot.file_count,
            equal=None,
            outcome=None,
            fallback_reason=exc.reason,
        )
    return ShadowRun(
        code_digest=outcome.code_digest,
        file_count=outcome.file_count,
        equal=outcome.equal,
        outcome=outcome,
        fallback_reason=None,
    )
