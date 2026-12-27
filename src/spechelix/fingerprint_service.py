"""PR-05 read-only fingerprint service.

Strict mode keeps the old full-content read.  Fast mode is only allowed when a
trusted event source provides a kernel-ordered generation and an immutable
in-process source mirror at that generation.  Content edits of known regular
files are rehashed incrementally; collection, Git, ignore and identity changes
fall back to a full read with an explicit reason.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import HelixError
from .event_source import (
    EventChanges,
    EventIdentityMap,
    EventSource,
    UnavailableEventSource,
    UsnJournalEventSource,
    WatchPoint,
    build_identity_map,
)
from .fingerprint import (
    Fingerprint,
    SourceSnapshot,
    SourceUnstableError,
    _hash_file_for_snapshot,
    bind_change,
    collect_source,
    source_digest_from_records,
)
from .git_guard import GitGuard, capture_git_guard
from .models import ChangeManifest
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
                "git_audit_stale": self.git_audit_stale,
                "git_audit_collected_at": self.git_audit_collected_at,
                "source_collected_at": self.source_collected_at,
                "manifest_changed": self.manifest_changed,
            }
        )
        return payload


class FingerprintService:
    """One root's in-process read-only mirror, with strict as the default."""

    def __init__(
        self,
        root: Path | str,
        *,
        events: EventSource | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.events: EventSource = events if events is not None else UnavailableEventSource()
        self._workspace: Workspace | None = None
        self._source: SourceSnapshot | None = None
        self._generation: int | None = None
        self._instance: str | None = None
        self._identities: EventIdentityMap | None = None
        self._git_guard: GitGuard | None = None
        self._git_token: str | None = None
        self._invalidate_paths: frozenset[str] = frozenset()
        self._root_id: int | None = None

    def close(self) -> None:
        close = getattr(self.events, "close", None)
        if callable(close):
            close()

    def clear_mirror(self) -> None:
        self._source = None
        self._generation = None
        self._instance = None
        self._identities = None
        self._git_guard = None
        self._git_token = None
        self._invalidate_paths = frozenset()
        self._root_id = None

    def _fresh_manifest(
        self, change_dir: Path, manifest: ChangeManifest
    ) -> tuple[ChangeManifest, bool, str | None]:
        try:
            if self._workspace is None:
                self._workspace = Workspace.load(self.root)
            fresh = self._workspace.read_manifest(change_dir)
        except (HelixError, OSError, ValueError):
            return manifest, True, "manifest-unreadable"
        if fresh != manifest:
            return fresh, True, "manifest-changed"
        return fresh, False, None

    def _sync(self) -> WatchPoint:
        try:
            return self.events.synchronize()
        except Exception:
            return WatchPoint(False, None, "watcher-error")

    def compute(
        self,
        change_dir: Path | str,
        manifest: ChangeManifest,
        *,
        mode: str = "strict",
    ) -> FingerprintResult:
        if mode not in ("strict", "fast"):
            raise ValueError("unknown mode")
        change_path = Path(change_dir).resolve()
        fresh, manifest_changed, manifest_reason = self._fresh_manifest(
            change_path, manifest
        )
        if mode == "strict":
            return self._strict(
                change_path,
                fresh,
                requested_mode="strict",
                reason=None,
                manifest_changed=manifest_changed,
            )
        if manifest_changed:
            return self._strict(
                change_path,
                fresh,
                requested_mode="fast",
                reason=manifest_reason or "manifest-changed",
                manifest_changed=True,
            )
        return self._fast(change_path, fresh)

    def _collect_strict(self) -> SourceSnapshot:
        last: SourceUnstableError | None = None
        for _ in range(2):
            try:
                return collect_source(self.root, strict_unstable=True)
            except SourceUnstableError as exc:
                last = exc
        assert last is not None
        raise SourceUnstableError(f"source tree remained unstable: {last}") from last

    def _publish_mirror(self, source: SourceSnapshot, end: WatchPoint) -> str | None:
        """Return None on publish, otherwise a fallback reason."""

        requires_guard = bool(getattr(self.events, "requires_git_guard", False))
        identities: EventIdentityMap | None = None
        guard: GitGuard | None = None
        token: str | None = None
        invalidate_paths: frozenset[str] = frozenset()
        root_id: int | None = None
        if requires_guard:
            guard, error = capture_git_guard(self.root)
            if guard is None:
                self.clear_mirror()
                return error or "git-guard-unavailable"
            identities, error = build_identity_map(
                self.root,
                source.paths,
                git_directories=guard.git_directories,
                invalidate_paths=guard.invalidate_paths,
            )
            if identities is None:
                self.clear_mirror()
                return error or "identity-map-unavailable"
            token = guard.token()
            if token is None:
                self.clear_mirror()
                return "git-config-unavailable"
            invalidate_paths = frozenset(
                path.resolve().relative_to(self.root).as_posix()
                for path in guard.invalidate_paths
                if path.resolve().is_relative_to(self.root)
            )
            root_id = identities.root_id
            bind = getattr(self.events, "bind_identities", None)
            if callable(bind):
                bind(identities)
        else:
            try:
                root_id = os.stat(self.root).st_ino
            except OSError:
                self.clear_mirror()
                return "root-identity-unavailable"

        self._source = source
        self._generation = end.generation
        self._instance = end.instance
        self._identities = identities
        self._git_guard = guard
        self._git_token = token
        self._invalidate_paths = invalidate_paths
        self._root_id = root_id
        return None

    def _root_unchanged(self) -> bool:
        if self._root_id is None:
            return False
        try:
            return os.stat(self.root).st_ino == self._root_id
        except OSError:
            return False

    def _git_token_matches(self) -> bool:
        if self._git_guard is None:
            return True
        token = self._git_guard.token()
        return token is not None and token == self._git_token

    def _strict(
        self,
        change_dir: Path,
        manifest: ChangeManifest,
        *,
        requested_mode: str,
        reason: str | None,
        manifest_changed: bool = False,
    ) -> FingerprintResult:
        start = self._sync()
        source = self._collect_strict()
        fingerprint = bind_change(source, change_dir, manifest)
        end = self._sync()
        continuous = bool(
            start.trusted
            and end.trusted
            and start.instance == end.instance
        )
        cache_reason: str | None = None
        if continuous and start.generation == end.generation:
            cache_reason = self._publish_mirror(source, end)
        elif (
            continuous
            and bool(getattr(self.events, "supports_generation_replay", False))
            and start.generation is not None
            and end.generation is not None
            and end.generation > start.generation
        ):
            # USN generations are volume-wide.  Unrelated activity elsewhere on
            # the volume must not invalidate a valid source mirror.  Publish a
            # candidate, then inspect only source-relevant records from the
            # start boundary; discard the candidate if the source moved.
            cache_reason = self._publish_mirror(source, end)
            if cache_reason is None:
                try:
                    during = self.events.changes_since(start.generation)
                except Exception:
                    cache_reason = "event-source-error"
                else:
                    if during.gap or during.collection_uncertain or during.paths:
                        cache_reason = (
                            during.reason or "concurrent-change"
                        )
                    else:
                        self._generation = (
                            during.through_generation
                            if during.through_generation is not None
                            else end.generation
                        )
                        cache_reason = None
                if cache_reason is not None:
                    self.clear_mirror()
        else:
            self.clear_mirror()
            cache_reason = "concurrent-change" if continuous else (
                end.reason or start.reason or "watcher-untrusted"
            )
        result_reason = reason
        if requested_mode == "fast" and self._source is None:
            if result_reason in {None, "cache-cold"} and cache_reason is not None:
                result_reason = cache_reason
            elif result_reason is None:
                result_reason = "cache-not-published"
        return FingerprintResult(
            fingerprint=fingerprint,
            requested_mode=requested_mode,
            effective_mode="strict",
            hit_source=None,
            fallback_reason=result_reason,
            watcher_instance=end.instance if end.trusted else None,
            watcher_generation=end.generation if end.trusted else None,
            watcher_continuous=continuous,
            git_audit_stale=False,
            git_audit_collected_at=source.git_collected_at,
            source_collected_at=source.collected_at,
            manifest_changed=manifest_changed,
        )

    def _refresh_source(
        self, changed_paths: tuple[str, ...]
    ) -> tuple[SourceSnapshot | None, tuple[str, ...], str | None]:
        source = self._source
        if source is None or len(source.file_digests) != len(source.paths):
            return None, (), "cache-record-unavailable"
        index = {rel: position for position, rel in enumerate(source.paths)}
        digests = list(source.file_digests)
        updated: set[str] = set()
        try:
            root_device = os.stat(self.root).st_dev
        except OSError:
            return None, (), "root-identity-unavailable"
        for raw in sorted(set(changed_paths)):
            rel = raw.replace("\\", "/") if os.name == "nt" else raw
            position = index.get(rel)
            if position is None:
                return None, (), "changes-detected"
            if (
                rel in self._invalidate_paths
                or Path(rel).name.casefold() == ".gitignore"
            ):
                return None, (), "git-inputs-changed"
            absolute = self.root / rel
            try:
                if absolute.is_symlink() or not absolute.is_file():
                    return None, (), "path-set-changed"
                st = os.stat(absolute)
                if st.st_dev != root_device:
                    return None, (), "cross-volume-source"
                file_digest = _hash_file_for_snapshot(absolute)
            except SourceUnstableError:
                return None, (), "source-unstable"
            except OSError:
                return None, (), "path-set-changed"
            digests[position] = file_digest
            updated.add(rel)
        digest = source_digest_from_records(source.paths, digests)
        refreshed = replace(
            source,
            code_digest=digest,
            file_digests=tuple(digests),
            collected_at=datetime.now(UTC).isoformat(),
        )
        return refreshed, tuple(sorted(updated)), None

    def _fast(
        self, change_dir: Path, manifest: ChangeManifest
    ) -> FingerprintResult:
        start = self._sync()
        if not start.trusted:
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason=start.reason or "watcher-untrusted",
            )
        if self._source is None or self._generation is None:
            return self._strict(
                change_dir, manifest, requested_mode="fast", reason="cache-cold"
            )
        replay = bool(getattr(self.events, "supports_generation_replay", False))
        can_replay = (
            replay
            and start.generation is not None
            and self._generation is not None
            and start.generation >= self._generation
        )
        if start.instance != self._instance or (
            start.generation != self._generation and not can_replay
        ):
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason="generation-mismatch",
            )
        if not self._root_unchanged():
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason="root-identity-changed",
            )
        if not self._git_token_matches():
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason="git-inputs-changed",
            )
        try:
            changes = self.events.changes_since(self._generation)
        except Exception:
            return self._strict(
                change_dir, manifest, requested_mode="fast", reason="event-source-error"
            )
        if changes.gap:
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason=changes.reason or "event-gap",
            )
        if changes.collection_uncertain:
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason=changes.reason or "collection-uncertain",
            )
        boundary = (
            changes.through_generation
            if changes.through_generation is not None
            else start.generation
        )
        source = self._source
        rehashed: tuple[str, ...] = ()
        if changes.paths:
            refreshed, rehashed_paths, error = self._refresh_source(changes.paths)
            if refreshed is None:
                return self._strict(
                    change_dir,
                    manifest,
                    requested_mode="fast",
                    reason=changes.reason or error or "changes-detected",
                )
            source = refreshed
            rehashed = rehashed_paths
        fingerprint = bind_change(source, change_dir, manifest)
        end = self._sync()
        if (
            not end.trusted
            or end.instance != start.instance
            or not self._root_unchanged()
            or not self._git_token_matches()
        ):
            return self._strict(
                change_dir, manifest, requested_mode="fast", reason="concurrent-change"
            )
        final_generation = end.generation
        if end.generation != boundary:
            if not bool(getattr(self.events, "supports_generation_replay", False)):
                return self._strict(
                    change_dir, manifest, requested_mode="fast", reason="concurrent-change"
                )
            try:
                after = self.events.changes_since(boundary)
            except Exception:
                return self._strict(
                    change_dir, manifest, requested_mode="fast", reason="event-source-error"
                )
            if after.gap or after.collection_uncertain or after.paths:
                return self._strict(
                    change_dir,
                    manifest,
                    requested_mode="fast",
                    reason=after.reason or "concurrent-change",
                )
            if not self._root_unchanged() or not self._git_token_matches():
                return self._strict(
                    change_dir, manifest, requested_mode="fast", reason="concurrent-change"
                )
            final_generation = (
                after.through_generation
                if after.through_generation is not None
                else end.generation
            )
        self._source = source
        self._generation = final_generation
        self._instance = end.instance
        return FingerprintResult(
            fingerprint=fingerprint,
            requested_mode="fast",
            effective_mode="fast",
            hit_source="incremental-rehash" if rehashed else "mirror-reuse",
            fallback_reason=None,
            watcher_instance=end.instance,
            watcher_generation=final_generation,
            watcher_continuous=True,
            rehashed_files=rehashed,
            git_audit_stale=True,
            git_audit_collected_at=source.git_collected_at,
            source_collected_at=source.collected_at,
            manifest_changed=False,
        )


def compute_fingerprint_service(
    root: Path | str,
    change_dir: Path | str,
    manifest: ChangeManifest,
    *,
    mode: str = "strict",
    events: EventSource | None = None,
) -> FingerprintResult:
    """Module-level strict/fast entry; module-level strict stays the default."""

    return FingerprintService(root, events=events).compute(change_dir, manifest, mode=mode)
