"""Replaceable change sources for the PR-05 fingerprint service.

The Windows adapter uses the NTFS USN change journal, not a notification queue.
``NextUsn`` is the synchronization point: it is a kernel-ordered sequence that
does not advance until a change has been committed to the journal.  Unprivileged
reads omit file names, so known files are matched by their file reference id and
parent directory id recorded with the immutable in-process mirror.  Structural
changes (create, delete, rename, hard link, reparse point) invalidate the whole
collection; only plain content changes of known regular files are incremental.
"""

from __future__ import annotations

import os
import stat
import struct
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_FSCTL_QUERY_USN_JOURNAL = 0x000900F4
_FSCTL_READ_UNPRIVILEGED_USN_JOURNAL = 0x000903AB
_FILE_READ_ATTRIBUTES = 0x00000080
_FILE_SHARE_READ_WRITE_DELETE = 0x00000007
_OPEN_EXISTING = 3
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_DRIVE_FIXED = 3
_INVALID_HANDLE_VALUE = (1 << (8 * struct.calcsize("P"))) - 1
_USN_BUFFER_BYTES = 64 * 1024

_USN_REASON_DATA_OVERWRITE = 0x00000001
_USN_REASON_DATA_EXTEND = 0x00000002
_USN_REASON_DATA_TRUNCATION = 0x00000004
_USN_REASON_NAMED_DATA_OVERWRITE = 0x00000010
_USN_REASON_NAMED_DATA_EXTEND = 0x00000020
_USN_REASON_NAMED_DATA_TRUNCATION = 0x00000040
_USN_REASON_FILE_CREATE = 0x00000100
_USN_REASON_FILE_DELETE = 0x00000200
_USN_REASON_EA_CHANGE = 0x00000400
_USN_REASON_SECURITY_CHANGE = 0x00000800
_USN_REASON_RENAME_OLD_NAME = 0x00001000
_USN_REASON_RENAME_NEW_NAME = 0x00002000
_USN_REASON_INDEXABLE_CHANGE = 0x00004000
_USN_REASON_BASIC_INFO_CHANGE = 0x00008000
_USN_REASON_HARD_LINK_CHANGE = 0x00010000
_USN_REASON_COMPRESSION_CHANGE = 0x00020000
_USN_REASON_ENCRYPTION_CHANGE = 0x00040000
_USN_REASON_OBJECT_ID_CHANGE = 0x00080000
_USN_REASON_REPARSE_POINT_CHANGE = 0x00100000
_USN_REASON_STREAM_CHANGE = 0x00200000
_USN_REASON_TRANSACTED_CHANGE = 0x00400000
_USN_REASON_INTEGRITY_CHANGE = 0x00800000
_USN_REASON_CLOSE = 0x80000000

_STRUCTURAL_REASONS = (
    _USN_REASON_FILE_CREATE
    | _USN_REASON_FILE_DELETE
    | _USN_REASON_RENAME_OLD_NAME
    | _USN_REASON_RENAME_NEW_NAME
    | _USN_REASON_HARD_LINK_CHANGE
    | _USN_REASON_REPARSE_POINT_CHANGE
)
_CONTENT_REASONS = (
    _USN_REASON_DATA_OVERWRITE
    | _USN_REASON_DATA_EXTEND
    | _USN_REASON_DATA_TRUNCATION
    | _USN_REASON_NAMED_DATA_OVERWRITE
    | _USN_REASON_NAMED_DATA_EXTEND
    | _USN_REASON_NAMED_DATA_TRUNCATION
    | _USN_REASON_EA_CHANGE
    | _USN_REASON_SECURITY_CHANGE
    | _USN_REASON_INDEXABLE_CHANGE
    | _USN_REASON_BASIC_INFO_CHANGE
    | _USN_REASON_COMPRESSION_CHANGE
    | _USN_REASON_ENCRYPTION_CHANGE
    | _USN_REASON_OBJECT_ID_CHANGE
    | _USN_REASON_STREAM_CHANGE
    | _USN_REASON_TRANSACTED_CHANGE
    | _USN_REASON_INTEGRITY_CHANGE
)
_WRITE_REASONS = (
    _USN_REASON_DATA_OVERWRITE
    | _USN_REASON_DATA_EXTEND
    | _USN_REASON_DATA_TRUNCATION
    | _USN_REASON_NAMED_DATA_OVERWRITE
    | _USN_REASON_NAMED_DATA_EXTEND
    | _USN_REASON_NAMED_DATA_TRUNCATION
    | _USN_REASON_STREAM_CHANGE
    | _USN_REASON_TRANSACTED_CHANGE
)


