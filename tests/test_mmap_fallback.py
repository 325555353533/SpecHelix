"""Unflushed mapped writes can change both source bytes and Git's file selection."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import golden_fixtures as gf
import pytest
from conftest import cdir, make_verified

from spechelix.event_source import UsnJournalEventSource
from spechelix.fingerprint import compute_fingerprint, list_source_files
from spechelix.fingerprint_service import FingerprintService
from spechelix.service import SpecHelix

_WRITER = """
import mmap, sys
from pathlib import Path

with open(sys.argv[1], "r+b", buffering=0) as handle:
    with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_WRITE) as mapping:
        mapping[:4] = bytes.fromhex(sys.argv[2])
        Path(sys.argv[3]).touch()
        # No flush. The parent closes the pipe after checking the live mapping.
        sys.stdin.buffer.read()
"""


@contextmanager
def _mapped_write(target: Path, replacement: bytes, ready: Path) -> Iterator[None]:
    args = [sys.executable, "-B", "-c", _WRITER, str(target), replacement.hex(), str(ready)]
    with subprocess.Popen(args, stdin=subprocess.PIPE, cwd=ready.parent) as child:
        try:
            deadline = time.monotonic() + 30
            while not ready.exists():
                assert child.poll() is None, "mmap writer exited before signalling"
                assert time.monotonic() < deadline, "mmap writer did not signal"
                time.sleep(0.01)
            yield
            assert child.poll() is None, "mapping closed before the first check completed"
        finally:
            assert child.stdin is not None
            child.stdin.close()
            try:
                assert child.wait(timeout=30) == 0
            except subprocess.TimeoutExpired:
                child.kill()
                raise


@pytest.mark.parametrize("relative", ["app.py", ".gitignore", ".git/info/exclude"])
def test_unflushed_mapping_cannot_keep_evidence_green(
    tmp_path: Path, index_git_env: None, relative: str
) -> None:
    # The OS may emit a journal event or change mtime. Neither is a test precondition.
    root = tmp_path / "repo"
    gf.init_git(root)
    (root / "app.py").write_bytes(b"AAAA\n")
    gf.git_add_commit(root, "tracked source")
    target = root / relative
    rules = relative != "app.py"
    if rules:
        (root / "live.txt").write_bytes(b"initially visible\n")
        if relative == ".gitignore":
            (root / ".git/info/exclude").write_bytes(b".gitignore\n")
        target.write_bytes(b"none.txt\n")
    replacement = b"live" if rules else b"BBBB"
    expected = replacement + target.read_bytes()[4:]
    cid = "mapped-source"

    with (
        SpecHelix.init(root, project="demo", agent="generic") as svc,
        FingerprintService(root, events=UsnJournalEventSource(root)) as api,
    ):
        assert make_verified(svc, cid, track="light")["verified"]
        directory = cdir(root, cid)
        manifest = svc.ws.read_manifest(directory)
        before = compute_fingerprint(root, directory, manifest)
        initial_paths = set(list_source_files(root))
        if rules:
            assert "live.txt" in initial_paths and relative not in initial_paths
        for _ in range(2):
            assert api.compute(directory, manifest, mode="fast").digest == before.digest
            report = svc.check(cid, fingerprint_mode="fast")[0]
            assert report.verified and report.fingerprint is not None
            assert report.fingerprint["digest"] == before.digest

        def check_current() -> None:
            assert target.read_bytes() == expected
            requested = api.compute(directory, manifest, mode="fast")
            fast = svc.check(cid, fingerprint_mode="fast")[0]
            strict = svc.check(cid)[0]
            actual = compute_fingerprint(root, directory, manifest)
            assert actual.digest != before.digest and actual.code_digest != before.code_digest
            assert actual.file_count == before.file_count - int(rules)
            expected_paths = initial_paths - {"live.txt"} if rules else initial_paths
            assert set(list_source_files(root)) == expected_paths
            assert not strict.verified and "evidence-stale" in {i.code for i in strict.issues}
            assert not fast.verified and fast.fingerprint is not None
            payload = fast.to_dict()
            del payload["fingerprint"]
            assert payload == strict.to_dict()
            for fp in (requested.to_dict(), fast.fingerprint):
                assert fp["digest"] == actual.digest
                assert fp["code_digest"] == actual.code_digest
                assert fp["file_count"] == actual.file_count
                assert fp["requested_mode"] == "fast" and fp["effective_mode"] == "strict"
                assert fp["fallback_reason"] and fp["hit_source"] is None
                assert fp["watcher_continuous"] is False

        with _mapped_write(target, replacement, tmp_path / "ready"):
            check_current()
        # The writer process has exited and cannot retain any writable handle.
        check_current()
