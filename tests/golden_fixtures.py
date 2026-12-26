"""Deterministic fixtures for the Golden Digest oracle (GD-01 .. GD-07).

The module is shared by two physically separate entry points:

* ``spechelix-baseline/scripts/generate_golden_digest.py`` runs it with the
  isolated v0.4.0 implementation to write ``tests/golden/golden_digest_oracle.json``;
* ``tests/test_golden_digest.py`` runs it with the candidate implementation and
  compares the actual outputs with the reviewed oracle file.

No function in this module writes the oracle.  Every fixture uses fixed bytes,
an explicit temporary root outside the product repository, fixed Git identity
and configuration, and relative link targets so the result is reproducible.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GOLDEN_CHANGE_ID = "golden-change"

# ---------------------------------------------------------------------------
# Fixed bytes for the evidence-binding change (GD-05, GD-06)

CONSTITUTION_BYTES = (
    b"# Constitution\n\n"
    b"Golden digest fixture constitution. Fixed bytes, no timestamps.\n"
)
PROPOSAL_BYTES = (
    b"# Proposal: golden-change\n\n"
    b"## Why\n\nFreeze the v0.4.0 evidence binding before any optimisation.\n\n"
    b"## What Changes\n\nAdd executable golden fixtures only.\n"
)
DESIGN_BYTES = (
    b"# Design: golden-change\n\n"
    b"## Approach\n\nCharacterise the current implementation; change no production behaviour.\n"
)
GATES_BYTES = (
    json.dumps(
        {
            "schema_version": 2,
            "gates": [
                {
                    "id": "tests",
                    "command": "python -m pytest -q",
                    "acceptance": ["AC-001.1"],
                    "report": {
                        "format": "spechelix-json",
                        "path": "evidence/reports/tests.json",
                    },
                }
            ],
        },
        indent=2,
    )
    + "\n"
).encode("utf-8")
TASKS_BYTES = (
    b"# Tasks: golden-change\n\n"
    b"- [ ] T001 Freeze the v0.4.0 digest in executable golden tests.\n"
)
SPEC_BYTES = (
    b"# Delta Spec: core\n\n"
    b"## ADDED Requirements\n\n"
    b"### FR-001 Frozen golden digest\n\n"
    b"The fixture MUST keep the v0.4.0 binding digest unchanged.\n\n"
    b"#### AC-001.1 Frozen digest matches the oracle\n\n"
    b"- **Given** the fixed golden fixture\n"
    b"- **When** the fingerprint is computed\n"
    b"- **Then** the digest equals the checked-in oracle value\n"
)
SPEC_EXTRA_BYTES = b"# Golden fixture extra spec\n\nA second file under specs/ to cover rglob ordering.\n"
BASELINE_SPEC_BYTES = b"# Canonical Spec: core\n\nBaseline snapshot fixture. Fixed bytes.\n"
BASELINE_EXTRA_BYTES = b"# Baseline snapshot extra\n\nSecond baseline file.\n"


@dataclass(frozen=True, slots=True)
class ChangeFixture:
    """The change directory and manifest kwargs passed to compute_fingerprint."""

    change_dir: Path
    manifest: dict[str, Any]


def _write(root: Path, rel: str, data: bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _append(path: Path, extra: bytes) -> None:
    path.write_bytes(path.read_bytes() + extra)


def golden_manifest() -> dict[str, Any]:
    """Manifest fields passed to ChangeManifest(**manifest)."""

    return {
        "id": GOLDEN_CHANGE_ID,
        "title": "Golden digest fixture change",
        "track": "standard",
        "author": "Golden Author",
        "created_at": "2026-01-01T00:00:00Z",
        "baseline": {"core": "0" * 64, "zzz": None},
        "history": [],
        "schema_version": 1,
    }


def write_binding_change(root: Path) -> ChangeFixture:
    """Create .spechelix plus a valid-shaped change used only for its bytes."""

    _write(root, ".spechelix/constitution.md", CONSTITUTION_BYTES)
    change_dir = root / ".spechelix" / "changes" / GOLDEN_CHANGE_ID
    _write(change_dir, "proposal.md", PROPOSAL_BYTES)
    _write(change_dir, "design.md", DESIGN_BYTES)
    _write(change_dir, "gates.json", GATES_BYTES)
    _write(change_dir, "tasks.md", TASKS_BYTES)
    _write(change_dir, "specs/core/spec.md", SPEC_BYTES)
    _write(change_dir, "specs/core/nested/extra.md", SPEC_EXTRA_BYTES)
    _write(change_dir, "baseline/core/spec.md", BASELINE_SPEC_BYTES)
    _write(change_dir, "baseline/core/notes/extra.md", BASELINE_EXTRA_BYTES)
    return ChangeFixture(change_dir=change_dir, manifest=golden_manifest())


# ---------------------------------------------------------------------------
# Git helpers


def _git_env() -> dict[str, str]:
    # Drop every inherited GIT_* variable (GIT_INDEX_FILE, GIT_CONFIG_COUNT
    # and its numbered KEY/VALUE pairs, ...) before pinning our own values.
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_AUTHOR_NAME"] = "SpecHelix Golden"
    env["GIT_AUTHOR_EMAIL"] = "golden@example.invalid"
    env["GIT_COMMITTER_NAME"] = "SpecHelix Golden"
    env["GIT_COMMITTER_EMAIL"] = "golden@example.invalid"
    env["GIT_AUTHOR_DATE"] = "2026-01-01T00:00:00+00:00"
    env["GIT_COMMITTER_DATE"] = "2026-01-01T00:00:00+00:00"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["LC_ALL"] = "C"
    return env


def _git(root: Path, *args: str) -> bytes:
    command = [
        "git",
        "-c",
        "core.autocrlf=false",
        "-c",
        "core.filemode=false",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.quotePath=false",
        "-c",
        "core.symlinks=true",
        "-C",
        str(root),
        *args,
    ]
    proc = subprocess.run(command, capture_output=True, env=_git_env(), check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed ({proc.returncode}): "
            f"{proc.stderr.decode('utf-8', 'replace')}"
        )
    return proc.stdout


def init_git(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    # Persist the isolated settings in the repo-local config so the product's
    # own Git subprocesses (which never receive _git_env()) see the same values.
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "core.filemode", "false")
    _git(root, "config", "core.symlinks", "true")
    _git(root, "config", "commit.gpgsign", "false")
    empty_excludes = root / ".git" / "golden-empty-excludes"
    empty_excludes.write_bytes(b"")
    _git(root, "config", "core.excludesFile", str(empty_excludes))
    empty_attributes = root / ".git" / "golden-empty-attributes"
    empty_attributes.write_bytes(b"")
    _git(root, "config", "core.attributesFile", str(empty_attributes))


@contextlib.contextmanager
def isolated_git_environment():
    """Pin the variables that could make the product's git calls non-hermetic."""

    previous = {name: value for name, value in os.environ.items() if name.startswith("GIT_")}
    for name in previous:
        del os.environ[name]
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    os.environ["GIT_CONFIG_SYSTEM"] = os.devnull
    try:
        yield
    finally:
        for name in [name for name in os.environ if name.startswith("GIT_")]:
            del os.environ[name]
        os.environ.update(previous)