@dataclass(frozen=True, slots=True)
class WatchPoint:
    trusted: bool
    generation: int | None
    reason: str = ""
    instance: str | None = None


@dataclass(frozen=True, slots=True)
class EventChanges:
    paths: tuple[str, ...] = ()
    gap: bool = False
    collection_uncertain: bool = False
    reason: str = ""
    through_generation: int | None = None
    open_paths: tuple[str, ...] = ()
    closed_paths: tuple[str, ...] = ()


class EventSource(Protocol):
    """Replaceable source of generation-tagged filesystem events."""

    def synchronize(self) -> WatchPoint: ...

    def changes_since(self, generation: int) -> EventChanges: ...


class UnavailableEventSource:
    """Conservative default: no platform event backend is trusted yet."""

    def synchronize(self) -> WatchPoint:
        return WatchPoint(False, None, "watcher-unavailable")

    def changes_since(self, generation: int) -> EventChanges:
        return EventChanges(gap=True, reason="watcher-unavailable")


@dataclass(frozen=True, slots=True)
class EventIdentityMap:
    """How unprivileged USN records map back to one collected source tree."""

    files: Mapping[int, tuple[str, ...]]
    parents: Mapping[int, frozenset[int]]
    directory_ids: frozenset[int]
    ignored_directory_ids: frozenset[int]
    git_directory_ids: frozenset[int]
    invalidate_file_ids: frozenset[int]
    root_id: int


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        return bool(isjunction(path)) if isjunction is not None else False
    except OSError:
        return True


