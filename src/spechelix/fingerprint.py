"""Deterministic workspace fingerprints used to bind evidence to current inputs.

Evidence from ``prove`` or ``review`` is valid only while the digest below is
unchanged. The digest covers the constitution, the change's proposal, design,
delta specs, gates, accepted baseline/snapshot, plus the project's source tree.
Task checkboxes are intentionally excluded so marking a task done does not
invalidate test evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import HelixError
from .models import ChangeManifest

FINGERPRINT_SCHEMA_VERSION = 2
POLICY_VERSION = 2

_EXCLUDED_DIRS = {
    ".git",
    ".spechelix",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "dist",
    "build",
    "coverage",
    "htmlcov",
    "target",
    ".next",
    ".nuxt",
    ".idea",
    ".vscode",
}
_EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
_GIT_TIMEOUT = 20


class SourceUnstableError(HelixError):
    """A source file vanished after enumeration; a shared snapshot must retry."""

    def __init__(self, message: str) -> None:
        super().__init__(message, exit_code=1)


@dataclass(slots=True)
class FingerprintDiagnostics:
    """Opt-in observations for one or more fingerprint computations.

    Only categories and counts are recorded -- never raw commands,
    environment variables or file contents.  Stage timings overlap (for
    example ``total`` contains every other stage) and must not be summed.
    """

    git_subprocess_count: int = 0
    git_subcommands: dict[str, int] = field(default_factory=dict)
    timings_ms: dict[str, float] = field(default_factory=dict)
    compute_calls: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "git_subprocess_count": self.git_subprocess_count,
            "git_subcommands": dict(sorted(self.git_subcommands.items())),
            "timings_ms": dict(sorted(self.timings_ms.items())),
            "compute_calls": self.compute_calls,
            "timings_note": "stage timings overlap and must not be added",
        }


_FINGERPRINT_DIAGNOSTICS: ContextVar[FingerprintDiagnostics | None] = ContextVar(
    "spechelix_fingerprint_diagnostics", default=None
)


@contextmanager
def fingerprint_diagnostics() -> Iterator[FingerprintDiagnostics]:
    """Collect fingerprint observations in *this* context only.

    The previous context value is restored in ``finally`` so nested contexts,
    exceptions and the next call never leak state into one another.
    """

    diagnostics = FingerprintDiagnostics()
    token = _FINGERPRINT_DIAGNOSTICS.set(diagnostics)
    try:
        yield diagnostics
    finally:
        _FINGERPRINT_DIAGNOSTICS.reset(token)


def fingerprint_diagnostics_active() -> bool:
    """Whether the current context has an active diagnostics collector."""

    return _FINGERPRINT_DIAGNOSTICS.get() is not None


def _add_timing(diagnostics: FingerprintDiagnostics | None, stage: str, started_ns: int) -> None:
    if diagnostics is None:
        return
    elapsed_ms = (time.perf_counter_ns() - started_ns) / 1_000_000
    diagnostics.timings_ms[stage] = diagnostics.timings_ms.get(stage, 0.0) + elapsed_ms


def record_diagnostic_timing(stage: str, started_ns: int) -> None:
    """Record one wall-clock stage in the active diagnostics context, if any."""

    _add_timing(_FINGERPRINT_DIAGNOSTICS.get(), stage, started_ns)


def _git_category(args: list[str]) -> str:
    if args[:2] == ["rev-parse", "--show-toplevel"]:
        return "top_level_probe"
    if args[:1] == ["ls-files"]:
        return "ls_files"
    if args == ["rev-parse", "HEAD"]:
        return "head"
    if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
        return "branch"
    if args[:1] == ["status"]:
        return "status"
    return "other"


@dataclass(frozen=True, slots=True)
class Fingerprint:
    digest: str
    code_digest: str
    file_count: int
    track: str
    git: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FINGERPRINT_SCHEMA_VERSION,
            "digest": self.digest,
            "code_digest": self.code_digest,
            "file_count": self.file_count,
            "track": self.track,
            "git": self.git,
        }


@dataclass(frozen=True, slots=True)
class GitContext:
    """Immutable snapshot of the Git audit metadata for one source collection."""

    is_repo: bool
    head: str | None = None
    branch: str | None = None
    dirty: bool | None = None
    changed_files: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_repo": self.is_repo,
            "head": self.head,
            "branch": self.branch,
            "dirty": self.dirty,
            "changed_files": list(self.changed_files),
        }


@dataclass(frozen=True, slots=True)
class SourceSnapshot:
    """One read-only source-tree collection shared by an operation."""

    root: Path
    paths: tuple[str, ...]
    code_digest: str
    file_count: int
    git_context: GitContext
    file_digests: tuple[str, ...] = ()
    file_ids: tuple[int, ...] = field(default=(), compare=False)
    collected_at: str = field(default="", compare=False)
    git_collected_at: str = field(default="", compare=False)


def source_digest_from_records(
    paths: tuple[str, ...] | list[str], file_digests: tuple[str, ...] | list[str]
) -> str:
    """Replay the v2 ``path + NUL + hex digest + NUL`` stream in path order."""

    digest = hashlib.sha256()
    for rel, file_digest in zip(paths, file_digests, strict=True):
        digest.update(rel.encode("utf-8", errors="surrogateescape"))
        digest.update(b"\0")
        digest.update(file_digest.encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _run_git(
    root: Path, args: list[str], *, timeout: int = _GIT_TIMEOUT, stdin: bytes | None = None
) -> subprocess.CompletedProcess[bytes] | None:
    git = shutil.which("git")
    if git is None:
        return None
    diagnostics = _FINGERPRINT_DIAGNOSTICS.get()
    if diagnostics is not None:
        category = _git_category(args)
        diagnostics.git_subprocess_count += 1
        diagnostics.git_subcommands[category] = diagnostics.git_subcommands.get(category, 0) + 1
    try:
        env = os.environ.copy()
        env["GIT_OPTIONAL_LOCKS"] = "0"
        return subprocess.run(
            [git, "-C", str(root), *args],
            input=stdin,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _is_git_repo(root: Path) -> bool:
    if shutil.which("git") is None:
        return False
    # Only use git enumeration when *root* is the repository top level. For a
    # nested workspace (including one ignored by a parent .gitignore) git's
    # ls-files view can be empty or filtered by the parent's rules, so the
    # deterministic filesystem walk is the correct fallback there.
    result = _run_git(root, ["rev-parse", "--show-toplevel"])
    if not result or result.returncode != 0:
        return False
    top = result.stdout.decode("utf-8", errors="surrogateescape").strip()
    if not top:
        return False
    try:
        return Path(top).resolve() == root.resolve()
    except OSError:
        return False


def list_source_files(root: Path) -> list[str]:
    """List source files relative to *root* as sorted POSIX paths.

    Git-aware when available: tracked + untracked non-ignored files. Falls back
    to a deterministic directory walk outside git. ``.spechelix`` and common
    build/VCS directories are always excluded.
    """

    diagnostics = _FINGERPRINT_DIAGNOSTICS.get()
    if diagnostics is None:
        return _list_source_files(root)
    started_ns = time.perf_counter_ns()
    try:
        return _list_source_files(root)
    finally:
        _add_timing(diagnostics, "enumerate", started_ns)


def _list_source_files(root: Path) -> list[str]:
    root = root.resolve()
    return _list_source_files_with_git(root, _is_git_repo(root))


def _list_source_files_with_git(root: Path, is_git_repo: bool) -> list[str]:
    """List source files relative to *root* for an already-probed git context."""

    root = root.resolve()
    paths: list[str] = []
    if is_git_repo:
        result = _run_git(root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"])
        if result is not None and result.returncode == 0:
            for raw in result.stdout.split(b"\0"):
                if not raw:
                    continue
                rel = raw.decode("utf-8", errors="surrogateescape").replace("\\", "/")
                if rel == ".spechelix" or rel.startswith(".spechelix/"):
                    continue
                if rel == ".git" or rel.startswith(".git/"):
                    continue
                absolute = root / rel
                if absolute.is_file() or absolute.is_symlink():
                    paths.append(rel)
            return sorted(set(paths))

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in _EXCLUDED_DIRS and not (Path(dirpath) / name).is_symlink()
        )
        for filename in filenames:
            absolute = Path(dirpath) / filename
            if absolute.suffix.lower() in _EXCLUDED_SUFFIXES:
                continue
            if not absolute.is_file() and not absolute.is_symlink():
                continue
            paths.append(absolute.relative_to(root).as_posix())
    return sorted(set(paths))


def _hash_file_for_fingerprint(path: Path) -> str:
    """Hash one source file (public compatibility: a missing path hashes as missing)."""

    try:
        return _hash_file_for_snapshot(path)
    except SourceUnstableError:
        return hashlib.sha256(b"missing").hexdigest()


def _hash_file_for_snapshot(path: Path) -> str:
    """Hash one source file, signalling FileNotFoundError after enumeration."""

    digest = hashlib.sha256()
    try:
        if path.is_symlink():
            digest.update(b"symlink\0")
            digest.update(os.readlink(path).encode("utf-8", errors="surrogateescape"))
            return digest.hexdigest()
        # Use a binary descriptor. Avoid extra buffered-stream setup for
        # small files and keep reading until EOF, including short reads.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        try:
            while chunk := os.read(fd, 128 * 1024):
                digest.update(chunk)
        finally:
            os.close(fd)
    except FileNotFoundError as exc:
        raise SourceUnstableError(f"source file vanished during collection: {path}") from exc
    return digest.hexdigest()


def _read_source_digests(
    root: Path, paths: Sequence[str], read: Callable[[Path], str]
) -> list[str]:
    """Read every byte in bounded batches. Concatenate in enumeration order."""
    if len(paths) < 512:
        return [read(root / name) for name in paths]

    workers = min(8, os.cpu_count() or 1)
    size = (len(paths) + workers - 1) // workers

    def batch(start: int) -> list[str]:
        return [read(root / name) for name in paths[start : start + size]]

    # At most eight futures, even for very large trees. Exceptions propagate
    # before a partial snapshot can reach either a check or a proof.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        groups = pool.map(batch, range(0, len(paths), size))
        return [digest for group in groups for digest in group]


def _hash_file_for_snapshot_with_id(path: Path) -> tuple[str, int]:
    """Hash one file and return its file id; symlinks are marked negative."""

    digest = hashlib.sha256()
    try:
        if path.is_symlink():
            digest.update(b"symlink\0")
            digest.update(os.readlink(path).encode("utf-8", errors="surrogateescape"))
            return digest.hexdigest(), -os.lstat(path).st_ino
        with path.open("rb") as handle:
            file_id = os.fstat(handle.fileno()).st_ino
            for chunk in iter(lambda: handle.read(1024 * 128), b""):
                digest.update(chunk)
    except FileNotFoundError as exc:
        raise SourceUnstableError(f"source file vanished during collection: {path}") from exc
    return digest.hexdigest(), file_id


def hash_source_tree(root: Path) -> tuple[str, int]:
    """Return ``(digest, file_count)`` for the current source tree."""

    root = root.resolve()
    digest = hashlib.sha256()
    files = list_source_files(root)
    diagnostics = _FINGERPRINT_DIAGNOSTICS.get()
    started_ns = time.perf_counter_ns() if diagnostics is not None else 0
    for rel in files:
        digest.update(rel.encode("utf-8", errors="surrogateescape"))
        digest.update(b"\0")
        digest.update(_hash_file_for_fingerprint(root / rel).encode("ascii"))
        digest.update(b"\0")
    _add_timing(diagnostics, "content_hash", started_ns)
    return digest.hexdigest(), len(files)


def _git_context(root: Path, is_repo: bool) -> GitContext:
    """Build the immutable Git audit context once the top-level probe is known."""

    if not is_repo:
        return GitContext(is_repo=False)
    head_value: str | None = None
    head = _run_git(root, ["rev-parse", "HEAD"])
    if head is not None and head.returncode == 0:
        head_value = head.stdout.decode("utf-8", errors="replace").strip() or None
    branch_value: str | None = None
    branch = _run_git(root, ["rev-parse", "--abbrev-ref", "HEAD"])
    if branch is not None and branch.returncode == 0:
        branch_value = branch.stdout.decode("utf-8", errors="replace").strip() or None
    dirty: bool | None = None
    changed: list[str] = []
    status = _run_git(root, ["status", "--porcelain=v1", "-z", "--untracked-files=all"])
    if status is not None and status.returncode == 0:
        entries = [part for part in status.stdout.split(b"\0") if part]
        index = 0
        while index < len(entries):
            entry = entries[index].decode("utf-8", errors="replace")
            index += 1
            if not entry:
                continue
            # Rename/copy entries are "XY old\0new\0" in porcelain -z.
            if len(entry) >= 3 and entry[2] in {" ", "\t"}:
                pass
            changed.append(entry)
            if len(entry) >= 3 and entry[0] in {"R", "C"}:
                index += 1
        changed = changed[:200]
        dirty = bool(changed)
    return GitContext(
        is_repo=True,
        head=head_value,
        branch=branch_value,
        dirty=dirty,
        changed_files=tuple(changed),
    )


def git_snapshot(root: Path) -> dict[str, Any]:
    """Best-effort git metadata for audit evidence; never required for correctness."""

    return _git_context(root, _is_git_repo(root)).to_dict()


def _file_sha(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect_source(
    root: Path,
    *,
    strict_unstable: bool = False,
    with_file_ids: bool = False,
    is_git_repo: bool | None = None,
) -> SourceSnapshot:
    """Collect the source tree once: paths, code digest and Git audit context.

    ``strict_unstable=True`` is used by the shared read scope: a file that
    vanishes after enumeration raises ``SourceUnstableError`` so the operation
    can discard and retry the whole snapshot.  The default keeps the old public
    rule where a missing file hashes as the literal ``missing``.
    """

    root = root.resolve()
    collected_at = datetime.now(UTC).isoformat()
    diagnostics = _FINGERPRINT_DIAGNOSTICS.get()
    enum_started_ns = time.perf_counter_ns() if diagnostics is not None else 0
    is_repo = _is_git_repo(root) if is_git_repo is None else bool(is_git_repo)
    paths = _list_source_files_with_git(root, is_repo)
    _add_timing(diagnostics, "enumerate", enum_started_ns)

    hash_started_ns = time.perf_counter_ns() if diagnostics is not None else 0
    hash_file = _hash_file_for_snapshot if strict_unstable else _hash_file_for_fingerprint
    file_digests: list[str] = []
    file_ids: list[int] = []
    if with_file_ids:
        for rel in paths:
            file_digest, file_id = _hash_file_for_snapshot_with_id(root / rel)
            file_digests.append(file_digest)
            file_ids.append(file_id)
    else:
        file_digests = _read_source_digests(root, paths, hash_file)
    digest = source_digest_from_records(paths, file_digests)
    _add_timing(diagnostics, "content_hash", hash_started_ns)

    git_started_ns = time.perf_counter_ns() if diagnostics is not None else 0
    git_context = _git_context(root, is_repo)
    _add_timing(diagnostics, "git_audit", git_started_ns)
    return SourceSnapshot(
        root=root,
        paths=tuple(paths),
        code_digest=digest,
        file_count=len(paths),
        git_context=git_context,
        file_digests=tuple(file_digests),
        file_ids=tuple(file_ids),
        collected_at=collected_at,
        git_collected_at=datetime.now(UTC).isoformat(),
    )


def bind_change(source: SourceSnapshot, change_dir: Path, manifest: ChangeManifest) -> Fingerprint:
    """Bind one change's freshly-read inputs to an already collected source tree."""

    change_dir = change_dir.resolve()
    diagnostics = _FINGERPRINT_DIAGNOSTICS.get()
    if diagnostics is not None:
        diagnostics.compute_calls += 1
    binding_started_ns = time.perf_counter_ns() if diagnostics is not None else 0
    root = source.root

    specs_dir = change_dir / "specs"
    spec_entries: list[dict[str, Any]] = []
    if specs_dir.is_dir():
        for file in sorted(path for path in specs_dir.rglob("*") if path.is_file()):
            rel = file.relative_to(change_dir).as_posix()
            spec_entries.append({"path": rel, "sha256": _file_sha(file)})

    baseline_entries: list[dict[str, Any]] = []
    baseline_dir = change_dir / "baseline"
    if baseline_dir.is_dir():
        for file in sorted(path for path in baseline_dir.rglob("*") if path.is_file()):
            rel = file.relative_to(change_dir).as_posix()
            baseline_entries.append({"path": rel, "sha256": _file_sha(file)})

    payload: dict[str, Any] = {
        "schema_version": FINGERPRINT_SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "track": manifest.track,
        "constitution_sha256": _file_sha(root / ".spechelix" / "constitution.md"),
        "proposal_sha256": _file_sha(change_dir / "proposal.md"),
        "design_sha256": _file_sha(change_dir / "design.md"),
        "gates_sha256": _file_sha(change_dir / "gates.json"),
        "specs": spec_entries,
        "baseline": dict(sorted(manifest.baseline.items())),
        "baseline_snapshots": baseline_entries,
        "code_digest": source.code_digest,
        "file_count": source.file_count,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    _add_timing(diagnostics, "binding", binding_started_ns)
    return Fingerprint(
        digest=digest,
        code_digest=source.code_digest,
        file_count=source.file_count,
        track=manifest.track,
        git=source.git_context.to_dict(),
    )


def compute_fingerprint(root: Path, change_dir: Path, manifest: ChangeManifest) -> Fingerprint:
    """Compute the freshness fingerprint for *change_dir* in *root*."""

    root = root.resolve()
    diagnostics = _FINGERPRINT_DIAGNOSTICS.get()
    total_started_ns = time.perf_counter_ns() if diagnostics is not None else 0
    source = collect_source(root)
    result = bind_change(source, change_dir, manifest)
    _add_timing(diagnostics, "total", total_started_ns)
    return result