def git_add_commit(root: Path, message: str, *, allow_empty: bool = False) -> None:
    _git(root, "add", "-A")
    extra = ["--allow-empty"] if allow_empty else []
    _git(root, "commit", "-q", "-m", message, *extra)


# ---------------------------------------------------------------------------
# Summaries (computed with whichever ``spechelix`` is importable)


def _entries(root: Path, paths: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for rel in paths:
        path = root / rel
        if path.is_symlink():
            target = os.readlink(path)
            digest = hashlib.sha256(b"symlink\0" + target.encode("utf-8", "surrogateescape")).hexdigest()
            entries.append({"path": rel, "kind": "symlink", "link_target": target, "sha256": digest})
        elif path.is_file():
            entries.append(
                {"path": rel, "kind": "file", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            )
    return entries


def summarize(root: Path, change: ChangeFixture | None) -> dict[str, Any]:
    """Return the observable fingerprint output for *root* / *change*."""

    from spechelix.fingerprint import compute_fingerprint, list_source_files
    from spechelix.models import ChangeManifest

    paths = list_source_files(root)
    result: dict[str, Any] = {
        "paths": paths,
        "file_count": len(paths),
        "entries": _entries(root, paths),
    }
    if change is not None:
        fp = compute_fingerprint(root, change.change_dir, ChangeManifest(**change.manifest))
        if fp.file_count != len(paths):
            raise AssertionError("compute_fingerprint.file_count disagrees with list_source_files")
        result["code_digest"] = fp.code_digest
        result["evidence_binding_digest"] = fp.digest
    return result


# ---------------------------------------------------------------------------
# GD-01: non-Git fallback, sorting, exclusions, dotfiles


def run_gd01(root: Path) -> list[tuple[str, dict[str, Any]]]:
    files = {
        "b.py": b"print('b')\n",
        "a/z.py": b"print('z')\n",
        "A.txt": b"alpha\n",
        ".hidden": b"hidden\n",
        "space name.txt": b"space\n",
        "sub/keep.py": b"print('keep')\n",
        "deep/nested/leaf.txt": b"leaf\n",
        "dist/x.py": b"excluded directory\n",
        "__pycache__/m.pyc": b"excluded cache dir\n",
        "venv/v.py": b"excluded venv\n",
        "x.pyc": b"excluded suffix\n",
        "UPPER.PYC": b"excluded suffix (case-insensitive)\n",
        "sub/node_modules/n.js": b"excluded node_modules\n",
        "sub/__pycache__/deep.py": b"excluded nested cache\n",
    }
    for rel, data in files.items():
        _write(root, rel, data)
    change = write_binding_change(root)
    return [("base", summarize(root, change))]


def run_gd01_nested(root: Path) -> list[tuple[str, dict[str, Any]]]:
    """A directory inside a Git repo but not at its top level uses the walk."""

    repo = root / "git-parent"
    init_git(repo)
    _write(repo, "outer.py", b"print('outer')\n")
    git_add_commit(repo, "outer baseline")

    nested = repo / "nested"
    for rel, data in {
        "keep.py": b"print('nested keep')\n",
        ".dot": b"dot\n",
        "dist/x.py": b"nested excluded\n",
    }.items():
        _write(nested, rel, data)
    change = write_binding_change(nested)
    return [("nested_non_top_level", summarize(nested, change))]


# ---------------------------------------------------------------------------
# GD-02: Git top-level tracked / untracked / ignored / nested ignore


def run_gd02(root: Path) -> list[tuple[str, dict[str, Any]]]:
    init_git(root)
    for rel, data in {
        "README.md": b"# Golden Git fixture\n",
        "src/app.py": b"tracked v1\n",
        "src/util.py": b"util\n",
        "docs/guide.md": b"guide\n",
        "deleted.txt": b"deleted after the initial commit\n",
        "nested/notes.txt": b"nested notes\n",
        "tracked_then_ignored.log": b"tracked log v1\n",
    }.items():
        _write(root, rel, data)
    git_add_commit(root, "initial golden fixture commit")

    # Post-commit state: tracked-modified, deleted tracked, untracked and
    # ignored files, plus nested ignore rules.
    _write(root, "src/app.py", b"tracked v2\n")
    (root / "deleted.txt").unlink()
    _write(root, "new.py", b"new\n")
    _write(root, ".gitignore", b"*.log\nignored_dir/\n*.tmp\n")
    _write(root, "debug.log", b"log one\n")
    _write(root, "ignored_dir/inside.py", b"ignored directory\n")
    _write(root, "nested/.gitignore", b"*.secret\n")
    _write(root, "nested/a.secret", b"secret\n")
    _write(root, "nested/b.txt", b"nested untracked\n")
    _write(root, "nested/keep.tmp", b"nested tmp\n")
    change = write_binding_change(root)

    steps: list[tuple[str, dict[str, Any]]] = [("base", summarize(root, change))]

    # An ignored untracked file changes: neither the source set nor the digest moves.
    _write(root, "debug.log", b"log two changed\n")
    steps.append(("ignored_untracked_changed", summarize(root, change)))

    # An untracked non-ignored file changes: the digest moves.
    _write(root, "new.py", b"newer content\n")
    steps.append(("untracked_changed", summarize(root, change)))

    # A tracked file that also matches .gitignore stays included (Git --cached).
    _write(root, "tracked_then_ignored.log", b"tracked log changed\n")
    steps.append(("tracked_ignored_changed", summarize(root, change)))

    return steps


# ---------------------------------------------------------------------------
# GD-03: editing .gitignore moves one untracked path in and out of the set


def run_gd03(root: Path) -> list[tuple[str, dict[str, Any]]]:
    init_git(root)
    _write(root, "keep.py", b"print('keep')\n")
    _write(root, "note.tmp", b"note before ignore\n")
    _git(root, "add", "--", "keep.py")
    _git(root, "commit", "-q", "-m", "track only keep.py")
    change = write_binding_change(root)

    steps: list[tuple[str, dict[str, Any]]] = [("before_ignore", summarize(root, change))]

    _write(root, ".gitignore", b"*.tmp\n")
    steps.append(("after_ignore", summarize(root, change)))

    (root / ".gitignore").unlink()
    steps.append(("ignore_removed", summarize(root, change)))

    _write(root, ".gitignore", b"*.tmp\n")
    _git(root, "add", "--", ".gitignore")
    _git(root, "commit", "-q", "-m", "track the ignore rule")
    steps.append(("tracked_ignore_rule", summarize(root, change)))

    return steps


# ---------------------------------------------------------------------------
# GD-04: symbolic links (requires a host that can create symlinks)


class SymlinkUnavailable(RuntimeError):
    """Raised when the host cannot create real symbolic links."""


def _symlink(link: Path, target: str) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, link)


def symlink_unavailability(directory: Path) -> str | None:
    """Return a reason only for a confirmed platform permission limitation.

    Other errors are re-raised: they must not silently become a skip.
    """

    directory.mkdir(parents=True, exist_ok=True)
    probe = directory / ".symlink-probe"
    target = directory / ".symlink-target"
    target.write_bytes(b"x")  # a write error here must not become a symlink skip
    try:
        try:
            os.symlink(target.name, probe)
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            if os.name == "nt" and winerror == 1314:
                return (
                    "Windows host cannot create symbolic links "
                    "(WinError 1314: missing SeCreateSymbolicLinkPrivilege)"
                )
            if os.name != "nt" and exc.errno in (errno.EPERM, errno.EACCES):
                return f"POSIX host cannot create symbolic links ({exc})"
            raise
        if not probe.is_symlink():
            raise RuntimeError("os.symlink returned without creating a symbolic link")
        return None
    finally:
        for path in (probe, target):
            with contextlib.suppress(OSError):
                path.unlink()


def can_create_symlinks(directory: Path) -> bool:
    """True when a real symlink can actually be created under *directory*."""

    return symlink_unavailability(directory) is None


def run_gd04(root: Path) -> list[tuple[str, dict[str, Any]]]:
    """Non-Git symlink semantics (valid, broken, directory, outside target)."""

    unavailable = symlink_unavailability(root)
    if unavailable is not None:
        raise SymlinkUnavailable(unavailable)

    _write(root, "target.txt", b"target v1\n")
    _write(root, "target2.txt", b"target two\n")
    _write(root, "real_dir/inner.txt", b"inner\n")
    _write(root, "dist/out.txt", b"out v1\n")
    _symlink(root / "link_valid", "target.txt")
    _symlink(root / "broken_link", "missing.txt")
    _symlink(root / "dir_link", "real_dir")
    _symlink(root / "link_outside", "dist/out.txt")
    change = write_binding_change(root)

    steps: list[tuple[str, dict[str, Any]]] = [("base", summarize(root, change))]

    # Change only the link text of a valid file symlink.
    (root / "link_valid").unlink()
    _symlink(root / "link_valid", "target2.txt")
    steps.append(("link_text_changed", summarize(root, change)))

    # The current link target (target2.txt) is itself in the source set: its
    # content still counts even though the link hashes only the target text.
    _write(root, "target2.txt", b"target two changed\n")
    steps.append(("in_set_target_changed", summarize(root, change)))

    # A target outside the source set (dist/ is excluded) changes nothing.
    _write(root, "dist/out.txt", b"out v2 changed\n")
    steps.append(("outside_set_target_changed", summarize(root, change)))

    return steps


def run_gd04_git(root: Path) -> list[tuple[str, dict[str, Any]]]:
    """Git includes a directory symlink as a symlink entry; non-Git does not."""

    unavailable = symlink_unavailability(root)
    if unavailable is not None:
        raise SymlinkUnavailable(unavailable)

    init_git(root)
    _write(root, "target.txt", b"target v1\n")
    _write(root, "target2.txt", b"target two\n")
    _write(root, "real_dir/inner.txt", b"inner\n")
    _symlink(root / "link_valid", "target.txt")
    _symlink(root / "broken_link", "missing.txt")
    _symlink(root / "dir_link", "real_dir")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "git symlink fixture")
    # Ignored outside-of-set target, created after the commit.
    _write(root, ".gitignore", b"ignored_out/\n")
    _write(root, "ignored_out/out.txt", b"out v1\n")
    _symlink(root / "link_outside", "ignored_out/out.txt")
    change = write_binding_change(root)

    steps: list[tuple[str, dict[str, Any]]] = [("base", summarize(root, change))]
    _write(root, "ignored_out/out.txt", b"out v2 changed\n")
    steps.append(("outside_set_target_changed", summarize(root, change)))
    _write(root, "target.txt", b"target v2 changed\n")
    steps.append(("in_set_target_changed", summarize(root, change)))
    return steps


