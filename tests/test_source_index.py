"""PR-04: disposable SQLite source index, shadow-compared with strict reads."""

from __future__ import annotations

import os
import sqlite3
import stat as stat_module
import subprocess
import sys
from pathlib import Path

import pytest

from spechelix import source_index as si
from spechelix import workspace_identity as wi
from spechelix.fingerprint import collect_source, list_source_files
from spechelix.source_index import (
    IndexConflict,
    IndexUnavailable,
    SourceIndex,
    code_digest_from_entries,
    entries_for_snapshot,
    open_source_index,
    run_shadow,
)


def _index_for(root: Path, cache: Path) -> SourceIndex:
    return open_source_index(root, cache_dir=cache, busy_timeout_ms=80)


def _write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_workspace_identity_distinguishes_roots_and_includes_git_root(tmp_path: Path) -> None:
    first = tmp_path / "a" / "repo"
    second = tmp_path / "b" / "repo"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    id_first = wi.compute_workspace_identity(first)
    id_second = wi.compute_workspace_identity(second)
    assert id_first.workspace_id != id_second.workspace_id
    assert id_first.canonical_root == str(first.resolve())
    assert id_first.git_root == str(wi._find_git_root(first.resolve()))

    (first / ".git").mkdir()
    with_git = wi.compute_workspace_identity(first)
    assert with_git.git_root == str(first.resolve())
    assert with_git.workspace_id != id_first.workspace_id
    child = first / "nested"
    child.mkdir()
    assert wi.compute_workspace_identity(child).git_root == str(first.resolve())

    moved = tmp_path / "moved-repo"
    first.rename(moved)
    assert wi.compute_workspace_identity(moved).workspace_id != id_first.workspace_id


