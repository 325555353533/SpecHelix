"""Bounded, incremental capture of one child-process output stream.

The public evidence keeps the historical flat fields (SHA-256, byte/line
counts, and the final 4,000 decoded characters).  Memory never scales with the
total output: only incremental state plus bounded head/tail buffers are kept.
"""

from __future__ import annotations

import codecs
import hashlib
import re
import threading
from dataclasses import dataclass
from typing import Any

READ_SIZE = 64 * 1024
DEFAULT_HEAD_LIMIT = 4000
DEFAULT_TAIL_LIMIT = 4000
CAPTURE_VERSION = 1

_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_LINE_BREAKS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")
_SPECIAL_LINE_BREAKS = re.compile("[\v\f\x1c\x1d\x1e\x85\u2028\u2029]")


@dataclass(frozen=True, slots=True)
class StreamCaptureResult:
    """Immutable snapshot of one captured stream."""

    sha256: str
    byte_count: int
    line_count: int
    char_count: int
    head: str
    tail: str
    head_truncated: bool
    tail_truncated: bool
    complete: bool
    error: str | None = None

    @classmethod
    def empty(cls, *, complete: bool = True, error: str | None = None) -> StreamCaptureResult:
        normalized_error = error or None
        return cls(
            sha256=_EMPTY_SHA256,
            byte_count=0,
            line_count=0,
            char_count=0,
            head="",
            tail="",
            head_truncated=False,
            tail_truncated=False,
            complete=bool(complete and normalized_error is None),
            error=normalized_error,
        )

    def output_fields(self, stream: str) -> dict[str, Any]:
        """Return the flat evidence keys for ``stdout`` or ``stderr``."""

        return {
            f"{stream}_sha256": self.sha256,
            f"{stream}_bytes": self.byte_count,
            f"{stream}_lines": self.line_count,
            f"{stream}_tail": self.tail,
            f"{stream}_tail_truncated": self.tail_truncated,
            f"{stream}_head": self.head,
            f"{stream}_head_truncated": self.head_truncated,
        }


class StreamCapture:
    """Incrementally hash, count, decode, and bound one byte stream.

    ``update`` accepts arbitrary byte chunks.  ``finish`` flushes the
    incremental UTF-8 decoder exactly once and returns an immutable result.
    """

    def __init__(
        self,
        *,
        head_limit: int = DEFAULT_HEAD_LIMIT,
        tail_limit: int = DEFAULT_TAIL_LIMIT,
    ) -> None:
        if head_limit < 0 or tail_limit < 0:
            raise ValueError("capture limits must be non-negative")
        self.head_limit = head_limit
        self.tail_limit = tail_limit
        self._lock = threading.Lock()
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._digest = hashlib.sha256()
        self._byte_count = 0
        self._char_count = 0
        self._line_boundary_count = 0
        self._last_char = ""
        self._pending_carriage_return = False
        self._head_parts: list[str] = []
        self._head_chars = 0
        self._tail = ""
        self._finished = False
        self._result: StreamCaptureResult | None = None

    def update(self, block: bytes) -> None:
        """Consume one byte chunk without retaining it."""

        if not isinstance(block, bytes):
            block = bytes(block)
        with self._lock:
            if self._finished:
                raise RuntimeError("stream capture is already finished")
            if not block:
                return
            self._digest.update(block)
            self._byte_count += len(block)
            self._consume_text(self._decoder.decode(block, final=False))

    def finish(
        self,
        *,
        complete: bool = True,
        error: str | None = None,
    ) -> StreamCaptureResult:
        """Flush decoding and freeze the result.

        A second ``finish`` call is idempotent and returns the frozen result.
        """

        with self._lock:
            if self._finished and self._result is not None:
                return self._result
            normalized_error = error or None
            try:
                self._consume_text(self._decoder.decode(b"", final=True))
            except Exception as exc:  # pragma: no cover - errors='replace' should not raise
                normalized_error = normalized_error or f"{type(exc).__name__}: {exc}"
                complete = False
            self._finished = True
            line_count = self._line_boundary_count
            if self._char_count and self._last_char not in _LINE_BREAKS:
                line_count += 1
            self._result = StreamCaptureResult(
                sha256=self._digest.hexdigest(),
                byte_count=self._byte_count,
                line_count=line_count,
                char_count=self._char_count,
                head="".join(self._head_parts),
                tail=self._tail,
                head_truncated=self._char_count > self.head_limit,
                tail_truncated=self._char_count > self.tail_limit,
                complete=bool(complete and normalized_error is None),
                error=normalized_error,
            )
            return self._result

    def _consume_text(self, text: str) -> None:
        if not text:
            return
        self._char_count += len(text)
        if self._head_chars < self.head_limit:
            remaining = self.head_limit - self._head_chars
            piece = text[:remaining]
            if piece:
                self._head_parts.append(piece)
                self._head_chars += len(piece)
        if self.tail_limit:
            if len(text) >= self.tail_limit:
                self._tail = text[-self.tail_limit :]
            else:
                self._tail = (self._tail + text)[-self.tail_limit :]
        self._line_boundary_count += self._count_new_boundaries(text)
        self._pending_carriage_return = text.endswith("\r")
        self._last_char = text[-1]

    def _count_new_boundaries(self, text: str) -> int:
        # Every CR and LF is a boundary except the LF in a CRLF pair.  The CR
        # that ends the previous chunk was already counted, so a leading LF
        # here only subtracts its pair without adding a boundary.
        crlf_pairs = text.count("\r\n")
        if self._pending_carriage_return and text.startswith("\n"):
            crlf_pairs += 1
        boundaries = text.count("\r") + text.count("\n") - crlf_pairs
        if _SPECIAL_LINE_BREAKS.search(text):
            boundaries += sum(1 for _ in _SPECIAL_LINE_BREAKS.finditer(text))
        return boundaries


__all__ = [
    "CAPTURE_VERSION",
    "DEFAULT_HEAD_LIMIT",
    "DEFAULT_TAIL_LIMIT",
    "READ_SIZE",
    "StreamCapture",
    "StreamCaptureResult",
]