# ---------------------------------------------------------------------------
# GD-05: one binding input changes at a time


GD05_VARIANTS = (
    "base",
    "constitution",
    "proposal",
    "design",
    "gates",
    "specs",
    "baseline_snapshot",
    "baseline_map",
    "track",
)


def run_gd05(root: Path) -> list[tuple[str, dict[str, Any]]]:
    steps: list[tuple[str, dict[str, Any]]] = []
    for variant in GD05_VARIANTS:
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        _write(root, "app.py", b"print('golden app')\n")
        change = write_binding_change(root)
        manifest = dict(change.manifest)
        change_dir = change.change_dir

        if variant == "constitution":
            _append(root / ".spechelix" / "constitution.md", b"\nConstitution variant line.\n")
        elif variant == "proposal":
            _append(change_dir / "proposal.md", b"\nProposal variant line.\n")
        elif variant == "design":
            _append(change_dir / "design.md", b"\nDesign variant line.\n")
        elif variant == "gates":
            _append(change_dir / "gates.json", b"\n")
        elif variant == "specs":
            _append(change_dir / "specs" / "core" / "spec.md", b"\nSpec variant line.\n")
        elif variant == "baseline_snapshot":
            _append(change_dir / "baseline" / "core" / "spec.md", b"\nBaseline variant.\n")
        elif variant == "baseline_map":
            updated = dict(manifest["baseline"])
            updated["core"] = "f" * 64
            manifest["baseline"] = updated
        elif variant == "track":
            manifest["track"] = "deep"

        change = ChangeFixture(change_dir=change_dir, manifest=manifest)
        steps.append((variant, summarize(root, change)))
    return steps


