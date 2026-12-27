"""Within-operation read scope for sharing one source snapshot.

The scope lives for exactly one read-only query (``check`` / ``status`` /
``next`` / ``trace``).  It shares only the source tree snapshot and its Git
audit context; every change still re-reads its own binding inputs, tasks,
evidence, reviews, findings and canonical specs.

A scope is claimed by exactly one ``SpecHelix.check`` call.  Reusing it for a
later query (or with another workspace) is an API error, because the cached
snapshot would otherwise turn into a cross-operation cache and could return an
old green result.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .fingerprint import SourceSnapshot, SourceUnstableError, collect_source

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .workspace import Workspace


@dataclass(slots=True)
class ReadScope:
    """A lazily loaded source snapshot for one read-only operation.

    ``per_change_fallback=True`` is a verification-only route that restores the
    v0.4 behaviour (collect the source tree for every evaluated change).  It is
    never enabled by the normal CLI/service path.

    ``measure_timing=True`` is an explicit opt-in for measurement scripts; the
    default path never reads a timer (the diagnostic default-off contract).
    """

    workspace: Workspace
    mode: str = "strict"
    per_change_fallback: bool = False
    measure_timing: bool = False
    # A caller retrying a whole batch owns the one retry budget.
    retry_collection: bool = field(default=True, kw_only=True)
    source_requests: int = 0
    source_attempts: int = 0
    source_collections: int = 0
    source_retries: int = 0
    source_collect_seconds: float = 0.0
    last_retry_reason: str = ""
    _claimed: bool = field(default=False, init=False, repr=False)
    _active: bool = field(default=False, init=False, repr=False)
    _source: SourceSnapshot | None = field(default=None, init=False, repr=False)

    def claim(self, workspace: Workspace) -> None:
        """Bind this scope to the single ``check()`` call that may use it."""

        if self._claimed:
            raise ValueError(
                "ReadScope is single-use; create a new ReadScope for each read operation."
            )
        if workspace.root.resolve() != self.workspace.root.resolve():
            raise ValueError("ReadScope belongs to a different workspace; create a new ReadScope.")
        self._claimed = True
        self._active = True

    def close(self) -> None:
        """End the single operation; the snapshot is no longer readable."""

        self._active = False

    def source_once(self) -> SourceSnapshot:
        """Return this scope's source snapshot, collecting it lazily once."""

        if not self._claimed or not self._active:
            raise RuntimeError(
                "ReadScope is not active; it must be claimed by a running SpecHelix.check() operation."
            )
        self.source_requests += 1
        if self.per_change_fallback:
            return self._collect()
        if self._source is None:
            self._source = self._collect()
        return self._source

    def _collect(self) -> SourceSnapshot:
        for attempt in range(2):
            self.source_attempts += 1
            started = time.perf_counter() if self.measure_timing else None
            try:
                source = collect_source(self.workspace.root, strict_unstable=True)
            except SourceUnstableError as exc:
                if started is not None:
                    self.source_collect_seconds += time.perf_counter() - started
                if not self.retry_collection:
                    raise
                if attempt == 0:
                    self.source_retries += 1
                    self.last_retry_reason = str(exc)
                    continue
                raise SourceUnstableError(
                    f"source tree remained unstable after one retry: {exc}"
                ) from exc
            if started is not None:
                self.source_collect_seconds += time.perf_counter() - started
            self.source_collections += 1
            return source
        raise AssertionError("unreachable")  # pragma: no cover

    def stats(self) -> dict[str, Any]:
        """Counts and timing from this scope (diagnostic evidence only)."""

        return {
            "mode": self.mode,
            "per_change_fallback": self.per_change_fallback,
            "measure_timing": self.measure_timing,
            "source_requests": self.source_requests,
            "source_attempts": self.source_attempts,
            "source_collections": self.source_collections,
            "source_retries": self.source_retries,
            "source_collect_seconds": self.source_collect_seconds,
            "last_retry_reason": self.last_retry_reason,
        }