def build_identity_map(
    root: Path,
    relative_files: tuple[str, ...],
    *,
    git_directories: tuple[Path, ...] = (),
    invalidate_paths: tuple[Path, ...] = (),
    file_ids: Sequence[int] | None = None,
) -> tuple[EventIdentityMap | None, str | None]:
    """Map file ids to paths; None disables fast when the tree is not coverable."""

    try:
        root = root.resolve()
        root_stat = root.stat()
        root_rel = Path(".")
    except OSError:
        return None, "identity-map-unavailable"

    directories: set[Path] = {Path(".")}
    ignored_ids: set[int] = set()
    failed = False

    def on_walk_error(_exc: OSError) -> None:
        nonlocal failed
        failed = True

    try:
        for dirpath, dirnames, _filenames in os.walk(
            root, topdown=True, followlinks=False, onerror=on_walk_error
        ):
            current = Path(dirpath)
            kept: list[str] = []
            for name in dirnames:
                child = current / name
                if child == root / ".spechelix":
                    try:
                        ignored_ids.add(child.stat().st_ino)
                    except OSError:
                        failed = True
                    continue
                if _is_link(child):
                    continue
                try:
                    child.stat()
                except OSError:
                    failed = True
                    continue
                directories.add(child.relative_to(root))
                kept.append(name)
            dirnames[:] = kept
    except OSError:
        failed = True
    if failed:
        return None, "identity-map-unavailable"

    dir_ids: dict[int, Path] = {}
    dir_id_by_rel: dict[Path, int] = {}
    for rel in directories:
        try:
            st = (root / rel).stat()
        except OSError:
            return None, "identity-map-unavailable"
        if st.st_dev != root_stat.st_dev:
            return None, "cross-volume-source"
        dir_ids[st.st_ino] = rel
        dir_id_by_rel[rel] = st.st_ino
    dir_id_by_rel_str = {
        ("." if rel == Path(".") else rel.as_posix()): file_id
        for rel, file_id in dir_id_by_rel.items()
    }

    invalidate_ids: set[int] = set()
    for rel in directories:
        ignore_file = root / rel / ".gitignore"
        try:
            if ignore_file.is_file() and not _is_link(ignore_file):
                invalidate_ids.add(os.stat(ignore_file).st_ino)
        except OSError:
            return None, "identity-map-unavailable"

    files: dict[int, list[str]] = {}
    parents: dict[int, set[int]] = {}
    if file_ids is not None and len(file_ids) != len(relative_files):
        return None, "identity-map-unavailable"
    if file_ids is not None:
        for rel_text, known_id in zip(relative_files, file_ids, strict=True):
            if known_id < 0:
                invalidate_ids.add(-known_id)
                continue
            if known_id == 0:
                return None, "identity-map-unavailable"
            parent_text = rel_text.rpartition("/")[0] or "."
            parent_id = dir_id_by_rel_str.get(parent_text)
            if parent_id is None:
                return None, "identity-map-unavailable"
            files.setdefault(known_id, []).append(rel_text)
            parents.setdefault(known_id, set()).add(parent_id)
    else:
        for rel_text in relative_files:
            rel = Path(rel_text)
            parent_rel = rel.parent if rel.parent != Path("") else root_rel
            absolute = root / rel
            try:
                st = os.lstat(absolute)
                if stat.S_ISLNK(st.st_mode):
                    invalidate_ids.add(st.st_ino)
                    continue
            except OSError:
                return None, "identity-map-unavailable"
            if not stat.S_ISREG(st.st_mode):
                return None, "identity-map-unavailable"
            if st.st_dev != root_stat.st_dev:
                return None, "cross-volume-source"
            parent_id = dir_id_by_rel.get(parent_rel)
            if parent_id is None:
                return None, "identity-map-unavailable"
            files.setdefault(st.st_ino, []).append(rel.as_posix())
            parents.setdefault(st.st_ino, set()).add(parent_id)

    for absolute in invalidate_paths:
        try:
            resolved = absolute if absolute.is_absolute() else root / absolute
            if _is_link(resolved):
                invalidate_ids.add(os.lstat(resolved).st_ino)
            elif resolved.exists():
                invalidate_ids.add(os.stat(resolved).st_ino)
        except OSError:
            return None, "identity-map-unavailable"

    git_ids: set[int] = set()
    for directory_id, rel in dir_ids.items():
        if rel == Path(".git") or rel.is_relative_to(Path(".git")):
            git_ids.add(directory_id)
    for directory in git_directories:
        try:
            rel = directory.resolve().relative_to(root)
        except (OSError, ValueError):
            return None, "external-git-metadata"
        if rel not in directories:
            return None, "git-metadata-unavailable"
        for candidate, candidate_rel in dir_ids.items():
            if candidate_rel == rel or candidate_rel.is_relative_to(rel):
                git_ids.add(candidate)

    return (
        EventIdentityMap(
            files={key: tuple(sorted(value)) for key, value in files.items()},
            parents={key: frozenset(value) for key, value in parents.items()},
            directory_ids=frozenset(dir_ids),
            ignored_directory_ids=frozenset(ignored_ids),
            git_directory_ids=frozenset(git_ids),
            invalidate_file_ids=frozenset(invalidate_ids),
            root_id=root_stat.st_ino,
        ),
        None,
    )