# ---------------------------------------------------------------------------
# GD-06: excluded inputs leave the binding digest unchanged


def _golden_review_record(fingerprint: str, findings: list[dict[str, str]] | None = None) -> bytes:
    """A structurally valid review record (findings live inside the record)."""

    record = {
        "schema_version": 1,
        "change_id": GOLDEN_CHANGE_ID,
        "reviewer": "Golden Reviewer",
        "mode": "independent",
        "verdict": "pass",
        "notes": "Golden fixture review record; only its presence affects the assessment.",
        "recorded_at": "2026-01-01T00:00:00.000000Z",
        "fingerprint": fingerprint,
        "git": {"is_repo": False, "head": None, "branch": None, "dirty": None, "changed_files": []},
        "findings": findings or [],
        "resolves": [],
    }
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")


def run_gd06(root: Path) -> list[tuple[str, dict[str, Any]]]:
    steps: list[tuple[str, dict[str, Any]]] = []
    for variant in (
        "base",
        "tasks_checked",
        "tasks_text",
        "review_record",
        "gate_evidence",
        "findings",
    ):
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        _write(root, "app.py", b"print('golden app')\n")
        change = write_binding_change(root)
        change_dir = change.change_dir

        if variant == "tasks_checked":
            text = (change_dir / "tasks.md").read_text(encoding="utf-8").replace("- [ ]", "- [x]")
            (change_dir / "tasks.md").write_text(text, encoding="utf-8")
        elif variant == "tasks_text":
            _append(change_dir / "tasks.md", b"- [ ] T002 Another task written later.\n")
        elif variant == "review_record":
            digest = summarize(root, change)["evidence_binding_digest"]
            _write(
                change_dir,
                "evidence/reviews/golden-review.json",
                _golden_review_record(digest),
            )
        elif variant == "gate_evidence":
            _write(change_dir, "evidence/gates/tests/run.json", b'{"passed": true}\n')
        elif variant == "findings":
            digest = summarize(root, change)["evidence_binding_digest"]
            _write(
                change_dir,
                "evidence/reviews/golden-review.json",
                _golden_review_record(
                    digest,
                    [{"id": "F1", "severity": "minor", "summary": "A minor golden fixture finding."}],
                ),
            )

        steps.append((variant, summarize(root, change)))
    return steps


