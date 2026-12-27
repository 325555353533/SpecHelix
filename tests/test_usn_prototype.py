"""Comparison only. These tests exercise the non-shipping USN model."""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

import golden_fixtures as gf
import pytest
import usn_prototype as fs
from conftest import cdir

from spechelix.fingerprint import compute_fingerprint
from spechelix.service import SpecHelix


class FakeEvents:
    def __init__(self, generation: int = 1, *, trusted: bool = True) -> None:
        self.generation = generation
        self.trusted = trusted
        self.instance = "fake-watcher"
        self.changes = fs.EventChanges()
        self.on_changes = None

    def synchronize(self) -> fs.WatchPoint:
        return fs.WatchPoint(self.trusted, self.generation, "", self.instance)

    def changes_since(self, generation: int) -> fs.EventChanges:
        if self.on_changes is not None:
            self.on_changes()
        return self.changes


def _setup(svc: SpecHelix, change_id: str = "fp-service"):
    svc.new_change(change_id, "Fingerprint service", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(svc.root, change_id)
    manifest = svc.ws.read_manifest(change_dir)
    return change_dir, manifest


def test_trusted_static_hit_reuses_mirror_without_recollect(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.PrototypeMirror(svc.root, events=events)
    original_collect = fs.collect_source
    calls = [0]

    def counted_collect(*args, **kwargs):
        calls[0] += 1
        return original_collect(*args, **kwargs)

    monkeypatch.setattr(fs, "collect_source", counted_collect)
    first = service.compute(change_dir, manifest)
    assert first.effective_mode == "strict" and calls[0] == 1
    fast = service.compute(change_dir, manifest, mode="fast")
    assert fast.effective_mode == "fast" and fast.hit_source == "mirror-reuse"
    assert fast.fallback_reason is None and calls[0] == 1
    assert fast.digest == first.digest and fast.code_digest == first.code_digest
    assert fast.watcher_generation == 1 and fast.watcher_continuous is True
    # Binding inputs are re-read on a fast hit, not taken from the old result.
    (change_dir / "proposal.md").write_text(
        (change_dir / "proposal.md").read_text(encoding="utf-8") + "\nFast update.\n",
        encoding="utf-8",
    )
    updated = service.compute(change_dir, manifest, mode="fast")
    assert updated.effective_mode == "fast" and calls[0] == 1
    assert updated.digest != fast.digest and updated.code_digest == fast.code_digest


def test_cold_fast_request_falls_back_then_warms_mirror(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.PrototypeMirror(svc.root, events=events)
    cold = service.compute(change_dir, manifest, mode="fast")
    assert cold.effective_mode == "strict" and cold.fallback_reason == "cache-cold"
    warm = service.compute(change_dir, manifest, mode="fast")
    assert warm.effective_mode == "fast" and warm.fallback_reason is None


@pytest.mark.parametrize("change_reason", ["file-changed", ""])
def test_pending_change_forces_strict_fallback(svc: SpecHelix, change_reason: str) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.PrototypeMirror(svc.root, events=events)
    service.compute(change_dir, manifest)
    events.changes = fs.EventChanges(paths=("app.py",), reason=change_reason)
    result = service.compute(change_dir, manifest, mode="fast")
    assert result.effective_mode == "strict" and result.hit_source is None
    assert result.fallback_reason == (change_reason or "changes-detected")


def test_gap_and_uncertain_collection_fall_back(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.PrototypeMirror(svc.root, events=events)
    service.compute(change_dir, manifest)
    events.changes = fs.EventChanges(gap=True, reason="queue-overflow")
    overflow = service.compute(change_dir, manifest, mode="fast")
    assert overflow.effective_mode == "strict" and overflow.fallback_reason == "queue-overflow"
    service.compute(change_dir, manifest)
    events.changes = fs.EventChanges(collection_uncertain=True, reason="collection-uncertain")
    uncertain = service.compute(change_dir, manifest, mode="fast")
    assert uncertain.effective_mode == "strict"
    assert uncertain.fallback_reason == "collection-uncertain"


def test_generation_change_before_and_during_bind_falls_back(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.PrototypeMirror(svc.root, events=events)
    service.compute(change_dir, manifest)
    events.generation = 2
    mismatch = service.compute(change_dir, manifest, mode="fast")
    assert mismatch.effective_mode == "strict" and mismatch.fallback_reason == "generation-mismatch"

    service.compute(change_dir, manifest)
    start_generation = events.generation
    events.on_changes = lambda: setattr(events, "generation", start_generation + 1)
    concurrent = service.compute(change_dir, manifest, mode="fast")
    assert concurrent.effective_mode == "strict"
    assert concurrent.fallback_reason == "concurrent-change"


def test_untrusted_watchpoint_never_allows_fast(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents(trusted=False)
    result = fs.PrototypeMirror(svc.root, events=events).compute(
        change_dir, manifest, mode="fast"
    )
    assert result.effective_mode == "strict" and result.hit_source is None
    assert result.fallback_reason == "watcher-untrusted"


def test_incremental_rehash_replays_v2_digest_and_restored_mtime(
    svc: SpecHelix,
) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_bytes(b"alpha\n")
    original_stat = source.stat()
    events = FakeEvents()
    service = fs.PrototypeMirror(svc.root, events=events)
    first = service.compute(change_dir, manifest)
    assert first.effective_mode == "strict"
    assert source.stat().st_size == 6

    source.write_bytes(b"bravo\n")
    os.utime(source, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    assert source.stat().st_size == original_stat.st_size
    events.changes = fs.EventChanges(paths=("app.py",))
    fast = service.compute(change_dir, manifest, mode="fast")
    strict = compute_fingerprint(svc.root, change_dir, manifest)
    assert fast.effective_mode == "fast"
    assert fast.hit_source == "incremental-rehash"
    assert fast.rehashed_files == ("app.py",)
    assert fast.code_digest == strict.code_digest
    assert fast.digest == strict.digest
    assert fast.file_count == strict.file_count == first.file_count


def test_deleted_known_path_falls_back_and_stays_strict(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "gone.py"
    source.write_text("x\n", encoding="utf-8")
    events = FakeEvents()
    service = fs.PrototypeMirror(svc.root, events=events)
    service.compute(change_dir, manifest)
    source.unlink()
    events.changes = fs.EventChanges(paths=("gone.py",))
    result = service.compute(change_dir, manifest, mode="fast")
    assert result.effective_mode == "strict"
    assert result.hit_source is None
    assert result.fallback_reason in {"path-set-changed", "changes-detected"}
    assert result.digest == compute_fingerprint(svc.root, change_dir, manifest).digest


def test_handle_close_and_journal_wrap_are_explicit_fallbacks(
    svc: SpecHelix,
) -> None:
    if os.name != "nt":
        pytest.skip("NTFS USN journal is Windows-only")
    change_dir, manifest = _setup(svc)
    (svc.root / "app.py").write_text("a\n", encoding="utf-8")
    events = fs.PrototypeUSN(svc.root)
    service = fs.PrototypeMirror(svc.root, events=events)
    try:
        cold = service.compute(change_dir, manifest, mode="fast")
        assert cold.effective_mode == "strict" and cold.fallback_reason == "cache-cold"
        static = service.compute(change_dir, manifest, mode="fast")
        assert static.effective_mode == "fast"
        wrapped = events.changes_since(1)
        assert wrapped.gap is True and wrapped.reason == "usn-journal-wrapped"
    finally:
        events.close()
        service.close()
    closed = service.compute(change_dir, manifest, mode="fast")
    assert closed.effective_mode == "strict"
    assert closed.hit_source is None
    assert closed.fallback_reason in {"watcher-unavailable", "watcher-untrusted"}


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_static_immediate_change_and_in_progress_writer(
    svc: SpecHelix,
) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_text("base\n", encoding="utf-8")
    events = fs.PrototypeUSN(svc.root)
    service = fs.PrototypeMirror(svc.root, events=events)
    try:
        cold = service.compute(change_dir, manifest, mode="fast")
        assert cold.effective_mode == "strict"
        static = service.compute(change_dir, manifest, mode="fast")
        assert static.effective_mode == "fast" and static.hit_source == "mirror-reuse"

        source.write_text("changed immediately\n", encoding="utf-8")
        incremental = service.compute(change_dir, manifest, mode="fast")
        strict = compute_fingerprint(svc.root, change_dir, manifest)
        assert incremental.effective_mode == "fast"
        assert incremental.hit_source == "incremental-rehash"
        assert incremental.rehashed_files == ("app.py",)
        assert incremental.code_digest == strict.code_digest
        assert incremental.digest == strict.digest

        with source.open("w", encoding="utf-8") as writer:
            writer.write("writer still open\n")
            writer.flush()
            os.fsync(writer.fileno())
            observed = service.compute(change_dir, manifest, mode="fast")
            assert observed.effective_mode == "strict"
            assert observed.fallback_reason == "active-writer"
            assert observed.code_digest == compute_fingerprint(
                svc.root, change_dir, manifest
            ).code_digest
        after_close = service.compute(change_dir, manifest, mode="fast")
        assert after_close.effective_mode == "fast"
        assert after_close.code_digest == observed.code_digest
    finally:
        events.close()
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_structural_changes_fall_back(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    first = svc.root / "app.py"
    first.write_text("a\n", encoding="utf-8")
    events = fs.PrototypeUSN(svc.root)
    service = fs.PrototypeMirror(svc.root, events=events)
    try:
        service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        (svc.root / "new.py").write_text("n\n", encoding="utf-8")
        added = service.compute(change_dir, manifest, mode="fast")
        assert added.effective_mode == "strict"
        assert added.fallback_reason in {"path-set-changed", "changes-detected"}
        assert added.digest == compute_fingerprint(svc.root, change_dir, manifest).digest
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        first.rename(svc.root / "renamed.py")
        renamed = service.compute(change_dir, manifest, mode="fast")
        assert renamed.effective_mode == "strict"
        assert renamed.fallback_reason in {"path-set-changed", "changes-detected"}

        # A change that lands between the first read and the closing sync must
        # not publish the old mirror.  The next call rebuilds before any hit.
        original_collect = fs.collect_source
        calls = [0]

        def collect_with_window(*args, **kwargs):
            snapshot = original_collect(*args, **kwargs)
            calls[0] += 1
            if calls[0] == 1:
                (svc.root / "app.py").write_text("during-scan\n", encoding="utf-8")
            return snapshot

        monkeypatch.setattr(fs, "collect_source", collect_with_window)
        service.clear_mirror()
        first_after = service.compute(change_dir, manifest, mode="fast")
        assert first_after.effective_mode == "strict"
        assert first_after.fallback_reason in {"concurrent-change", "path-set-changed"}
        second_after = service.compute(change_dir, manifest, mode="fast")
        assert second_after.effective_mode == "fast"
        third_after = service.compute(change_dir, manifest, mode="fast")
        assert third_after.effective_mode == "fast"
        assert third_after.digest == compute_fingerprint(
            svc.root, change_dir, manifest
        ).digest
    finally:
        events.close()
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_git_metadata_and_external_ignore_changes_fall_back(
    svc: SpecHelix, index_git_env: None
) -> None:
    root = svc.root
    gf.init_git(root)
    (root / "app.py").write_text("a\n", encoding="utf-8")
    gf._git(root, "add", "app.py")
    gf._git(root, "commit", "-qm", "base")
    svc.new_change("git-fast", "Git fast", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "git-fast")
    manifest = svc.ws.read_manifest(change_dir)
    events = fs.PrototypeUSN(root)
    service = fs.PrototypeMirror(root, events=events)
    env = os.environ.copy()
    try:
        cold = service.compute(change_dir, manifest, mode="fast")
        assert cold.effective_mode == "strict"
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        subprocess.run(
            ["git", "-C", str(root), "config", "user.name", "Changed"],
            check=True,
            capture_output=True,
            env=env,
        )
        metadata = service.compute(change_dir, manifest, mode="fast")
        assert metadata.effective_mode == "strict"
        assert metadata.fallback_reason == "git-metadata-changed"
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        external = root.parent / "external-ignore"
        external.write_text("*.tmp\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(root), "config", "core.excludesFile", str(external)],
            check=True,
            capture_output=True,
            env=env,
        )
        metadata = service.compute(change_dir, manifest, mode="fast")
        assert metadata.effective_mode == "strict"
        assert metadata.fallback_reason == "git-metadata-changed"
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        external.write_text("*.tmp\n*.newignore\n", encoding="utf-8")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-inputs-changed"
        assert changed.digest == compute_fingerprint(root, change_dir, manifest).digest
    finally:
        events.close()
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_usn_ignored_gitignore_still_invalidates_collection(
    svc: SpecHelix, index_git_env: None
) -> None:
    root = svc.root
    gf.init_git(root)
    (root / "app.py").write_text("a\n", encoding="utf-8")
    (root / ".git" / "info" / "exclude").write_text(".gitignore\n", encoding="utf-8")
    (root / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
    svc.new_change("ignored-rule", "Ignored rule", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "ignored-rule")
    manifest = svc.ws.read_manifest(change_dir)
    events = fs.PrototypeUSN(root)
    service = fs.PrototypeMirror(root, events=events)
    try:
        service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        (root / ".gitignore").write_text("app.py\n", encoding="utf-8")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-ignore-changed"
        assert changed.digest == compute_fingerprint(root, change_dir, manifest).digest
    finally:
        events.close()
        service.close()


@pytest.mark.parametrize("source_changed", [False, True])
def test_replay_source_tolerates_only_unrelated_volume_generation_noise(
    svc: SpecHelix,
    monkeypatch: pytest.MonkeyPatch,
    source_changed: bool,
) -> None:
    change_dir, manifest = _setup(svc)
    (svc.root / "app.py").write_text("a\n", encoding="utf-8")
    events = FakeEvents()
    events.supports_generation_replay = True  # type: ignore[attr-defined]
    service = fs.PrototypeMirror(svc.root, events=events)
    original_collect = fs.collect_source
    calls = [0]

    def collect_then_volume_moves(*args, **kwargs):
        snapshot = original_collect(*args, **kwargs)
        if calls[0] == 0:
            calls[0] = 1
            events.generation = 2
            events.changes = fs.EventChanges(
                paths=("app.py",) if source_changed else (),
                through_generation=2,
            )
        return snapshot

    monkeypatch.setattr(fs, "collect_source", collect_then_volume_moves)
    first = service.compute(change_dir, manifest, mode="fast")
    assert first.effective_mode == "strict"
    assert first.fallback_reason == (
        "concurrent-change" if source_changed else "cache-cold"
    )
    second = service.compute(change_dir, manifest, mode="fast")
    if source_changed:
        assert second.effective_mode == "fast"
    else:
        assert second.effective_mode == "fast"
        assert second.hit_source == "mirror-reuse"
        assert second.watcher_generation == 2


def test_fast_replay_ignores_unrelated_volume_noise_after_bind(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    (svc.root / "app.py").write_text("a\n", encoding="utf-8")
    events = FakeEvents()
    events.supports_generation_replay = True  # type: ignore[attr-defined]
    service = fs.PrototypeMirror(svc.root, events=events)
    service.compute(change_dir, manifest, mode="fast")
    original_bind = fs.bind_change
    armed = [False]

    def bind_then_volume_moves(*args, **kwargs):
        result = original_bind(*args, **kwargs)
        if armed[0]:
            armed[0] = False
            events.generation = 2
            events.changes = fs.EventChanges(through_generation=2)
        return result

    monkeypatch.setattr(fs, "bind_change", bind_then_volume_moves)
    armed[0] = True
    fast = service.compute(change_dir, manifest, mode="fast")
    assert fast.effective_mode == "fast"
    assert fast.hit_source == "mirror-reuse"
    assert fast.watcher_generation == 2


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_active_writer_stays_strict_until_closed(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_bytes(b"AAAA\n")
    events = fs.PrototypeUSN(svc.root)
    service = fs.PrototypeMirror(svc.root, events=events)
    try:
        service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        with source.open("r+b", buffering=0) as writer:
            writer.write(b"AAAA")
            os.fsync(writer.fileno())
            first = service.compute(change_dir, manifest, mode="fast")
            assert first.effective_mode == "strict"
            assert first.fallback_reason == "active-writer"
            assert first.digest == compute_fingerprint(
                svc.root, change_dir, manifest
            ).digest
            writer.seek(0)
            writer.write(b"BBBB")
            os.fsync(writer.fileno())
            second = service.compute(change_dir, manifest, mode="fast")
            assert second.effective_mode == "strict"
            assert second.fallback_reason == "active-writer"
            assert second.digest == compute_fingerprint(
                svc.root, change_dir, manifest
            ).digest
        after = service.compute(change_dir, manifest, mode="fast")
        assert after.effective_mode == "fast"
        assert after.digest == compute_fingerprint(
            svc.root, change_dir, manifest
        ).digest
    finally:
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_preopen_writer_is_not_reused_until_closed(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_bytes(b"AAAA\n")
    events = fs.PrototypeUSN(svc.root)
    service = fs.PrototypeMirror(svc.root, events=events)
    try:
        with source.open("r+b", buffering=0) as writer:
            writer.write(b"AAAA")
            os.fsync(writer.fileno())
            cold = service.compute(change_dir, manifest, mode="fast")
            assert cold.effective_mode == "strict"
            writer.seek(0)
            writer.write(b"BBBB")
            os.fsync(writer.fileno())
            fast = service.compute(change_dir, manifest, mode="fast")
            assert fast.effective_mode == "strict"
            assert fast.digest == compute_fingerprint(
                svc.root, change_dir, manifest
            ).digest
        after = service.compute(change_dir, manifest, mode="fast")
        assert after.effective_mode == "fast"
        assert after.digest == compute_fingerprint(
            svc.root, change_dir, manifest
        ).digest
    finally:
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_multiple_write_handles_stay_strict_after_one_closes(
    svc: SpecHelix,
) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_bytes(b"AAAA\n")
    events = fs.PrototypeUSN(svc.root)
    service = fs.PrototypeMirror(svc.root, events=events)
    first = source.open("r+b", buffering=0)
    second = source.open("r+b", buffering=0)
    try:
        first.write(b"AAAA")
        os.fsync(first.fileno())
        second.seek(0)
        second.write(b"BBBB")
        os.fsync(second.fileno())
        first.close()
        cold = service.compute(change_dir, manifest, mode="fast")
        assert cold.effective_mode == "strict"
        while_open = service.compute(change_dir, manifest, mode="fast")
        assert while_open.effective_mode == "strict"
        assert while_open.digest == compute_fingerprint(
            svc.root, change_dir, manifest
        ).digest
        second.close()
        after = service.compute(change_dir, manifest, mode="fast")
        assert after.effective_mode == "fast"
        assert after.digest == compute_fingerprint(
            svc.root, change_dir, manifest
        ).digest
    finally:
        if not first.closed:
            first.close()
        if not second.closed:
            second.close()
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_hardlink_written_through_ignored_alias_falls_back(
    svc: SpecHelix,
) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_bytes(b"AAAA\n")
    alias = svc.root / ".spechelix" / "alias"
    source.rename(alias)
    source.hardlink_to(alias)
    events = fs.PrototypeUSN(svc.root)
    service = fs.PrototypeMirror(svc.root, events=events)
    try:
        service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        alias.write_bytes(b"BBBB\n")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "path-set-changed"
        assert changed.digest == compute_fingerprint(
            svc.root, change_dir, manifest
        ).digest
    finally:
        service.close()


class QuietGitEvents(FakeEvents):
    """No local changes reported. External Git inputs must invalidate on their own."""

    requires_git_guard = True


def _git_events(root: Path) -> fs.PrototypeUSN | QuietGitEvents:
    # Keep the real journal on Windows and exercise the same Git checks elsewhere.
    return fs.PrototypeUSN(root) if os.name == "nt" else QuietGitEvents()


@pytest.fixture
def git_ignore_repo(
    svc: SpecHelix, index_git_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-xdg"))
    gf.init_git(svc.root)
    # The golden fixture pins an empty local excludes file, masking Git's
    # default and global ignore rules even when their inputs change.
    subprocess.run(
        ["git", "-C", str(svc.root), "config", "--local", "--unset", "core.excludesFile"],
        check=True,
        capture_output=True,
    )
    (svc.root / "app.py").write_bytes(b"a\n")


def test_xdg_default_ignore_creation_invalidates_mirror(
    svc: SpecHelix,
    git_ignore_repo: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = svc.root
    xdg = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    svc.new_change("xdg-ignore", "XDG ignore", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "xdg-ignore")
    manifest = svc.ws.read_manifest(change_dir)
    events = _git_events(root)
    service = fs.PrototypeMirror(root, events=events)
    try:
        before = service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        (xdg / "git").mkdir(parents=True)
        (xdg / "git" / "ignore").write_bytes(b"app.py\n")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-inputs-changed"
        assert changed.file_count == before.file_count - 1
        assert changed.digest == compute_fingerprint(root, change_dir, manifest).digest
    finally:
        service.close()


def test_git_default_ignore_uses_home_when_home_differs_from_userprofile(
    svc: SpecHelix,
    git_ignore_repo: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = svc.root
    home = tmp_path / "home-git"
    profile = tmp_path / "home-profile"
    home.mkdir()
    profile.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(profile))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    svc.new_change("home-ignore", "Home ignore", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "home-ignore")
    manifest = svc.ws.read_manifest(change_dir)
    events = _git_events(root)
    service = fs.PrototypeMirror(root, events=events)
    try:
        before = service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        (home / ".config" / "git").mkdir(parents=True)
        (home / ".config" / "git" / "ignore").write_bytes(b"app.py\n")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-inputs-changed"
        assert changed.file_count == before.file_count - 1
        strict = compute_fingerprint(root, change_dir, manifest)
        assert changed.digest == strict.digest
        assert changed.file_count == strict.file_count
    finally:
        service.close()


def test_relative_git_config_global_is_resolved_against_repository(
    svc: SpecHelix,
    git_ignore_repo: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = svc.root
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "../global.cfg")
    config_path = root.parent / "global.cfg"
    config_path.unlink(missing_ok=True)
    external = tmp_path / "relative-ignore"
    external.write_bytes(b"app.py\n")
    svc.new_change("relative-global", "Relative global", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "relative-global")
    manifest = svc.ws.read_manifest(change_dir)
    events = _git_events(root)
    service = fs.PrototypeMirror(root, events=events)
    try:
        before = service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        config_path.write_text(
            "[core]\n excludesFile = " + external.as_posix() + "\n",
            encoding="utf-8",
        )
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-inputs-changed"
        assert changed.file_count == before.file_count - 1
        strict = compute_fingerprint(root, change_dir, manifest)
        assert changed.digest == strict.digest
        assert changed.file_count == strict.file_count
    finally:
        service.close()


def test_relative_xdg_config_home_is_resolved_against_repository(
    svc: SpecHelix,
    git_ignore_repo: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = svc.root
    home = tmp_path / "xdg-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", "../outside-xdg")
    ignore_path = root.parent / "outside-xdg" / "git" / "ignore"
    svc.new_change("relative-xdg", "Relative XDG", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "relative-xdg")
    manifest = svc.ws.read_manifest(change_dir)
    events = _git_events(root)
    service = fs.PrototypeMirror(root, events=events)
    try:
        before = service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        ignore_path.parent.mkdir(parents=True)
        ignore_path.write_bytes(b"app.py\n")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-inputs-changed"
        assert changed.file_count == before.file_count - 1
        strict = compute_fingerprint(root, change_dir, manifest)
        assert changed.digest == strict.digest
        assert changed.file_count == strict.file_count
    finally:
        service.close()


def test_tilde_excludes_file_uses_git_home_not_userprofile(
    svc: SpecHelix,
    git_ignore_repo: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = svc.root
    home = tmp_path / "tilde-home"
    profile = tmp_path / "tilde-profile"
    home.mkdir()
    profile.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(profile))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    subprocess.run(
        ["git", "-C", str(root), "config", "core.excludesFile", "~/myignore"],
        check=True,
        capture_output=True,
        env=os.environ.copy(),
    )
    svc.new_change("tilde-ignore", "Tilde ignore", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "tilde-ignore")
    manifest = svc.ws.read_manifest(change_dir)
    events = _git_events(root)
    service = fs.PrototypeMirror(root, events=events)
    try:
        before = service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        (home / "myignore").write_bytes(b"app.py\n")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-inputs-changed"
        assert changed.file_count == before.file_count - 1
        strict = compute_fingerprint(root, change_dir, manifest)
        assert changed.digest == strict.digest
        assert changed.file_count == strict.file_count
    finally:
        service.close()


def test_missing_git_include_disables_fast_before_target_appears(
    svc: SpecHelix, git_ignore_repo: None, tmp_path: Path
) -> None:
    root = svc.root
    include = tmp_path / "later.gitconfig"
    subprocess.run(
        ["git", "-C", str(root), "config", "include.path", include.as_posix()],
        check=True,
        capture_output=True,
        env=os.environ.copy(),
    )
    svc.new_change("git-include", "Git include", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "git-include")
    manifest = svc.ws.read_manifest(change_dir)
    external = tmp_path / "include-ignore"
    external.write_bytes(b"app.py\n")
    events = _git_events(root)
    service = fs.PrototypeMirror(root, events=events)
    try:
        before = service.compute(change_dir, manifest, mode="fast")
        assert before.effective_mode == "strict"
        assert before.fallback_reason == "git-config-includes-unsupported"
        include.write_text(
            "[core]\n excludesFile = " + external.as_posix() + "\n",
            encoding="utf-8",
        )
        after = service.compute(change_dir, manifest, mode="fast")
        assert after.effective_mode == "strict"
        assert after.fallback_reason == "git-config-includes-unsupported"
        assert after.file_count == before.file_count - 1
        assert after.digest == compute_fingerprint(root, change_dir, manifest).digest
        assert after.file_count == compute_fingerprint(
            root, change_dir, manifest
        ).file_count
    finally:
        service.close()


def test_external_ignore_change_during_scan_is_retried_to_current_result(
    svc: SpecHelix,
    git_ignore_repo: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = svc.root
    external = tmp_path / "external-ignore"
    external.write_bytes(b"*.other\n")
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "config",
            "core.excludesFile",
            external.as_posix(),
        ],
        check=True,
        capture_output=True,
        env=os.environ.copy(),
    )
    svc.new_change("ignore-race", "Ignore race", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "ignore-race")
    manifest = svc.ws.read_manifest(change_dir)
    events = _git_events(root)
    service = fs.PrototypeMirror(root, events=events)
    original_collect = fs.collect_source
    app_in_scan: list[bool] = []

    def collect_then_ignore(*args, **kwargs):
        snapshot = original_collect(*args, **kwargs)
        app_in_scan.append("app.py" in snapshot.paths)
        if len(app_in_scan) == 1:
            external.write_bytes(b"app.py\n")
        return snapshot

    monkeypatch.setattr(fs, "collect_source", collect_then_ignore)
    try:
        result = service.compute(change_dir, manifest, mode="fast")
        assert result.effective_mode == "strict"
        assert result.fallback_reason == "git-inputs-changed"
        assert app_in_scan[0] and not app_in_scan[-1]
        assert result.digest == compute_fingerprint(
            root, change_dir, manifest
        ).digest
        assert result.file_count == compute_fingerprint(
            root, change_dir, manifest
        ).file_count
        after = service.compute(change_dir, manifest, mode="fast")
        assert after.effective_mode == "fast"
        assert after.digest == result.digest
    finally:
        service.close()


def test_second_reader_during_final_publish_never_observes_old_mirror(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_bytes(b"AAAA\n")
    events = FakeEvents()
    events.supports_generation_replay = True  # type: ignore[attr-defined]
    service = fs.PrototypeMirror(svc.root, events=events)
    original_collect = fs.collect_source
    calls = [0]

    def collect_then_write(*args, **kwargs):
        snapshot = original_collect(*args, **kwargs)
        if threading.current_thread() != threading.main_thread() and calls[0] == 0:
            calls[0] = 1
            source.write_bytes(b"BBBB\n")
            events.generation = 2
            events.changes = fs.EventChanges(
                paths=("app.py",), through_generation=2
            )
        return snapshot

    original_publish = service._publish_mirror
    published = threading.Event()
    release = threading.Event()

    def pause_after_publish(mirror, expected_version=None):
        result = original_publish(mirror, expected_version)
        if threading.current_thread() != threading.main_thread():
            published.set()
            assert release.wait(20)
        return result

    monkeypatch.setattr(fs, "collect_source", collect_then_write)
    monkeypatch.setattr(service, "_publish_mirror", pause_after_publish)
    # Establish the old digest for comparison, then clear the mirror so the
    # worker must perform a strict read that observes the injected write.
    old_digest = compute_fingerprint(svc.root, change_dir, manifest).digest
    service.clear_mirror()
    errors: list[BaseException] = []

    def first_reader():
        try:
            service.compute(change_dir, manifest, mode="fast")
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    thread = threading.Thread(target=first_reader)
    thread.start()
    assert published.wait(20)
    try:
        second = service.compute(change_dir, manifest, mode="fast")
        strict = compute_fingerprint(svc.root, change_dir, manifest)
        assert second.digest == strict.digest
        assert second.code_digest == strict.code_digest
        assert second.digest != old_digest
    finally:
        release.set()
        thread.join(20)
    assert not thread.is_alive()
    assert not errors