class _Kernel32:
    """Small lazy owner of the Win32 signatures used by this module."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        self.kernel32.CreateFileW.restype = wintypes.HANDLE
        self.kernel32.DeviceIoControl.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPVOID,
        ]
        self.kernel32.DeviceIoControl.restype = wintypes.BOOL
        self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel32.CloseHandle.restype = wintypes.BOOL
        self.kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        self.kernel32.GetDriveTypeW.restype = wintypes.UINT

        class ReadJournalData(ctypes.Structure):
            _fields_ = [
                ("StartUsn", ctypes.c_int64),
                ("ReasonMask", wintypes.DWORD),
                ("ReturnOnlyOnClose", wintypes.DWORD),
                ("Timeout", ctypes.c_uint64),
                ("BytesToWaitFor", ctypes.c_uint64),
                ("UsnJournalID", ctypes.c_uint64),
                ("MinMajorVersion", wintypes.WORD),
                ("MaxMajorVersion", wintypes.WORD),
            ]

        self.ReadJournalData = ReadJournalData


def _has_local_volume(root: Path, kernel: _Kernel32 | None) -> bool:
    if os.name != "nt" or kernel is None:
        return False
    text = os.fspath(root)
    if text.startswith("\\\\"):
        return False
    drive = os.path.splitdrive(text)[0]
    if not drive:
        return False
    return int(kernel.kernel32.GetDriveTypeW(drive + "\\")) == _DRIVE_FIXED


def find_active_writer(root: Path, relative_files: tuple[str, ...]) -> str | None:
    """Return a fallback reason if any regular source file has a write handle.

    Opening read-only with ``FILE_SHARE_READ`` (no write/delete share) fails
    with a sharing violation while another handle has write or delete access.
    This is used once to establish trust in a fresh mirror; subsequent writes
    are tracked by USN close reasons.
    """

    if os.name != "nt":
        return "watcher-unavailable"
    import _winapi

    for relative in relative_files:
        try:
            handle = _winapi.CreateFile(
                os.fspath(root / relative),
                0x00000001,  # FILE_READ_DATA
                0x00000001,  # FILE_SHARE_READ only: deny writers/deleters
                0,
                _OPEN_EXISTING,
                _FILE_FLAG_BACKUP_SEMANTICS,
                0,
            )
        except OSError as exc:
            if exc.winerror in {32, 33}:
                return "active-writer"
            return "source-open-failed"
        _winapi.CloseHandle(handle)
    return None


class UsnJournalEventSource:
    """NTFS USN journal adapter with kernel-ordered generations.

    The journal covers an entire local volume.  Records outside the collected
    root are ignored by parent directory id, and records in the index/cache
    directory are not part of the source mirror.  A missing journal, a remote
    volume, an inaccessible handle, journal wrap, or an unsupported record
    version always degrades to strict recomputation.
    """

    requires_git_guard = True
    requires_writer_guard = True
    supports_generation_replay = True

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self._kernel = _Kernel32() if os.name == "nt" else None
        self._handle: int | None = None
        self._closed = False
        self._instance: str | None = None
        self._identities: EventIdentityMap | None = None
        self._reason = "watcher-unavailable"

    @property
    def available(self) -> bool:
        return self._kernel is not None and _has_local_volume(self.root, self._kernel)

    def bind_identities(self, identities: EventIdentityMap) -> None:
        self._identities = identities

    def close(self) -> None:
        if self._handle is not None and self._kernel is not None:
            self._kernel.kernel32.CloseHandle(self._handle)
        self._handle = None
        self._closed = True

    def unclosed_source_paths(
        self, identities: EventIdentityMap
    ) -> tuple[tuple[str, ...] | None, str | None]:
        """Return source paths whose last retained USN write lacks CLOSE.

        Only the retained journal window is audited.  Files with no record in
        that window are left to the regular first-write/close event handling;
        the caller records this retention boundary explicitly.
        """

        query = self._query()
        if query is None:
            return None, self._reason
        journal_id, first_usn, next_usn, _lowest = query
        if next_usn <= first_usn:
            return (), None
        kernel = self._kernel
        if kernel is None or self._handle is None:
            return None, "watcher-unavailable"
        buffer = kernel.ctypes.create_string_buffer(262144)
        cursor = first_usn
        last_reason: dict[int, int] = {}
        target_ids = set(identities.files)
        while cursor < next_usn:
            data_in = kernel.ReadJournalData(
                cursor,
                0xFFFFFFFF,
                0,
                0,
                0,
                journal_id,
                2,
                2,
            )
            returned = kernel.wintypes.DWORD()
            ok = kernel.kernel32.DeviceIoControl(
                self._handle,
                _FSCTL_READ_UNPRIVILEGED_USN_JOURNAL,
                kernel.ctypes.byref(data_in),
                kernel.ctypes.sizeof(data_in),
                buffer,
                len(buffer),
                kernel.ctypes.byref(returned),
                None,
            )
            if not ok or returned.value < 8:
                return None, "usn-read-failed"
            data = buffer.raw[: returned.value]
            next_cursor = struct.unpack_from("<Q", data, 0)[0]
            offset = 8
            while offset + 60 <= len(data):
                length, major, _minor = struct.unpack_from("<IHH", data, offset)
                if length < 60 or offset + length > len(data):
                    return None, "usn-record-malformed"
                if major == 2:
                    file_id = struct.unpack_from("<Q", data, offset + 8)[0]
                    reason_offset = offset + 40
                elif major == 3:
                    file_id = struct.unpack_from("<Q", data, offset + 8)[0]
                    reason_offset = offset + 56
                else:
                    return None, "usn-record-unsupported"
                if file_id in target_ids:
                    last_reason[file_id] = struct.unpack_from(
                        "<I", data, reason_offset
                    )[0]
                offset += length
            if next_cursor <= cursor:
                return None, "usn-no-progress"
            cursor = next_cursor
        paths: set[str] = set()
        for file_id, reason in last_reason.items():
            if (reason & _WRITE_REASONS) and not (reason & _USN_REASON_CLOSE):
                paths.update(identities.files[file_id])
        return tuple(sorted(paths)), None

    def __del__(self) -> None:
        with suppress(Exception):
            self.close()

    def _open(self) -> bool:
        if self._closed:
            self._reason = "watcher-unavailable"
            return False
        if self._handle is not None:
            return True
        kernel = self._kernel
        if kernel is None or not _has_local_volume(self.root, kernel):
            self._reason = "watcher-unavailable"
            return False
        handle = kernel.kernel32.CreateFileW(
            os.fspath(self.root),
            _FILE_READ_ATTRIBUTES,
            _FILE_SHARE_READ_WRITE_DELETE,
            None,
            _OPEN_EXISTING,
            _FILE_FLAG_BACKUP_SEMANTICS,
            None,
        )
        if handle == _INVALID_HANDLE_VALUE:
            self._reason = "watcher-unavailable"
            return False
        self._handle = handle
        return True

    def _query(self) -> tuple[int, int, int, int] | None:
        kernel = self._kernel
        if not self._open() or kernel is None or self._handle is None:
            return None
        buffer = kernel.ctypes.create_string_buffer(80)
        returned = kernel.wintypes.DWORD()
        ok = kernel.kernel32.DeviceIoControl(
            self._handle,
            _FSCTL_QUERY_USN_JOURNAL,
            None,
            0,
            buffer,
            len(buffer),
            kernel.ctypes.byref(returned),
            None,
        )
        if not ok or returned.value < 40:
            self._reason = "watcher-unavailable"
            return None
        journal_id, first_usn, next_usn, lowest_valid = struct.unpack_from(
            "<4Q", buffer.raw, 0
        )
        return journal_id, first_usn, next_usn, lowest_valid

    def synchronize(self) -> WatchPoint:
        data = self._query()
        if data is None:
            return WatchPoint(False, None, self._reason)
        journal_id, _first, next_usn, _lowest = data
        self._instance = f"usn:{journal_id:x}"
        return WatchPoint(True, next_usn, "", self._instance)

    def _read(
        self, start: int, target: int
    ) -> tuple[list[tuple[int, int, int, int]], str | None]:
        """Return records with start <= USN < target, plus an error reason."""

        kernel = self._kernel
        if self._handle is None or kernel is None:
            return [], "watcher-unavailable"
        query = self._query()
        if query is None:
            return [], self._reason
        journal_id, _first, _next, _lowest = query
        buffer = kernel.ctypes.create_string_buffer(_USN_BUFFER_BYTES)
        cursor = start
        records: list[tuple[int, int, int, int]] = []
        while cursor < target:
            data_in = kernel.ReadJournalData(
                cursor,
                0xFFFFFFFF,
                0,
                0,
                0,
                journal_id,
                2,
                3,
            )
            returned = kernel.wintypes.DWORD()
            ok = kernel.kernel32.DeviceIoControl(
                self._handle,
                _FSCTL_READ_UNPRIVILEGED_USN_JOURNAL,
                kernel.ctypes.byref(data_in),
                kernel.ctypes.sizeof(data_in),
                buffer,
                len(buffer),
                kernel.ctypes.byref(returned),
                None,
            )
            if not ok or returned.value < 8:
                return [], "usn-read-failed"
            data = buffer.raw[: returned.value]
            next_cursor = struct.unpack_from("<Q", data, 0)[0]
            offset = 8
            done = False
            while offset + 60 <= len(data):
                length, major, _minor = struct.unpack_from("<IHH", data, offset)
                if length < 60 or offset + length > len(data):
                    return [], "usn-record-malformed"
                if major == 2:
                    (
                        file_id,
                        parent_id,
                        usn,
                        _timestamp,
                        reason,
                        _source_info,
                        _security_id,
                        _attributes,
                        name_length,
                        name_offset,
                    ) = struct.unpack_from("<QQqqIIIIHH", data, offset + 8)
                elif major == 3:
                    (
                        file_lo,
                        file_hi,
                        parent_lo,
                        parent_hi,
                        usn,
                        _timestamp,
                        reason,
                        _source_info,
                        _security_id,
                        _attributes,
                        name_length,
                        name_offset,
                    ) = struct.unpack_from("<QQQQqqIIIIHH", data, offset + 8)
                    if file_hi or parent_hi:
                        return [], "usn-record-unsupported"
                    file_id, parent_id = file_lo, parent_lo
                else:
                    return [], "usn-record-unsupported"
                if name_offset < 60 or name_offset + name_length > length:
                    return [], "usn-record-malformed"
                if usn >= target:
                    done = True
                    break
                if usn >= cursor:
                    records.append((file_id, parent_id, usn, reason))
                offset += length
            if done:
                break
            if next_cursor <= cursor:
                return [], "usn-no-progress"
            cursor = next_cursor
            if cursor >= target:
                break
        return records, None

    def _classify(
        self,
        records: list[tuple[int, int, int, int]],
        identities: EventIdentityMap | None = None,
    ) -> EventChanges:
        identities = identities if identities is not None else self._identities
        if identities is None:
            return EventChanges(
                gap=True,
                reason="identity-map-unavailable",
            )
        changed: set[str] = set()
        opened: set[str] = set()
        closed: set[str] = set()
        structural_reason: str | None = None

        def structural(reason: str) -> None:
            nonlocal structural_reason
            if structural_reason is None:
                structural_reason = reason

        for file_id, parent_id, _usn, reason in records:
            meaningful = reason & ~_USN_REASON_CLOSE
            if file_id in identities.invalidate_file_ids:
                if meaningful:
                    structural("git-ignore-changed")
                continue
            if file_id in identities.files:
                paths = identities.files[file_id]
                if parent_id not in identities.parents.get(file_id, frozenset()):
                    structural("path-set-changed")
                    continue
                known = _CONTENT_REASONS | _USN_REASON_CLOSE
                if reason & _STRUCTURAL_REASONS or reason & ~known:
                    structural("path-set-changed")
                    continue
                if reason & _CONTENT_REASONS:
                    changed.update(paths)
                    if reason & _WRITE_REASONS:
                        if reason & _USN_REASON_CLOSE:
                            closed.update(paths)
                        else:
                            opened.update(paths)
                elif reason & _USN_REASON_CLOSE:
                    closed.update(paths)
                continue
            if (
                file_id in identities.ignored_directory_ids
                or parent_id in identities.ignored_directory_ids
            ):
                continue
            if parent_id in identities.directory_ids or file_id in identities.directory_ids:
                is_git = (
                    file_id in identities.git_directory_ids
                    or parent_id in identities.git_directory_ids
                )
            else:
                is_git = False
            if is_git:
                if meaningful:
                    structural("git-metadata-changed")
                continue
            if (
                parent_id in identities.directory_ids
                or file_id in identities.directory_ids
            ):
                # An existing non-source file (ignored, cache-adjacent, ...) is
                # allowed to change.  A new path is always structural so it
                # cannot silently enter the source set.
                if reason & _STRUCTURAL_REASONS:
                    structural("path-set-changed")
                elif reason & ~(_CONTENT_REASONS | _USN_REASON_CLOSE):
                    structural("unknown-change-reason")
                continue
            # Outside the collected root, in an ignored subtree, or in a
            # directory this mirror does not cover.
            if reason & _STRUCTURAL_REASONS and meaningful:
                # A known source file moved into an uncovered directory is a
                # path-set change; it was checked above by file id.
                continue

        if structural_reason is not None:
            return EventChanges(
                paths=tuple(sorted(changed)),
                collection_uncertain=True,
                reason=structural_reason,
                open_paths=tuple(sorted(opened)),
                closed_paths=tuple(sorted(closed)),
            )
        return EventChanges(
            paths=tuple(sorted(changed)),
            open_paths=tuple(sorted(opened)),
            closed_paths=tuple(sorted(closed)),
        )

    def changes_since_with_identities(
        self, generation: int, identities: EventIdentityMap | None
    ) -> EventChanges:
        return self._changes_since(generation, identities)

    def changes_since(self, generation: int) -> EventChanges:
        return self._changes_since(generation, self._identities)

    def _changes_since(
        self, generation: int, identities: EventIdentityMap | None
    ) -> EventChanges:
        query = self._query()
        if query is None:
            return EventChanges(
                gap=True,
                reason=self._reason,
                through_generation=None,
            )
        journal_id, first_usn, next_usn, lowest_valid = query
        if journal_id != int((self._instance or "usn:0").split(":")[-1], 16):
            return EventChanges(
                gap=True,
                reason="usn-journal-reset",
                through_generation=next_usn,
            )
        if generation < first_usn or generation < lowest_valid:
            return EventChanges(
                gap=True,
                reason="usn-journal-wrapped",
                through_generation=next_usn,
            )
        if generation > next_usn:
            return EventChanges(
                gap=True,
                reason="usn-journal-rewound",
                through_generation=next_usn,
            )
        records, error = self._read(generation, next_usn)
        if error is not None:
            return EventChanges(
                gap=True,
                reason=error,
                through_generation=next_usn,
            )
        events = self._classify(records, identities)
        return EventChanges(
            paths=events.paths,
            gap=events.gap,
            collection_uncertain=events.collection_uncertain,
            reason=events.reason,
            through_generation=next_usn,
            open_paths=events.open_paths,
            closed_paths=events.closed_paths,
        )


__all__ = [
    "EventChanges",
    "EventIdentityMap",
    "EventSource",
    "UnavailableEventSource",
    "UsnJournalEventSource",
    "WatchPoint",
    "build_identity_map",
    "find_active_writer",
]
