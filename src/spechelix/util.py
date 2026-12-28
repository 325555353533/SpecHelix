"""Small, dependency-free helpers shared across the engine."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import HelixError

CHANGE_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
GATE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
TASK_ID_RE = re.compile(r"^T\d{2,}$")


def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp with second precision and a Z suffix."""

    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 128), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: Path, text: str) -> None:
    """Write UTF-8 text via a same-directory temp file and os.replace.

    On failure the original file is left untouched and the temp file is removed.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes atomically via a same-directory temp file and os.replace."""

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def read_text(path: Path, default: str | None = None) -> str | None:
    if not path.is_file():
        return default
    return path.read_text(encoding="utf-8")


def read_json(path: Path, *, what: str | None = None) -> Any:
    label = what or str(path)
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise HelixError(f"Missing {label}: {path}") from exc
    except json.JSONDecodeError as exc:
        raise HelixError(f"Invalid JSON in {label} ({path}): {exc}") from exc


def write_json(path: Path, value: Any) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


def strip_html_comments(text: str) -> list[str]:
    """Remove HTML comments while keeping one output line per input line.

    This lets templates carry commented examples without the deterministic
    parsers mistaking them for real requirements, tasks, or headings.
    """

    return ["".join(part for _, part in pieces) for pieces in iter_visible_line_parts(text)]


def iter_visible_line_parts(text: str) -> Iterator[list[tuple[int, str]]]:
    """Yield each line's non-comment fragments with their original column offsets."""

    in_comment = False
    for raw in text.splitlines():
        pieces: list[tuple[int, str]] = []
        cursor = 0
        while cursor < len(raw):
            if in_comment:
                end = raw.find("-->", cursor)
                if end == -1:
                    cursor = len(raw)
                else:
                    cursor = end + 3
                    in_comment = False
            else:
                start = raw.find("<!--", cursor)
                if start == -1:
                    pieces.append((cursor, raw[cursor:]))
                    cursor = len(raw)
                else:
                    pieces.append((cursor, raw[cursor:start]))
                    cursor = start + 4
                    in_comment = True
        yield pieces


def validate_change_id(value: str) -> str:
    if not isinstance(value, str) or not CHANGE_ID_RE.match(value) or len(value) > 64:
        raise HelixError(
            "Change id must be lowercase kebab-case, start with a letter, and be at most 64 characters."
        )
    return value


def validate_capability(value: str) -> str:
    if not isinstance(value, str) or not CAPABILITY_RE.match(value) or len(value) > 48:
        raise HelixError(
            "Capability must be lowercase kebab-case, start with a letter, and be at most 48 characters."
        )
    return value


def validate_gate_id(value: str) -> str:
    if not isinstance(value, str) or not GATE_ID_RE.match(value) or ".." in value:
        raise HelixError("Gate id must match [A-Za-z][A-Za-z0-9_.-]{0,63} and must not contain '..'.")
    return value


def validate_track(value: str) -> str:
    if value not in {"light", "standard", "deep"}:
        raise HelixError("Track must be one of: light, standard, deep.")
    return value


def find_project_root(start: Path) -> Path | None:
    """Walk upward from *start* looking for a SpecHelix workspace."""

    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".spechelix" / "config.json").is_file():
            return candidate
    return None


def detect_author(root: Path) -> str:
    """Pick a stable author label without requiring git configuration."""

    import subprocess

    try:
        result = subprocess.run(
            ["git", "config", "user.name"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        name = result.stdout.strip()
        if result.returncode == 0 and name:
            return name[:80]
    except (OSError, subprocess.SubprocessError):
        pass
    return (os.environ.get("USER") or os.environ.get("USERNAME") or "unknown")[:80]