def test_workspace_identity_includes_filesystem_identity(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    identity = wi.compute_workspace_identity(root)
    canonical = Path(identity.canonical_root)
    git_root = Path(identity.git_root) if identity.git_root is not None else None
    assert identity.workspace_id == wi._workspace_digest(
        canonical, identity.filesystem_identity, git_root
    )
    assert wi._workspace_digest(canonical, "99:12345", git_root) != identity.workspace_id


def test_cache_dir_must_be_outside_source_tree(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    cache = tmp_path / "cache"
    assert wi.safe_cache_dir(root, cache_dir=cache) == cache.resolve()
    assert wi.safe_cache_dir(root, cache_dir=root / "cache") is None
    assert wi.safe_cache_dir(root, cache_dir=root) is None
    assert wi.safe_cache_dir(root, cache_dir=cache) == cache.resolve()


def test_index_database_path_is_in_user_cache_not_source(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    cache = tmp_path / "cache"
    identity = wi.compute_workspace_identity(root)
    path = wi.index_database_path(identity, root=root, cache_dir=cache)
    assert path is not None
    assert cache.resolve() in path.resolve().parents
    assert root.resolve() not in path.resolve().parents
    assert "source-index" in path.parts


def test_workspace_identity_symlink_alias_if_supported(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this host")
    assert wi.compute_workspace_identity(link).workspace_id == wi.compute_workspace_identity(target).workspace_id


def test_first_shadow_sync_populates_state_and_rows(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x = 1\n")
    _write(root, "pkg/check.py", "y = 2\n")
    cache = tmp_path / "cache"
    snapshot = collect_source(root)
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, cache) as index:
        outcome = index.shadow_sync(root)
        assert outcome.equal is True
        assert outcome.candidate_digest == snapshot.code_digest
        assert outcome.file_count == snapshot.file_count == 2
        assert (outcome.rows_inserted, outcome.rows_updated, outcome.rows_deleted) == (2, 0, 0)
        assert outcome.epoch == 1 and outcome.state_written is True
        assert outcome.read_batches >= 2
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.epoch == 1 and len(batch.entries) == 2
        assert batch.state is not None
        assert batch.state["workspace_id"] == identity.workspace_id
        assert batch.state["canonical_root"] == identity.canonical_root
        assert batch.state["index_schema_version"] == si.INDEX_SCHEMA_VERSION
        assert batch.state["fingerprint_schema_version"] == 2
        assert batch.state["fingerprint_policy_version"] == 2
        assert batch.state["hash_algorithm_version"] == si.HASH_ALGORITHM_VERSION
        assert batch.state["rebuild_required"] is False
        assert code_digest_from_entries(batch.entries) == snapshot.code_digest
        assert list_source_files(root) == list(snapshot.paths)


def test_steady_state_is_read_only(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    _write(root, "b.py", "b\n")
    with _index_for(root, tmp_path / "cache") as index:
        first = index.shadow_sync(root)
        index.sql_trace.clear()
        steady = index.shadow_sync(root)
        assert steady.equal is True
        assert steady.epoch == first.epoch
        assert steady.state_written is False
        assert steady.write_transactions == 0
        assert (steady.rows_inserted, steady.rows_updated, steady.rows_deleted) == (0, 0, 0)
        statements = [s.strip().upper() for s in index.sql_trace]
        assert not any(s.startswith(("INSERT", "UPDATE", "DELETE", "BEGIN IMMEDIATE")) for s in statements)
        assert steady.read_batches == 2


def test_hundred_rewritten_files_only_update_changed_rows(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    for number in range(150):
        _write(root, f"pkg/file_{number:03}.py", f"value = {number}\n")
    with _index_for(root, tmp_path / "cache") as index:
        initial = index.shadow_sync(root)
        assert initial.rows_inserted == 150
        for number in range(100):
            _write(root, f"pkg/file_{number:03}.py", f"value = {number + 1000}\n")
        outcome = index.shadow_sync(root)
        assert outcome.equal is True
        assert (outcome.rows_inserted, outcome.rows_updated, outcome.rows_deleted) == (0, 100, 0)
        assert outcome.state_written is True and outcome.epoch == initial.epoch + 1
        batch = index.read_consistent_batch(wi.compute_workspace_identity(root).workspace_id)
        assert len(batch.entries) == 150
        assert batch.state is not None and batch.state["collection_generation"] == 2


def test_rewrite_delete_rename_ignore_and_equal_length_mtime_restore(tmp_path: Path) -> None:
    import golden_fixtures as gf

    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "one\n")
    _write(root, "old.py", "two\n")
    _write(root, "check.py", "three\n")
    gf.init_git(root)
    _write(root, ".gitignore", "ignored.txt\n")
    _write(root, "ignored.txt", "ignored\n")
    with _index_for(root, tmp_path / "cache") as index:
        first = index.shadow_sync(root)
        assert first.equal and first.file_count == 4  # app, old, check, .gitignore
        old_stat = (root / "app.py").stat()
        _write(root, "app.py", "TWO\n")  # same length as old content
        os_utime = __import__("os").utime
        os_utime(root / "app.py", ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
        _write(root, "old.py", "changed\n")
        _write(root, "renamed.py", (root / "old.py").read_text(encoding="utf-8"))
        (root / "old.py").unlink()
        _write(root, "ignored.txt", "ignored again\n")
        _write(root, "new_ignored.txt", "x\n")
        _write(root, ".gitignore", "ignored.txt\nnew_ignored.txt\n")
        outcome = index.shadow_sync(root)
        assert outcome.equal is True
        assert outcome.rows_inserted == 1  # renamed.py
        assert outcome.rows_deleted == 1  # old.py
        assert outcome.rows_updated >= 2  # app.py and .gitignore
        assert "ignored.txt" not in [entry.relative_path for entry in index.read_consistent_batch(
            wi.compute_workspace_identity(root).workspace_id
        ).entries]


def test_epoch_check_rejects_stale_publish(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "1\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, tmp_path / "cache") as index:
        base = index.read_consistent_batch(identity.workspace_id)
        assert base.epoch == 0 and base.state is None
        snapshot = collect_source(root)
        rows = entries_for_snapshot(root, snapshot)
        state = si._state_for_epoch(identity, snapshot, None, epoch=1)
        assert index.publish_shadow(
            identity.workspace_id, expected_epoch=0, upserts=rows, deletes=[], state=state
        ) == 1
        with pytest.raises(IndexConflict):
            index.publish_shadow(
                identity.workspace_id, expected_epoch=0, upserts=rows, deletes=[], state=state
            )
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.epoch == 1 and len(batch.entries) == 1


def test_open_corrupt_and_wrong_schema_index_falls_back(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    cache = tmp_path / "cache"
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=cache)
    assert database is not None

    database.parent.mkdir(parents=True, exist_ok=True)
    database.write_bytes(b"this is not a sqlite database")
    with pytest.raises(IndexUnavailable):
        _index_for(root, cache)

    database.unlink()
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA user_version = 999")
    connection.commit()
    connection.close()
    with pytest.raises(IndexUnavailable) as exc:
        _index_for(root, cache)
    assert exc.value.reason == "index-schema-version"


def test_blocked_database_returns_index_unavailable(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    cache = tmp_path / "cache"
    with _index_for(root, cache) as index:
        index.shadow_sync(root)
        blocker = sqlite3.connect(str(index.path), timeout=0)
        blocker.execute("BEGIN IMMEDIATE")
        index.busy_timeout_ms = 20
        index.connection.execute("PRAGMA busy_timeout = 20")
        _write(root, "app.py", "changed\n")
        with pytest.raises(IndexUnavailable) as exc:
            index.shadow_sync(root)
        assert exc.value.reason in {"database-busy", "database-error"}
        blocker.rollback()
        blocker.close()
        assert index.shadow_sync(root).equal is True


def test_interrupted_write_rolls_back_epoch_and_rows(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    with _index_for(root, tmp_path / "cache") as index:
        first = index.shadow_sync(root)
        old_digest = first_digest_for(root / "app.py")
        _write(root, "app.py", "changed\n")
        original_upsert = index._upsert_rows

        def fail_upsert(workspace_id, rows):
            raise RuntimeError("simulated interruption")

        index._upsert_rows = fail_upsert  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="simulated interruption"):
            index.shadow_sync(root)
        index._upsert_rows = original_upsert  # type: ignore[method-assign]
        batch = index.read_consistent_batch(wi.compute_workspace_identity(root).workspace_id)
        assert batch.epoch == first.epoch
        assert batch.state is not None and batch.state["collection_generation"] == 1
        assert batch.entries[0].content_sha256 == old_digest


def first_digest_for(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_index_write_does_not_change_source_or_git_dirty_state(tmp_path: Path) -> None:
    import subprocess

    import golden_fixtures as gf

    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    gf.init_git(root)
    before_files = list_source_files(root)
    before_digest = collect_source(root).code_digest
    before_status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, check=True
    ).stdout

    with _index_for(root, tmp_path / "cache") as index:
        assert index.shadow_sync(root).equal is True
    assert list_source_files(root) == before_files
    assert collect_source(root).code_digest == before_digest
    after_status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, check=True
    ).stdout
    assert after_status == before_status


def test_sampled_and_canonical_order_digest_match_strict(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    for name in ["Z.py", "a.py", "b.py", "é.py"]:
        _write(root, name, name)
    snapshot = collect_source(root)
    rows = entries_for_snapshot(root, snapshot)
    assert code_digest_from_entries(rows) == snapshot.code_digest
    assert code_digest_from_entries(reversed(rows)) == snapshot.code_digest
    assert [row.relative_path for row in rows] == list(snapshot.paths)
    assert sorted(row.relative_path for row in rows) == list(snapshot.paths)


def test_readonly_database_falls_back(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    cache = tmp_path / "cache"
    with _index_for(root, cache) as index:
        index.shadow_sync(root)
        database = index.path
    original_mode = database.stat().st_mode
    os.chmod(database, stat_module.S_IREAD)
    try:
        with pytest.raises(IndexUnavailable) as exc:
            _index_for(root, cache)
        assert "readonly" in str(exc.value).lower() or exc.value.reason == "database-error"
    finally:
        os.chmod(database, original_mode)
    assert collect_source(root).code_digest  # strict read still works
    with _index_for(root, cache) as reopened:
        assert reopened.shadow_sync(root).equal is True


def test_two_process_epoch_conflict_then_reread_recovers(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, tmp_path / "cache") as index:
        first = index.shadow_sync(root)
        base = index.read_consistent_batch(identity.workspace_id)
        assert base.epoch == first.epoch == 1
        _write(root, "app.py", "changed\n")
        snapshot = collect_source(root)
        rows = entries_for_snapshot(root, snapshot, git_generation=base.state["git_generation"])
        state = si._state_for_epoch(index.identity, snapshot, base.state, epoch=base.epoch + 1)

        child_code = "\n".join(
            [
                "import sqlite3, sys",
                "conn = sqlite3.connect(sys.argv[1], timeout=2)",
                "conn.execute('BEGIN IMMEDIATE')",
                "cur = conn.execute("
                "'UPDATE workspace_state SET epoch = epoch + 1 WHERE workspace_id = ?',"
                " (sys.argv[2],))",
                "if cur.rowcount != 1: raise SystemExit(3)",
                "conn.commit(); conn.close()",
            ]
        )
        completed = subprocess.run(
            [sys.executable, "-c", child_code, str(index.path), identity.workspace_id],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr

        with pytest.raises(IndexConflict) as exc:
            index.publish_shadow(
                identity.workspace_id,
                expected_epoch=base.epoch,
                upserts=rows,
                deletes=[],
                state=state,
            )
        assert exc.value.expected_epoch == 1 and exc.value.actual_epoch == 2
        after_conflict = index.read_consistent_batch(identity.workspace_id)
        assert after_conflict.epoch == 2
        assert after_conflict.entries[0].content_sha256 == base.entries[0].content_sha256
        recovered = index.shadow_sync(root)
        assert recovered.equal is True and recovered.epoch == 3


def test_shadow_run_falls_back_with_reason_and_keeps_strict_result(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    cache = tmp_path / "cache"
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=cache)
    assert database is not None
    with _index_for(root, cache) as index:
        index.shadow_sync(root)
    database.write_bytes(b"corrupt now")
    result = run_shadow(root, cache_dir=cache)
    assert result.outcome is None
    assert result.equal is None
    assert result.fallback_reason is not None
    assert result.code_digest == collect_source(root).code_digest
    assert result.file_count == 1
    assert si.strict_only_reason(root, cache_dir=root / "cache") == "cache-path-unavailable"


def test_user_cache_override_and_disabled_cache_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    override = tmp_path / "override-cache"
    monkeypatch.setenv(wi.CACHE_ENV, str(override))
    assert wi.user_cache_dir() == override
    monkeypatch.delenv(wi.CACHE_ENV)
    assert wi.user_cache_dir() is not None

    monkeypatch.setattr(wi, "user_cache_dir", lambda: None)
    assert wi.safe_cache_dir(root) is None
    identity = wi.compute_workspace_identity(root)
    assert wi.index_database_path(identity, root=root) is None
    assert wi.index_database_path(identity, root=root, cache_dir=root / "cache") is None


def test_user_cache_platform_branches_and_resolve_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(wi.CACHE_ENV, raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    if os.name == "nt":
        assert wi.user_cache_dir() is None

    expected_home = type(tmp_path).home()
    with monkeypatch.context() as m:
        m.setattr(wi.os, "name", "posix")
        m.setattr(wi, "Path", type(tmp_path))
        m.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
        assert wi.user_cache_dir() == tmp_path / "xdg" / "spechelix"
        m.delenv("XDG_CACHE_HOME")
        assert wi.user_cache_dir() == expected_home / ".cache" / "spechelix"

    root = tmp_path / "repo"
    root.mkdir()
    anchor = Path(root.anchor)
    assert wi._find_git_root(anchor) is None

    def broken_resolve(self: Path):
        raise OSError("cannot resolve")

    with monkeypatch.context() as m:
        m.setattr(wi.Path, "resolve", broken_resolve)
        assert wi.safe_cache_dir(root, cache_dir=tmp_path / "cache") is None
