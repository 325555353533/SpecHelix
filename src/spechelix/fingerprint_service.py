"""PR-05 read-only fingerprint service.

Strict mode keeps the old full-content read.  Fast mode is only allowed when a
trusted event source provides a kernel-ordered generation and an immutable
in-process source mirror at that generation.  Content edits of known regular
files are rehashed incrementally; collection, Git, ignore and identity changes
fall back to a full read with an explicit reason.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from contextlib import suppress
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
    find_active_writer,
)
from .fingerprint import (
    Fingerprint,
    SourceSnapshot,
    SourceUnstableError,
    _file_sha,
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
                "git_audit_stale": self.git_audit_stale,
                "git_audit_collected_at": self.git_audit_collected_at,
                "source_collected_at": self.source_collected_at,
                "manifest_changed": self.manifest_changed,
                "binding_changed": self.binding_changed,
            }
        )
        return payload


@dataclass(frozen=True, slots=True)
class _Mirror:
    source: SourceSnapshot
    generation: int | None
    instance: str | None
    identities: EventIdentityMap | None
    git_guard: GitGuard | None
    git_token: str | None
    invalidate_paths: frozenset[str]
    root_id: int | None
    pending_paths: frozenset[str]
    trusted: bool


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
        except OSError:
            add(label, "unreadable")

    add_file("constitution", root / ".spechelix" / "constitution.md")
    for name in ("proposal.md", "design.md", "gates.json"):
        add_file(name, change_dir / name)
    for directory_name in ("specs", "baseline"):
        directory = change_dir / directory_name
        if not directory.is_dir():
            digest.update(f"{directory_name}:no-dir\0".encode("ascii"))
            continue
        try:
            files = sorted(
                path for path in directory.rglob("*") if path.is_file()
            )
        except OSError:
            digest.update(f"{directory_name}:unreadable\0".encode("ascii"))
            continue
        for file in files:
            add_file(file.relative_to(change_dir).as_posix(), file)
    try:
        manifest_payload = manifest.to_dict()
    except Exception:
        manifest_payload = repr(manifest)
    digest.update(
        json.dumps(
            manifest_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("ascii")
    )
    return digest.hexdigest()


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
        self._mirror: _Mirror | None = None
        self._state_version = 0
        self._state_lock = threading.RLock()

    # Compatibility/readability views for tests and diagnostics; all mutations
    # go through the versioned publish/clear paths below.
    @property
    def _source(self) -> SourceSnapshot | None:
        view = self._mirror
        return view.source if view is not None else None

    @property
    def _generation(self) -> int | None:
        view = self._mirror
        return view.generation if view is not None else None

    @property
    def _instance(self) -> str | None:
        view = self._mirror
        return view.instance if view is not None else None

    @property
    def _identities(self) -> EventIdentityMap | None:
        view = self._mirror
        return view.identities if view is not None else None

    @property
    def _git_guard(self) -> GitGuard | None:
        view = self._mirror
        return view.git_guard if view is not None else None

    @property
    def _git_token(self) -> str | None:
        view = self._mirror
        return view.git_token if view is not None else None

    @property
    def _invalidate_paths(self) -> frozenset[str]:
        view = self._mirror
        return view.invalidate_paths if view is not None else frozenset()

    @property
    def _root_id(self) -> int | None:
        view = self._mirror
        return view.root_id if view is not None else None

    @property
    def _pending_paths(self) -> frozenset[str]:
        view = self._mirror
        return view.pending_paths if view is not None else frozenset()

    @property
    def _trusted(self) -> bool:
        view = self._mirror
        return view.trusted if view is not None else False

    def close(self) -> None:
        with self._state_lock:
            self._mirror = None
            self._state_version += 1
        close = getattr(self.events, "close", None)
        if callable(close):
            close()

    def __enter__(self) -> FingerprintService:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        with suppress(Exception):
            self.close()

    def clear_mirror(self) -> None:
        with self._state_lock:
            self._mirror = None
            self._state_version += 1

    def _view(self) -> tuple[_Mirror | None, int]:
        with self._state_lock:
            return self._mirror, self._state_version

    def _publish_mirror(
        self, mirror: _Mirror, expected_version: int | None = None
    ) -> bool:
        with self._state_lock:
            if expected_version is not None and self._state_version != expected_version:
                return False
            self._mirror = mirror
            self._state_version += 1
            return True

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

    def _changes_since(
        self, generation: int, identities: EventIdentityMap | None
    ) -> EventChanges:
        explicit = getattr(self.events, "changes_since_with_identities", None)
        if callable(explicit):
            return explicit(generation, identities)
        return self.events.changes_since(generation)

    def _prepare_identities(
        self, source: SourceSnapshot, guard: GitGuard | None
    ) -> tuple[EventIdentityMap | None, str | None]:
        git_dirs = guard.git_directories if guard is not None else ()
        invalidate = guard.invalidate_paths if guard is not None else ()
        return build_identity_map(
            self.root,
            source.paths,
            git_directories=git_dirs,
            invalidate_paths=invalidate,
            file_ids=(
                source.file_ids
                if len(source.file_ids) == len(source.paths)
                else None
            ),
        )

    def _audit_active_writers(
        self, identities: EventIdentityMap | None
    ) -> str | None:
        if identities is None:
            return "identity-map-unavailable"
        audit = getattr(self.events, "written_source_paths", None)
        if callable(audit):
            unclosed, error = audit(identities)
            if error is not None:
                return error
            if not unclosed:
                return None
            return find_active_writer(self.root, tuple(unclosed))
        paths = tuple(
            sorted(
                {
                    path
                    for paths in identities.files.values()
                    for path in paths
                }
            )
        )
        return find_active_writer(self.root, paths)

    def _invalidate_rel(self, guard: GitGuard | None) -> frozenset[str]:
        if guard is None:
            return frozenset()
        return frozenset(
            path.resolve().relative_to(self.root).as_posix()
            for path in guard.invalidate_paths
            if path.resolve().is_relative_to(self.root)
        )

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
                binding_changed=True,
            )
        return self._fast(change_path, fresh)

    def _collect_strict(
        self,
        *,
        with_file_ids: bool = False,
        is_git_repo: bool | None = None,
    ) -> SourceSnapshot:
        last: SourceUnstableError | None = None
        for _ in range(2):
            try:
                return collect_source(
                    self.root,
                    strict_unstable=True,
                    with_file_ids=with_file_ids,
                    is_git_repo=is_git_repo,
                )
            except SourceUnstableError as exc:
                last = exc
        assert last is not None
        raise SourceUnstableError(f"source tree remained unstable: {last}") from last

    def _root_unchanged(self, root_id: int | None) -> bool:
        if root_id is None:
            return False
        try:
            return os.stat(self.root).st_ino == root_id
        except OSError:
            return False

    def _git_token_matches(self, guard: GitGuard | None, token: str | None) -> bool:
        if guard is None:
            return True
        current = guard.token()
        return current is not None and current == token

    def _strict(
        self,
        change_dir: Path,
        manifest: ChangeManifest,
        *,
        requested_mode: str,
        reason: str | None,
        manifest_changed: bool = False,
        binding_changed: bool = False,
    ) -> FingerprintResult:
        current_manifest = manifest
        requires_guard = bool(getattr(self.events, "requires_git_guard", False))
        replay = bool(getattr(self.events, "supports_generation_replay", False))
        observed_instability: str | None = None

        for attempt in range(2):
            fresh, changed_now, manifest_reason = self._fresh_manifest(
                change_dir, current_manifest
            )
            if changed_now:
                manifest_changed = True
                if manifest_reason == "manifest-unreadable":
                    observed_instability = "manifest-unreadable"
                    if attempt == 0:
                        continue
                    raise SourceUnstableError(
                        "active manifest remained unreadable during strict read"
                    )
                current_manifest = fresh

            version_before = self._state_version_for_attempt()
            binding_start = _binding_input_token(
                self.root, change_dir, current_manifest
            )
            guard: GitGuard | None = None
            git_token: str | None = None
            guard_error: str | None = None
            if requires_guard:
                guard, guard_error = capture_git_guard(self.root)
                if guard is not None:
                    git_token = guard.token()
                    if git_token is None:
                        guard = None
                        guard_error = "git-config-unavailable"

            start = self._sync()
            requires_writer_guard = bool(
                getattr(self.events, "requires_writer_guard", False)
            )
            source = self._collect_strict(
                with_file_ids=requires_writer_guard,
                is_git_repo=guard.is_git_repo if guard is not None else None,
            )
            fingerprint = bind_change(source, change_dir, current_manifest)
            binding_after = _binding_input_token(
                self.root, change_dir, current_manifest
            )
            identities: EventIdentityMap | None = None
            identity_error: str | None = None
            if requires_guard:
                identities, identity_error = self._prepare_identities(source, guard)
            writer_error: str | None = None
            if requires_writer_guard:
                writer_error = self._audit_active_writers(identities)
            end = self._sync()

            unstable: str | None = None
            if (
                requires_guard
                and guard is not None
                and guard.token() != git_token
            ):
                unstable = "git-inputs-changed"

            fresh_after, changed_after, after_reason = self._fresh_manifest(
                change_dir, current_manifest
            )
            if changed_after:
                manifest_changed = True
                binding_changed = True
                if after_reason == "manifest-unreadable":
                    unstable = unstable or "manifest-unreadable"
                else:
                    current_manifest = fresh_after
                    unstable = unstable or "manifest-changed"
            elif binding_after != binding_start:
                binding_changed = True
                unstable = unstable or "binding-changed"

            stable_generation = end.generation
            if unstable is None:
                if (
                    start.trusted
                    and end.trusted
                    and start.instance != end.instance
                ):
                    unstable = "watcher-instance-changed"
                elif (
                    start.trusted
                    and end.trusted
                    and start.generation != end.generation
                ):
                    if not replay:
                        unstable = "concurrent-change"
                    elif identities is None and requires_guard:
                        unstable = "source-identity-unavailable"
                    else:
                        try:
                            during = self._changes_since(start.generation, identities)
                        except Exception:
                            unstable = "event-source-error"
                        else:
                            if (
                                during.gap
                                or during.collection_uncertain
                                or during.paths
                                or during.open_paths
                                or during.closed_paths
                            ):
                                unstable = during.reason or "concurrent-change"
                            elif during.through_generation is not None:
                                stable_generation = during.through_generation

            if unstable is None:
                fresh_final, changed_final, final_reason = self._fresh_manifest(
                    change_dir, current_manifest
                )
                if changed_final:
                    manifest_changed = True
                    binding_changed = True
                    if final_reason == "manifest-unreadable":
                        unstable = "manifest-unreadable"
                    else:
                        current_manifest = fresh_final
                        unstable = final_reason or "manifest-changed"
                elif (
                    _binding_input_token(self.root, change_dir, current_manifest)
                    != binding_start
                ):
                    binding_changed = True
                    unstable = "binding-changed"

            if unstable is not None:
                observed_instability = unstable
                if unstable == "manifest-unreadable":
                    if attempt == 0:
                        continue
                    raise SourceUnstableError(
                        "active manifest remained unreadable during strict read"
                    )
                if attempt == 0:
                    continue
                raise SourceUnstableError(
                    "source, Git or binding inputs remained unstable after one retry: "
                    + unstable
                )

            continuous = bool(
                start.trusted and end.trusted and start.instance == end.instance
            )
            mirror: _Mirror | None = None
            cache_reason: str | None = None
            if requires_guard:
                if (
                    continuous
                    and guard is not None
                    and identities is not None
                    and identity_error is None
                ):
                    mirror = _Mirror(
                        source=source,
                        generation=stable_generation,
                        instance=end.instance,
                        identities=identities,
                        git_guard=guard,
                        git_token=git_token,
                        invalidate_paths=self._invalidate_rel(guard),
                        root_id=identities.root_id,
                        pending_paths=frozenset(),
                        trusted=writer_error is None,
                    )
                else:
                    cache_reason = (
                        end.reason
                        or start.reason
                        or guard_error
                        or identity_error
                        or "watcher-untrusted"
                    )
            else:
                if continuous:
                    try:
                        root_id = os.stat(self.root).st_ino
                    except OSError:
                        root_id = None
                    if root_id is not None:
                        mirror = _Mirror(
                            source=source,
                            generation=stable_generation,
                            instance=end.instance,
                            identities=None,
                            git_guard=None,
                            git_token=None,
                            invalidate_paths=frozenset(),
                            root_id=root_id,
                            pending_paths=frozenset(),
                            trusted=True,
                        )
                if mirror is None:
                    cache_reason = end.reason or start.reason or "watcher-untrusted"

            if mirror is not None:
                self._publish_mirror(mirror, version_before)
            elif self._state_version_for_attempt() == version_before:
                self.clear_mirror()

            result_reason = reason
            if requested_mode == "fast" and mirror is None:
                if result_reason in {None, "cache-cold"} and cache_reason is not None:
                    result_reason = cache_reason
                elif result_reason is None:
                    result_reason = "cache-not-published"
            elif (
                requested_mode == "fast"
                and mirror is not None
                and not mirror.trusted
                and writer_error is not None
                and result_reason in {None, "cache-cold"}
            ):
                result_reason = writer_error
            elif (
                requested_mode == "fast"
                and reason in {None, "cache-cold"}
                and observed_instability is not None
            ):
                result_reason = observed_instability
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
                binding_changed=binding_changed,
            )
        raise SourceUnstableError(
            "source, Git or binding inputs remained unstable after one retry"
        )  # pragma: no cover

    def _state_version_for_attempt(self) -> int:
        with self._state_lock:
            return self._state_version

    def _refresh_source(
        self,
        source: SourceSnapshot,
        invalidate_paths: frozenset[str],
        changed_paths: tuple[str, ...] | set[str],
    ) -> tuple[SourceSnapshot | None, tuple[str, ...], str | None]:
        if len(source.file_digests) != len(source.paths):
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
                rel in invalidate_paths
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

    def _fallback_strict(
        self,
        change_dir: Path,
        manifest: ChangeManifest,
        reason: str,
        *,
        manifest_changed: bool = False,
        binding_changed: bool = False,
    ) -> FingerprintResult:
        return self._strict(
            change_dir,
            manifest,
            requested_mode="fast",
            reason=reason,
            manifest_changed=manifest_changed,
            binding_changed=binding_changed,
        )

    def _fast(
        self, change_dir: Path, manifest: ChangeManifest
    ) -> FingerprintResult:
        view, version = self._view()
        if view is None:
            return self._fallback_strict(change_dir, manifest, "cache-cold")
        start = self._sync()
        if not start.trusted:
            return self._fallback_strict(
                change_dir, manifest, start.reason or "watcher-untrusted"
            )
        if start.instance != view.instance or start.generation is None or view.generation is None:
            return self._fallback_strict(change_dir, manifest, "generation-mismatch")
        replay = bool(getattr(self.events, "supports_generation_replay", False))
        if not replay and start.generation != view.generation:
            return self._fallback_strict(change_dir, manifest, "generation-mismatch")
        if start.generation < view.generation:
            return self._fallback_strict(change_dir, manifest, "generation-mismatch")
        if not self._root_unchanged(view.root_id):
            return self._fallback_strict(
                change_dir, manifest, "root-identity-changed"
            )
        if not self._git_token_matches(view.git_guard, view.git_token):
            return self._fallback_strict(change_dir, manifest, "git-inputs-changed")

        binding_start = _binding_input_token(self.root, change_dir, manifest)
        try:
            changes = self._changes_since(view.generation, view.identities)
        except Exception:
            return self._fallback_strict(change_dir, manifest, "event-source-error")
        if changes.gap:
            return self._fallback_strict(
                change_dir, manifest, changes.reason or "event-gap"
            )
        if changes.collection_uncertain:
            return self._fallback_strict(
                change_dir, manifest, changes.reason or "collection-uncertain"
            )
        boundary = (
            changes.through_generation
            if changes.through_generation is not None
            else start.generation
        )
        open_candidates = set(changes.open_paths) | set(view.pending_paths)
        if open_candidates:
            writer_error = find_active_writer(
                self.root, tuple(sorted(open_candidates))
            )
            if writer_error is not None:
                return self._fallback_strict(
                    change_dir,
                    manifest,
                    changes.reason or writer_error,
                )
        # A normal close can be logged a moment after the writer returns.  The
        # sharing probe above proves no write handle remains for open candidates;
        # rehash them exactly like closed paths and keep no unclosed state.
        rehash_paths = (
            set(changes.paths)
            | set(changes.closed_paths)
            | open_candidates
        )
        source = view.source
        rehashed: tuple[str, ...] = ()
        if rehash_paths:
            refreshed, rehashed_paths, error = self._refresh_source(
                source, view.invalidate_paths, rehash_paths
            )
            if refreshed is None:
                return self._fallback_strict(
                    change_dir,
                    manifest,
                    changes.reason or error or "changes-detected",
                )
            source = refreshed
            rehashed = rehashed_paths

        fingerprint = bind_change(source, change_dir, manifest)
        binding_post = _binding_input_token(self.root, change_dir, manifest)
        fresh_after, manifest_changed, manifest_reason = self._fresh_manifest(
            change_dir, manifest
        )
        if manifest_changed:
            return self._fallback_strict(
                change_dir,
                fresh_after,
                manifest_reason or "manifest-changed",
                manifest_changed=True,
                binding_changed=True,
            )
        if binding_post != binding_start:
            result = self._fallback_strict(
                change_dir, manifest, "binding-changed"
            )
            return replace(result, binding_changed=True)

        trust_now = view.trusted
        if (
            not trust_now
            and bool(getattr(self.events, "requires_writer_guard", False))
        ):
            if view.identities is None:
                return self._fallback_strict(
                    change_dir, manifest, "identity-map-unavailable"
                )
            writer_error = find_active_writer(
                self.root,
                tuple(
                    sorted(
                        {
                            path
                            for paths in view.identities.files.values()
                            for path in paths
                        }
                    )
                ),
            )
            if writer_error is not None:
                return self._fallback_strict(change_dir, manifest, writer_error)
            trust_now = True

        end = self._sync()
        if (
            not end.trusted
            or end.instance != start.instance
            or not self._root_unchanged(view.root_id)
            or not self._git_token_matches(view.git_guard, view.git_token)
        ):
            return self._fallback_strict(change_dir, manifest, "concurrent-change")

        final_generation = end.generation
        if end.generation != boundary:
            if not replay:
                return self._fallback_strict(
                    change_dir, manifest, "concurrent-change"
                )
            try:
                after = self._changes_since(boundary, view.identities)
            except Exception:
                return self._fallback_strict(
                    change_dir, manifest, "event-source-error"
                )
            if (
                after.gap
                or after.collection_uncertain
                or after.paths
                or after.open_paths
                or after.closed_paths
            ):
                return self._fallback_strict(
                    change_dir, manifest, after.reason or "concurrent-change"
                )
            if after.through_generation is not None:
                final_generation = after.through_generation
            if not self._root_unchanged(view.root_id) or not self._git_token_matches(
                view.git_guard, view.git_token
            ):
                return self._fallback_strict(
                    change_dir, manifest, "concurrent-change"
                )

        fresh_final, final_manifest_changed, final_reason = self._fresh_manifest(
            change_dir, manifest
        )
        if final_manifest_changed:
            return self._fallback_strict(
                change_dir,
                fresh_final,
                final_reason or "manifest-changed",
                manifest_changed=True,
                binding_changed=True,
            )
        if _binding_input_token(self.root, change_dir, manifest) != binding_start:
            result = self._fallback_strict(
                change_dir, manifest, "binding-changed"
            )
            return replace(result, binding_changed=True)

        candidate = _Mirror(
            source=source,
            generation=final_generation,
            instance=view.instance,
            identities=view.identities,
            git_guard=view.git_guard,
            git_token=view.git_token,
            invalidate_paths=view.invalidate_paths,
            root_id=view.root_id,
            pending_paths=frozenset(),
            trusted=trust_now,
        )
        if not self._publish_mirror(candidate, version):
            return self._fallback_strict(
                change_dir, manifest, "concurrent-change"
            )
        return FingerprintResult(
            fingerprint=fingerprint,
            requested_mode="fast",
            effective_mode="fast",
            hit_source="incremental-rehash" if rehashed else "mirror-reuse",
            fallback_reason=None,
            watcher_instance=view.instance,
            watcher_generation=final_generation,
            watcher_continuous=True,
            rehashed_files=rehashed,
            git_audit_stale=True,
            git_audit_collected_at=source.git_collected_at,
            source_collected_at=source.collected_at,
            manifest_changed=False,
            binding_changed=False,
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

    service = FingerprintService(root, events=events)
    try:
        return service.compute(change_dir, manifest, mode=mode)
    finally:
        service.close()
