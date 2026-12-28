"""Read-only fingerprints. The fast request remains a labelled strict fallback."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import HelixError
from .event_source import (
    EventChanges,
    EventSource,
    UnavailableEventSource,
    UsnJournalEventSource,
    WatchPoint,
)
from .fingerprint import (
    Fingerprint,
    SourceSnapshot,
    SourceUnstableError,
    _file_sha,
    _hash_file_for_snapshot,
    _read_source_digests,
    bind_change,
    collect_source,
    list_source_files,
)
from .models import ChangeManifest
from .snapshot import ReadScope
from .workspace import Workspace

__all__ = [
    "EventChanges",
    "EventSource",
    "FingerprintResult",
    "FingerprintService",
    "UnavailableEventSource",
    "UsnJournalEventSource",
    "WatchPoint",
    "compute_fingerprint_service",
]


@dataclass(frozen=True, slots=True)
class FingerprintResult:
    fingerprint: Fingerprint
    requested_mode: str
    effective_mode: str
    hit_source: str | None
    fallback_reason: str | None
    watcher_instance: str | None = None
    watcher_generation: int | None = None
    watcher_continuous: bool = False
    rehashed_files: tuple[str, ...] = ()
    git_audit_stale: bool = False
    git_audit_collected_at: str = ""
    source_collected_at: str = ""
    manifest_changed: bool = False
    binding_changed: bool = False

    @property
    def digest(self) -> str:
        return self.fingerprint.digest

    @property
    def code_digest(self) -> str:
        return self.fingerprint.code_digest

    @property
    def file_count(self) -> int:
        return self.fingerprint.file_count

    @property
    def track(self) -> str:
        return self.fingerprint.track

    @property
    def git(self) -> dict[str, Any]:
        return self.fingerprint.git

    def to_dict(self) -> dict[str, Any]:
        payload = self.fingerprint.to_dict()
        payload.update(
            {
                "requested_mode": self.requested_mode,
                "effective_mode": self.effective_mode,
                "hit_source": self.hit_source,
                "fallback_reason": self.fallback_reason,
                "watcher_instance": self.watcher_instance,
                "watcher_generation": self.watcher_generation,
                "watcher_continuous": self.watcher_continuous,
                "rehashed_files": list(self.rehashed_files),
                "full_read_files": self.file_count if self.effective_mode == "strict" else 0,
                "git_audit_stale": self.git_audit_stale,
                "git_audit_collected_at": self.git_audit_collected_at,
                "source_collected_at": self.source_collected_at,
                "manifest_changed": self.manifest_changed,
                "binding_changed": self.binding_changed,
            }
        )
        return payload


def _binding_input_token(
    root: Path, change_dir: Path, manifest: ChangeManifest
) -> str:
    """Small before/after token for every input read by ``bind_change``."""

    digest = hashlib.sha256()

    def add(label: str, value: str | None) -> None:
        digest.update(label.encode("utf-8", errors="surrogateescape"))
        digest.update(b"\0")
        digest.update(("missing" if value is None else value).encode("ascii"))
        digest.update(b"\0")

    def add_file(label: str, path: Path) -> None:
        try:
            add(label, _file_sha(path))
        except OSError as exc:
            raise SourceUnstableError(f"cannot read binding input: {label}") from exc

    add_file("constitution", root / ".spechelix" / "constitution.md")
    for name in ("proposal.md", "design.md", "gates.json"):
        add_file(name, change_dir / name)
    for directory_name in ("specs", "baseline"):
        directory = change_dir / directory_name
        if not directory.is_dir():
            digest.update(f"{directory_name}:no-dir\0".encode("ascii"))
            continue
        files = sorted(path for path in directory.rglob("*") if path.is_file())
        for file in files:
            add_file(file.relative_to(change_dir).as_posix(), file)
    manifest_payload = manifest.to_dict()
    digest.update(
        json.dumps(
            manifest_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("ascii")
    )
    return digest.hexdigest()


class _BindingChanged(SourceUnstableError):
    """A change input changed after parsing and invalidates this evaluation."""


class FingerprintService:
    """Return only fresh strict results, even when callers supply a watcher.

    USN orders logged changes. An unflushed mapped edit can be visible to
    Python or Git without any record, even after the writer exits. Never use
    a watcher's self-reported trust as authority to return old bytes.
    """

    def __init__(self, root: Path | str, *, events: EventSource | None = None) -> None:
        self.root = Path(root).resolve()
        self.events = events if events is not None else UnavailableEventSource()
        self._scope: ReadScope | None = None
        self._workspace: Workspace | None = None
        self._bindings: list[tuple[Path, ChangeManifest, str]] = []

    def close(self) -> None:
        close = getattr(self.events, "close", None)
        if callable(close):
            close()

    def __enter__(self) -> FingerprintService:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def clear_mirror(self) -> None:
        """Compatibility hook. The public service never retains a mirror."""

    @classmethod
    @contextmanager
    def _for_check(cls, workspace: Workspace) -> Iterator[FingerprintService]:
        """A private single-call scope. A retry discards the entire report set."""
        service = cls(workspace.root)
        scope = ReadScope(workspace, retry_collection=False)
        scope.claim(workspace)
        service._scope = scope
        service._workspace = workspace
        try:
            yield service
            if scope.source_requests:
                _verify_content(scope.source_once())
                for directory, manifest, token in service._bindings:
                    service._verify_binding(directory, manifest, token)
        except OSError as exc:
            raise SourceUnstableError(f"unstable fingerprint inputs: {exc}") from exc
        finally:
            scope.close()
            service._workspace = None
            service._scope = None
            service._bindings.clear()
            service.close()

    def _manifest(self, directory: Path) -> ChangeManifest:
        expected = self.root / ".spechelix" / "changes" / directory.name
        if directory.resolve() != expected:
            raise HelixError("Expected an active change in this workspace.")
        try:
            workspace = self._workspace or Workspace.load(self.root)
            return workspace.read_manifest(directory)
        except (HelixError, OSError, ValueError) as exc:
            raise SourceUnstableError("active manifest unreadable; retry the command") from exc

    def _verify_binding(self, directory: Path, manifest: ChangeManifest, token: str) -> None:
        if self._manifest(directory) != manifest:
            raise _BindingChanged("active manifest changed during verification")
        if _binding_input_token(self.root, directory, manifest) != token:
            raise _BindingChanged("binding changed during verification")

    def _reason(self) -> str:
        if isinstance(self.events, UsnJournalEventSource) or (self._scope and os.name == "nt"):
            return "usn-mmap-unobservable"
        if isinstance(self.events, UnavailableEventSource):
            return "watcher-unavailable"
        return "watcher-content-unverified"

    def compute(
        self,
        change_dir: Path | str,
        manifest: ChangeManifest,
        *,
        mode: str = "strict",
    ) -> FingerprintResult:
        if mode not in ("strict", "fast"):
            raise ValueError("unknown mode")
        directory = Path(change_dir).absolute()
        # An individual call never reuses an earlier operation's source. A
        # multi-change check owns the retry so no mixed results can escape.
        binding_changed = False
        for attempt in range(2):
            try:
                return self._read(directory, manifest, mode, binding_changed=binding_changed)
            except (SourceUnstableError, OSError) as exc:
                binding_changed = isinstance(exc, _BindingChanged)
                if self._scope is not None or attempt:
                    raise SourceUnstableError(f"unstable fingerprint inputs: {exc}") from exc
        raise AssertionError("unreachable")  # pragma: no cover

    def _read(
        self,
        directory: Path,
        supplied: ChangeManifest,
        mode: str,
        *,
        binding_changed: bool,
    ) -> FingerprintResult:
        current = self._manifest(directory)
        changed = current != supplied
        token = _binding_input_token(self.root, directory, current)
        scope = self._scope
        source = scope.source_once() if scope else collect_source(self.root, strict_unstable=True)
        fingerprint = bind_change(source, directory, current)
        if scope:
            self._bindings.append((directory, current, token))
        elif mode == "fast":
            _verify_content(source)
        self._verify_binding(directory, current, token)
        reason = None
        if mode == "fast":
            reason = "manifest-changed" if changed else self._reason()
        return FingerprintResult(
            fingerprint=fingerprint,
            requested_mode=mode,
            effective_mode="strict",
            hit_source=None,
            fallback_reason=reason,
            git_audit_collected_at=source.git_collected_at,
            source_collected_at=source.collected_at,
            manifest_changed=changed,
            binding_changed=changed or binding_changed,
        )


def _verify_content(source: SourceSnapshot) -> None:
    """Compare live bytes AND live Git selection, including hidden ignore rules.

    No extra Git audit is needed. A mismatch invalidates the whole operation.
    This is a second observation, not a filesystem-wide atomic snapshot.
    """
    current = _read_source_digests(source.root, source.paths, _hash_file_for_snapshot)
    if tuple(current) != source.file_digests:
        raise SourceUnstableError("source content changed during verification")
    if tuple(list_source_files(source.root)) != source.paths:
        raise SourceUnstableError("source selection changed during verification")


def compute_fingerprint_service(
    root: Path | str,
    change_dir: Path | str,
    manifest: ChangeManifest,
    *,
    mode: str = "strict",
    events: EventSource | None = None,
) -> FingerprintResult:
    """Module-level strict/fast entry; module-level strict stays the default."""

    service = FingerprintService(root, events=events)
    try:
        return service.compute(change_dir, manifest, mode=mode)
    finally:
        service.close()