def run_gd06_git(root: Path) -> list[tuple[str, dict[str, Any]]]:
    init_git(root)
    _write(root, "app.py", b"print('golden app')\n")
    change = write_binding_change(root)
    git_add_commit(root, "initial binding change")
    steps: list[tuple[str, dict[str, Any]]] = [("base", summarize(root, change))]
    _git(root, "commit", "-q", "--allow-empty", "-m", "empty commit changes HEAD only")
    steps.append(("head_changed", summarize(root, change)))
    _git(root, "branch", "-m", "golden-other-branch")
    steps.append(("branch_changed", summarize(root, change)))
    return steps


# ---------------------------------------------------------------------------
# GD-07: source content and path changes vs metadata-only changes


def run_gd07(root: Path) -> list[tuple[str, dict[str, Any]]]:
    _write(root, "a.txt", b"aaaa\n")
    _write(root, "b.txt", b"bbbb\n")
    _write(root, "dir/c.py", b"print('c')\n")
    change = write_binding_change(root)
    steps: list[tuple[str, dict[str, Any]]] = [("base", summarize(root, change))]

    # Same-size rewrite plus mtime restored: content hashing must still see it.
    a = root / "a.txt"
    a_stat = os.stat(a)
    _write(root, "a.txt", b"zzzz\n")
    os.utime(a, ns=(a_stat.st_atime_ns, a_stat.st_mtime_ns))
    steps.append(("same_size_rewrite_restore_mtime", summarize(root, change)))

    # mtime-only change (no content change).
    os.utime(a, ns=(a_stat.st_atime_ns + 2_000_000_000, a_stat.st_mtime_ns + 2_000_000_000))
    steps.append(("mtime_only", summarize(root, change)))

    # Add, delete, move, rename, duplicate content at a new path.
    _write(root, "extra.txt", b"extra\n")
    steps.append(("add_file", summarize(root, change)))
    (root / "b.txt").unlink()
    steps.append(("delete_file", summarize(root, change)))
    (root / "moved").mkdir()
    os.replace(root / "dir" / "c.py", root / "moved" / "c.py")
    steps.append(("move_file", summarize(root, change)))
    os.replace(root / "moved" / "c.py", root / "moved" / "c_renamed.py")
    steps.append(("rename_file", summarize(root, change)))
    shutil.copyfile(root / "a.txt", root / "copy_of_a.txt")
    steps.append(("same_content_new_path", summarize(root, change)))

    # Permission-only change must really change a permission bit.
    a_path = root / "a.txt"
    before_mode = stat.S_IMODE(a_path.stat().st_mode)
    try:
        if os.name == "nt":
            os.chmod(a_path, 0o444)  # clears the write bit on Windows
        else:
            os.chmod(a_path, 0o755)  # adds the execute bit on POSIX
        after_mode = stat.S_IMODE(a_path.stat().st_mode)
        if after_mode == before_mode:
            raise AssertionError(
                f"permission_only step did not change the mode: before={oct(before_mode)} "
                f"after={oct(after_mode)}"
            )
        steps.append(("permission_only", summarize(root, change)))
    finally:
        os.chmod(a_path, before_mode)
    if stat.S_IMODE(a_path.stat().st_mode) != before_mode:
        raise AssertionError("permission_only step did not restore the original mode")

    return steps


# ---------------------------------------------------------------------------
# Dispatcher used by both the generator and the test


_CASES = {
    "GD-01": run_gd01,
    "GD-01N": run_gd01_nested,
    "GD-02": run_gd02,
    "GD-03": run_gd03,
    "GD-04": run_gd04,
    "GD-04G": run_gd04_git,
    "GD-05": run_gd05,
    "GD-06": run_gd06,
    "GD-06G": run_gd06_git,
    "GD-07": run_gd07,
}

CASE_IDS: tuple[str, ...] = tuple(_CASES)


def run_case(case_id: str, root: Path) -> list[tuple[str, dict[str, Any]]]:
    """Prepare *root* for *case_id* and return [(step_id, summary), ...]."""

    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    with isolated_git_environment():
        return _CASES[case_id](root)
