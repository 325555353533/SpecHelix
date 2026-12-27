"""Coordinate all writers to one workspace, even across SQLite file switches."""

from __future__ import annotations

import errno
import os
import sqlite3
import stat
import time
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

from .workspace_identity import _pointer_target, _read_pointer_state, index_current_pointer_path


class IndexUnavailable(RuntimeError):
    """The persistent index cannot be used; callers must use strict recompute."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


def _lock_fd(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        # Lock byte zero even for a zero-length file. No PID or stale lock cleanup.
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def publication_lock(default: Path, timeout_ms: int) -> Iterator[None]:
    """Stable lock name across rebuilds. Closing the descriptor releases the lock.

    Never unlink the file: a waiter may already have opened that same inode.
    Readers do not acquire this lock. All source scanning happens outside it.
    """
    path = default.with_suffix(".publish.lock")
    deadline = time.monotonic() + timeout_ms / 1000
    try:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise IndexUnavailable("unsafe-index-path", "invalid lock file")
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError as exc:
        raise IndexUnavailable("publication-lock-unavailable", str(exc)) from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise IndexUnavailable("unsafe-index-path", "lock file must be a private regular file")
        while True:
            try:
                _lock_fd(fd)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise IndexUnavailable("publication-lock-unavailable", str(exc)) from exc
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise IndexUnavailable("database-busy", "index publication in progress") from exc
                time.sleep(min(0.01, remaining))
        yield
    finally:
        os.close(fd)


def selected_path(default: Path) -> Path:
    state = _read_pointer_state(index_current_pointer_path(default))
    selected = _pointer_target(default, state)
    if selected is None:
        raise IndexUnavailable("cache-path-unavailable", "invalid or unreadable index pointer")
    return selected


def inspection_uri(path: Path) -> str:
    """Avoid creating sidecars when inspecting a closed, possibly foreign DB.

    A live WAL must be read through SQLite's normal locking protocol. For a
    standalone file this first probe only rejects invalid inputs. The writable
    handle revalidates them in a real transaction. Generation checks run under
    the publication lock, which excludes all cooperating writers.
    """
    uri = path.as_uri() + "?mode=ro"
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise IndexUnavailable("cache-path-unavailable", str(exc)) from exc
        return uri
    return uri + "&immutable=1"


def _generation(path: Path, timeout_ms: int) -> tuple[object, ...]:
    """Observe in-WAL commits via epoch, never by the main file's mtime alone."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return ("missing",)
    except OSError as exc:
        raise IndexUnavailable("cache-path-unavailable", str(exc)) from exc
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise IndexUnavailable("unsafe-index-path", "invalid active database")
    token = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    try:
        with closing(sqlite3.connect(inspection_uri(path), uri=True, timeout=timeout_ms / 1000)) as db:
            row = db.execute("SELECT epoch FROM workspace_state LIMIT 1").fetchone()
            return (*token, row)
    except sqlite3.Error as exc:
        if getattr(exc, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise IndexUnavailable("database-busy", str(exc)) from exc
        # Corrupt DBs have no reliable epoch. Only a rebuild can replace them,
        # and every rebuild has a unique basename under the same writer lock.
        return (*token, "unreadable")


@dataclass(slots=True)
class RebuildPlan:
    default: Path
    timeout_ms: int
    active: Path
    generation: tuple[object, ...]
    may_be_published: bool = False

    @classmethod
    def capture(cls, default: Path, timeout_ms: int) -> RebuildPlan:
        with publication_lock(default, timeout_ms):
            active = selected_path(default)
            return cls(default, timeout_ms, active, _generation(active, timeout_ms))

    def require_unchanged(self) -> None:
        try:
            actual = selected_path(self.default)
        except IndexUnavailable as exc:
            raise IndexUnavailable("rebuild-conflict", "index pointer no longer readable") from exc
        if actual != self.active or _generation(actual, self.timeout_ms) != self.generation:
            raise IndexUnavailable("rebuild-conflict", "active index changed during rebuild")


def publish_rebuild_pointer(plan: RebuildPlan, candidate: Path) -> None:
    """Stage outside the lock. Serialize compare-and-switch with ordinary commits."""
    pointer = index_current_pointer_path(plan.default)
    temporary = pointer.with_name(f"{pointer.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(candidate.name.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        with publication_lock(plan.default, plan.timeout_ms):
            plan.require_unchanged()
            # Even an async exception immediately after the OS call must not
            # lead to deleting a file that a reader could already have opened.
            plan.may_be_published = True
            try:
                os.replace(temporary, pointer)
            except BaseException:
                # A still-existing unique temp name proves replace did not
                # consume it. On ambiguous failures retain the candidate.
                if temporary.exists() and _read_pointer_state(pointer)[0] in {"missing", "file"}:
                    plan.may_be_published = selected_path(plan.default) == candidate
                raise
    except OSError as exc:
        raise IndexUnavailable("rebuild-publish-failed", str(exc)) from exc
    finally:
        with suppress(OSError):
            temporary.unlink(missing_ok=True)
