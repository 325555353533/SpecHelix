"""Branch-focused edge tests for the fingerprint diagnostics/error paths."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest

import spechelix.fingerprint as fp
from spechelix.models import ChangeManifest


def test_git_category_other_branch() -> None:
    assert fp._git_category(["show", "--stat"]) == "other"
    assert fp._git_category(["status", "--short"]) == "status"


def test_run_git_and_is_git_repo_when_git_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fp.shutil, "which", lambda name: None)
    assert fp._run_git(Path("."), ["rev-parse", "--show-toplevel"]) is None
    assert fp._is_git_repo(Path(".")) is False


def test_run_git_os_error_is_tolerated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fp.shutil, "which", lambda name: "git")
    monkeypatch.setattr(fp.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("boom")))
    assert fp._run_git(Path("."), ["status"]) is None


def test_is_git_repo_handles_failed_empty_and_mismatched_probes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(fp.shutil, "which", lambda name: "git")

    monkeypatch.setattr(fp, "_run_git", lambda *a, **k: None)
    assert fp._is_git_repo(tmp_path) is False

    monkeypatch.setattr(
        fp,
        "_run_git",
        lambda *a, **k: subprocess.CompletedProcess([], 1, b"", b""),
    )
    assert fp._is_git_repo(tmp_path) is False

    monkeypatch.setattr(
        fp,
        "_run_git",
        lambda *a, **k: subprocess.CompletedProcess([], 0, b"   \n", b""),
    )
    assert fp._is_git_repo(tmp_path) is False

    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setattr(
        fp,
        "_run_git",
        lambda *a, **k: subprocess.CompletedProcess([], 0, str(other).encode() + b"\n", b""),
    )
    assert fp._is_git_repo(tmp_path) is False


def test_list_source_files_skips_git_and_spechelix_paths_from_git_listing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "real.py").write_bytes(b"print('real')\n")
    monkeypatch.setattr(fp, "_is_git_repo", lambda root: True)

    def fake_run_git(root, args, *, timeout=None):
        return subprocess.CompletedProcess(
            args,
            0,
            b".spechelix/constitution.md\0.git/config\0real.py\0",
            b"",
        )

    monkeypatch.setattr(fp, "_run_git", fake_run_git)
    assert fp.list_source_files(tmp_path) == ["real.py"]


def test_list_source_files_non_git_skips_a_vanished_filename(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "real.py").write_bytes(b"print('real')\n")
    monkeypatch.setattr(fp, "_is_git_repo", lambda root: False)

    def fake_walk(root, topdown=True, followlinks=False):
        yield str(tmp_path), [], ["ghost.txt", "real.py"]

    monkeypatch.setattr(fp.os, "walk", fake_walk)
    assert fp.list_source_files(tmp_path) == ["real.py"]


def test_hash_file_handles_symlink_metadata_and_missing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    link = tmp_path / "link"
    link.write_bytes(b"placeholder")
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == link)
    monkeypatch.setattr(fp.os, "readlink", lambda path: "target.txt")
    expected = hashlib.sha256(b"symlink\0target.txt").hexdigest()
    assert fp._hash_file_for_fingerprint(link) == expected

    missing = tmp_path / "gone.txt"
    assert fp._hash_file_for_fingerprint(missing) == hashlib.sha256(b"missing").hexdigest()


def test_git_snapshot_tolerates_failed_commands_and_parses_renames(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(fp.shutil, "which", lambda name: "git")

    def failed(root, args, *, timeout=None):
        if args[:2] == ["rev-parse", "--show-toplevel"]:
            return subprocess.CompletedProcess(args, 0, str(tmp_path).encode() + b"\n", b"")
        return subprocess.CompletedProcess(args, 1, b"", b"")

    monkeypatch.setattr(fp, "_run_git", failed)
    snapshot = fp.git_snapshot(tmp_path)
    assert snapshot["is_repo"] is True
    assert snapshot["head"] is None and snapshot["branch"] is None and snapshot["dirty"] is None

    def renamed(root, args, *, timeout=None):
        if args[:2] == ["rev-parse", "--show-toplevel"]:
            return subprocess.CompletedProcess(args, 0, str(tmp_path).encode() + b"\n", b"")
        if args == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args, 0, b"abc\n", b"")
        if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
            return subprocess.CompletedProcess(args, 0, b"main\n", b"")
        if args[:1] == ["status"]:
            return subprocess.CompletedProcess(args, 0, b"R  old\0new\0?? untracked.txt\0", b"")
        return subprocess.CompletedProcess(args, 1, b"", b"")

    monkeypatch.setattr(fp, "_run_git", renamed)
    snapshot = fp.git_snapshot(tmp_path)
    assert snapshot["head"] == "abc"
    assert snapshot["branch"] == "main"
    assert snapshot["dirty"] is True
    # The rename destination is consumed as the second record, not shown as a separate entry.
    assert snapshot["changed_files"] == ["R  old", "?? untracked.txt"]


def test_compute_fingerprint_without_specs_or_baseline_directories(tmp_path: Path) -> None:
    root = tmp_path / "minimal"
    cdir = root / ".spechelix" / "changes" / "minimal"
    cdir.mkdir(parents=True)
    manifest = ChangeManifest(
        id="minimal",
        title="Minimal",
        track="standard",
        author="Alice",
        created_at="2026-01-01T00:00:00Z",
    )
    result = fp.compute_fingerprint(root, cdir, manifest)
    assert result.file_count == 0
    assert result.digest and result.code_digest
    assert result.git["is_repo"] is False
