"""Cross-process, real SQLite and filesystem regression cases for index publication."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from pathlib import Path

import golden_fixtures as gf
import pytest

from spechelix import index_publication as pub
from spechelix import source_index as si
from spechelix.fingerprint import collect_source
from spechelix.workspace_identity import index_current_pointer_path


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory, index_git_env: None) -> tuple[Path, Path, Path]:
    parent = tmp_path_factory.mktemp("cas")
    root, cache = parent / "tree", parent / "cache"
    gf.init_git(root)
    (root / "a.py").write_bytes(b"a")
    with si.open_source_index(root, cache_dir=cache) as db:
        assert db.shadow_sync(root).epoch == 1
        default = db.path
    return root, cache, default


def _child(root: Path, cache: Path, operation: str = "sync") -> dict:
    # Only the parent injects scheduling points. The child is an unpatched writer.
    code = """
import json, sys
from spechelix import source_index as si
root, cache, op = sys.argv[1:]
if op == "rebuild":
    try:
        result = si.rebuild_source_index(root, cache_dir=cache, busy_timeout_ms=50)
    except si.IndexUnavailable as exc:
        print(json.dumps({"reason": exc.reason}))
    else:
        print(json.dumps({"epoch": result.epoch}))
else:
    run = si.run_shadow(root, cache_dir=cache, busy_timeout_ms=50)
    print(json.dumps({"reason": run.fallback_reason, "digest": run.code_digest,
                      "epoch": run.outcome.epoch if run.outcome else None}))
