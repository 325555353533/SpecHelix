"""PR-05 read-only fingerprint service.

Strict mode keeps the old full-content read.  Fast mode is only allowed when a
replaceable event source gives a trusted, stable generation around a cached
in-process ``SourceSnapshot``.  Any uncertainty returns the strict result with
an explicit fallback reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .fingerprint import (
    Fingerprint,
    SourceSnapshot,
    SourceUnstableError,
    bind_change,
    collect_source,
)
from .models import ChangeManifest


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
            }
        )
        return payload


class FingerprintService:
    """One root's in-process read-only mirror, with strict as the default.

    The mirror stores only an immutable ``SourceSnapshot``.  It never owns
    evidence, report state, or gate decisions.  A strict request always reads
    all current source content.  A fast request is admitted only when the event
    source is trusted before and after the binding and its generation did not
    move.  Any doubt falls back to strict with a machine-readable reason.
    """

    def __init__(
        self,
        root: Path | str,
        *,
        events: EventSource | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.events: EventSource = events if events is not None else UnavailableEventSource()
        self._source: SourceSnapshot | None = None
        self._generation: int | None = None
        self._instance: str | None = None

    def clear_mirror(self) -> None:
        self._source = None
        self._generation = None
        self._instance = None

    def compute(
        self,
        change_dir: Path | str,
        manifest: ChangeManifest,
        *,
        mode: str = "strict",
    ) -> FingerprintResult:
        if mode not in ("strict", "fast"):
            raise ValueError("unknown mode")
        if mode == "strict":
            return self._strict(change_dir, manifest, requested_mode="strict", reason=None)
        return self._fast(change_dir, manifest)

    def _collect_strict(self) -> SourceSnapshot:
        last: SourceUnstableError | None = None
        for _ in range(2):
            try:
                return collect_source(self.root, strict_unstable=True)
            except SourceUnstableError as exc:
                last = exc
        assert last is not None
        raise SourceUnstableError(f"source tree remained unstable: {last}") from last

    def _strict(
        self,
        change_dir: Path | str,
        manifest: ChangeManifest,
        *,
        requested_mode: str,
        reason: str | None,
    ) -> FingerprintResult:
        start = self.events.synchronize()
        source = self._collect_strict()
        fingerprint = bind_change(source, Path(change_dir).resolve(), manifest)
        end = self.events.synchronize()
        if (
            start.trusted
            and end.trusted
            and start.generation == end.generation
            and start.instance == end.instance
        ):
            self._source = source
            self._generation = end.generation
            self._instance = end.instance
        else:
            self.clear_mirror()
        return FingerprintResult(
            fingerprint=fingerprint,
            requested_mode=requested_mode,
            effective_mode="strict",
            hit_source=None,
            fallback_reason=reason,
            watcher_instance=end.instance if end.trusted else None,
            watcher_generation=end.generation if end.trusted else None,
            watcher_continuous=bool(end.trusted and start.trusted and start.instance == end.instance),
        )

    def _fast(self, change_dir: Path | str, manifest: ChangeManifest) -> FingerprintResult:
        start = self.events.synchronize()
        if not start.trusted:
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason=start.reason or "watcher-untrusted",
            )
        if self._source is None:
            return self._strict(
                change_dir, manifest, requested_mode="fast", reason="cache-cold"
            )
        if start.instance != self._instance or start.generation != self._generation:
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason="generation-mismatch",
            )
        changes = self.events.changes_since(self._generation or 0)
        if changes.gap or changes.collection_uncertain or changes.paths:
            return self._strict(
                change_dir,
                manifest,
                requested_mode="fast",
                reason=changes.reason or "changes-detected",
            )
        fingerprint = bind_change(self._source, Path(change_dir).resolve(), manifest)
        end = self.events.synchronize()
        if (
            not end.trusted
            or end.generation != start.generation
            or end.instance != start.instance
        ):
            return self._strict(
                change_dir, manifest, requested_mode="fast", reason="concurrent-change"
            )
        return FingerprintResult(
            fingerprint=fingerprint,
            requested_mode="fast",
            effective_mode="fast",
            hit_source="mirror-reuse",
            fallback_reason=None,
            watcher_instance=end.instance,
            watcher_generation=end.generation,
            watcher_continuous=True,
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
