"""Within-operation read scope for sharing one source snapshot.

The scope lives for exactly one read-only query (``check`` / ``status`` /
``next`` / ``trace``).  It shares only the source tree snapshot and its Git
audit context; every change still re-reads its own binding inputs, tasks,
evidence, reviews, findings and canonical specs.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .fingerprint import SourceSnapshot, collect_source

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .workspace import Workspace


@dataclass(slots=True)
class ReadScope:
    """A lazily loaded source snapshot for one read-only operation.

    ``per_change_fallback=True`` is a verification-only route that restores the
    v0.4 behaviour (collect the source tree for every evaluated change).  It is
    never enabled by the normal CLI/service path.
    """

    workspace: Workspace
    mode: str = "strict"
    per_change_fallback: bool = False
    source_requests: int = 0
    source_collections: int = 0
    source_collect_seconds: float = 0.0
    _source: SourceSnapshot | None = field(default=None, init=False, repr=False)

    def source_once(self) -> SourceSnapshot:
        """Return this scope's source snapshot, collecting it lazily once."""

        self.source_requests += 1
        if self.per_change_fallback:
            return self._collect()
        if self._source is None:
            self._source = self._collect()
        return self._source

    def _collect(self) -> SourceSnapshot:
        started = time.perf_counter()
        source = collect_source(self.workspace.root)
        self.source_collect_seconds += time.perf_counter() - started
        self.source_collections += 1
        return source

    def stats(self) -> dict[str, Any]:
        """Counts and timing from this scope (diagnostic evidence only)."""

        return {
            "mode": self.mode,
            "per_change_fallback": self.per_change_fallback,
            "source_requests": self.source_requests,
            "source_collections": self.source_collections,
            "source_collect_seconds": self.source_collect_seconds,
        }