"""
    env = dict(os.environ, PYTHONPATH=str(Path(si.__file__).resolve().parents[1]))
    return json.loads(subprocess.check_output(
        [sys.executable, "-c", code, str(root), str(cache), operation],
        env=env, cwd=root, timeout=45, text=True,
    ))


def _verify(root: Path, cache: Path, epoch: int) -> Path:
    strict = collect_source(root)
    with si.open_source_index(root, cache_dir=cache) as db:
        batch = db.read_consistent_batch(db.identity.workspace_id)
        assert batch.epoch == epoch
        assert sorted(batch.entry_map()) == sorted(strict.paths)
        assert si.code_digest_from_entries(batch.entries) == strict.code_digest
        return db.path


@pytest.mark.parametrize("broken", [False, True])
def test_writer_before_switch_wins_even_after_fsync(project, monkeypatch, broken) -> None:
    root, cache, default = project
    if broken:
        default.write_bytes(b"broken database")
    fsync = os.fsync
    winners = []

    def after_fsync(fd):
        fsync(fd)
        for file in ("b.py", "c.py"):
            (root / file).write_bytes(b"new")
            winners.append(_child(root, cache))

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", after_fsync)
        with pytest.raises(si.IndexUnavailable, match="rebuild-conflict"):
            si.rebuild_source_index(root, cache_dir=cache)
    expected = 2 if broken else 3
    assert [v["epoch"] for v in winners] == [expected - 1, expected]
    assert winners[-1]["digest"] == collect_source(root).code_digest
    active = _verify(root, cache, expected)
    assert (active != default) == broken
    assert not [p for p in default.parent.glob("*.rebuild-*.sqlite3") if p != active]
    assert not list(default.parent.glob("*.tmp"))


def test_final_replace_serializes_writers_and_rejects_stale_handles(project, monkeypatch) -> None:
    root, cache, default = project
    pointer = index_current_pointer_path(default)
    replace = os.replace
    attempts = []

    def at_last_instruction(src, dst):
        assert dst == pointer
        # Force a write, not a steady-state read. Restore the source for the
        # successful rebuild whose snapshot was already taken.
        change = root / "b.py"
        change.write_bytes(b"change")
        try:
            attempts.extend([_child(root, cache), _child(root, cache, "rebuild")])
            assert attempts[0]["digest"] == collect_source(root).code_digest
        finally:
            change.unlink()
        replace(src, dst)

    with si.open_source_index(root, cache_dir=cache) as old:
        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", at_last_instruction)
            assert si.rebuild_source_index(root, cache_dir=cache).equal
        assert [item["reason"] for item in attempts] == ["database-busy", "database-busy"]
        assert _verify(root, cache, 1) != default
        (root / "b.py").write_bytes(b"new")
        with pytest.raises(si.IndexUnavailable, match="rebuild-conflict"):
            old.shadow_sync(root)
        assert old.read_consistent_batch(old.identity.workspace_id).epoch == 1
    assert _child(root, cache)["epoch"] == 2
    _verify(root, cache, 2)


@pytest.mark.parametrize("moment", ["before", "after", "return"])
def test_interruption_preserves_published_file_only(project, monkeypatch, moment) -> None:
    root, cache, default = project
    pointer = index_current_pointer_path(default)
    replace, publish, fsync = os.replace, si._publish_rebuild_pointer, os.fsync

    def stop_before(fd):
        fsync(fd)
        raise KeyboardInterrupt

    def stop_after(src, dst):
        replace(src, dst)
        raise KeyboardInterrupt

    def stop_return(plan, candidate):
        publish(plan, candidate)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        if moment == "before":
            patch.setattr(os, "fsync", stop_before)
        elif moment == "after":
            patch.setattr(os, "replace", stop_after)
        else:
            patch.setattr(si, "_publish_rebuild_pointer", stop_return)
        with pytest.raises(KeyboardInterrupt):
            si.rebuild_source_index(root, cache_dir=cache)
    db = _verify(root, cache, 1)
    if moment == "before":
        assert db == default and not pointer.exists()
        assert not list(default.parent.glob("*.rebuild-*.sqlite3"))
    else:
        assert db != default and pointer.read_text(encoding="utf8") == db.name
    assert not list(default.parent.glob("*.tmp"))
    assert si.run_shadow(root, cache_dir=cache).outcome.write_transactions == 0
    assert si.rebuild_source_index(root, cache_dir=cache).equal
    assert _verify(root, cache, 1) != db and db.exists()


def test_dangling_valid_pointer_recovers_without_recreating_old_target(project) -> None:
    root, cache, default = project
    pointer = index_current_pointer_path(default)
    missing = default.with_name(f"{default.stem}.rebuild-{'f' * 32}.sqlite3")
    pointer.write_bytes(missing.name.encode("ascii"))
    assert si.run_shadow(root, cache_dir=cache).equal is True
    assert _verify(root, cache, 1) not in (default, missing)
    assert not missing.exists()


def test_interrupted_ordinary_transaction_releases_both_locks(project, monkeypatch) -> None:
    root, cache, _ = project
    (root / "b.py").write_bytes(b"new")

    def interrupt(state):
        raise KeyboardInterrupt

    with si.open_source_index(root, cache_dir=cache) as db:
        with monkeypatch.context() as patch:
            patch.setattr(db, "_publish_state", interrupt)
            with pytest.raises(KeyboardInterrupt):
                db.shadow_sync(root)
        assert not db.connection.in_transaction
        assert db.read_consistent_batch(db.identity.workspace_id).epoch == 1
        assert _child(root, cache)["epoch"] == 2
    _verify(root, cache, 2)


def test_publication_lock_timeout_failure_and_recovery(tmp_path, monkeypatch) -> None:
    default = tmp_path / "test.sqlite3"
    with pub.publication_lock(default, 50):
        with pytest.raises(si.IndexUnavailable, match="database-busy"), pub.publication_lock(default, 15):
            pytest.fail("second writer entered")
    with pub.publication_lock(default, 0):
        pass

    def denied(fd):
        raise OSError(errno.EIO, "unavailable lock primitive")

    monkeypatch.setattr(pub, "_lock_fd", denied)
    with pytest.raises(si.IndexUnavailable, match="publication-lock-unavailable"), pub.publication_lock(default, 0):
        pytest.fail("continued without a writer lock")


def test_unusable_lock_paths_never_open_for_publication(tmp_path) -> None:
    default = tmp_path / "missing" / "test.sqlite3"
    with pytest.raises(si.IndexUnavailable, match="publication-lock-unavailable"), pub.publication_lock(default, 0):
        pytest.fail("lock directory absent")
    lock = default.with_suffix(".publish.lock")
    lock.mkdir(parents=True)
    with pytest.raises(si.IndexUnavailable, match="unsafe-index-path"), pub.publication_lock(default, 0):
        pytest.fail("lock is a directory")
    lock.rmdir()
    target = tmp_path / "source"
    target.write_bytes(b"unchanged")
    lock.hardlink_to(target)
    with pytest.raises(si.IndexUnavailable, match="unsafe-index-path"), pub.publication_lock(default, 0):
        pytest.fail("lock is a hard link")
    assert target.read_bytes() == b"unchanged"


def test_no_publish_to_unreadable_active_generation(project) -> None:
    root, cache, default = project
    pointer = index_current_pointer_path(default)
    candidate = default.with_name(f"{default.stem}.rebuild-{'1' * 32}.sqlite3")
    pointer.write_bytes(candidate.name.encode("ascii"))
    candidate.mkdir()
    with pytest.raises(si.IndexUnavailable, match="unsafe-index-path"):
        pub.RebuildPlan.capture(default, 50)
    result = si.run_shadow(root, cache_dir=cache)
    assert result.outcome is None and result.code_digest == collect_source(root).code_digest
    assert candidate.is_dir()


def test_ordinary_writer_and_stale_rebuild_keep_the_wal_epoch(project) -> None:
    root, cache, default = project
    with si.open_source_index(root, cache_dir=cache) as db:
        plan = pub.RebuildPlan.capture(default, 100)
        previous = default.stat()
        # The SQLite connection remains open and the updated epoch is only in WAL.
        db.connection.execute("UPDATE workspace_state SET epoch=epoch+1")
        db.connection.commit()
        assert default.stat().st_size == previous.st_size
        with pytest.raises(si.IndexUnavailable, match="rebuild-conflict"):
            plan.require_unchanged()
    _verify(root, cache, 2)
