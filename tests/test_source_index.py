"""PR-04: disposable SQLite source index, shadow-compared with strict reads."""

from __future__ import annotations

import os
import shutil
import sqlite3
import stat as stat_module
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import golden_fixtures as gf
import pytest
from conftest import make_verified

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

_CACHE_PARENT: Path


@pytest.fixture(scope="session", autouse=True)
def _fresh_outside_cache():
    global _CACHE_PARENT
    repo_root = Path(__file__).resolve().parents[1]
    temp_parent = Path(tempfile.gettempdir()).resolve()
    while temp_parent == repo_root or repo_root in temp_parent.parents:
        temp_parent = temp_parent.parent
    owned = Path(tempfile.mkdtemp(prefix="pr04-index-tests-", dir=temp_parent))
    _CACHE_PARENT = owned
    yield owned
    shutil.rmtree(owned, ignore_errors=True)


@pytest.fixture(autouse=True)
def _explicit_test_git_boundary(tmp_path: Path, index_git_env: None) -> Path:
    """Do not let the host's outer repository decide each test's git_root."""

    gf.init_git(tmp_path)
    return tmp_path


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
    expected_git_root = wi._find_git_root(first.resolve())
    assert id_first.git_root == (str(expected_git_root) if expected_git_root else None)

    gf.init_git(first)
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
    cache = _CACHE_PARENT
    assert wi.safe_cache_dir(root, cache_dir=cache) == cache.resolve()
    assert wi.safe_cache_dir(root, cache_dir=root / "cache") is None
    assert wi.safe_cache_dir(root, cache_dir=root) is None
    assert wi.safe_cache_dir(root, cache_dir=cache) == cache.resolve()


def test_index_database_path_is_in_user_cache_not_source(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    cache = _CACHE_PARENT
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
    cache = _CACHE_PARENT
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
    with _index_for(root, _CACHE_PARENT) as index:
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
    with _index_for(root, _CACHE_PARENT) as index:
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
        # Content-only updates bump epoch, not the path-set collection generation.
        assert batch.state is not None and batch.state["collection_generation"] == 1
        _write(root, "pkg/new_file.py", "value = 'new'\\n")
        added = index.shadow_sync(root)
        assert (added.rows_inserted, added.rows_updated, added.rows_deleted) == (1, 0, 0)
        batch = index.read_consistent_batch(wi.compute_workspace_identity(root).workspace_id)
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
    with _index_for(root, _CACHE_PARENT) as index:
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
    with _index_for(root, _CACHE_PARENT) as index:
        base = index.read_consistent_batch(identity.workspace_id)
        assert base.epoch == 0 and base.state is None
        snapshot = collect_source(root)
        rows = entries_for_snapshot(root, snapshot)
        state = si._state_for_epoch(identity, snapshot, None, epoch=1)
        assert index.publish_shadow(
            identity.workspace_id,
            expected_epoch=0,
            upserts=rows,
            deletes=[],
            state=state,
            expected_entries=rows,
        ) == 1
        with pytest.raises(IndexConflict):
            index.publish_shadow(
                identity.workspace_id,
                expected_epoch=0,
                upserts=rows,
                deletes=[],
                state=state,
                expected_entries=rows,
            )
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.epoch == 1 and len(batch.entries) == 1


def test_open_corrupt_and_wrong_schema_index_falls_back(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    cache = _CACHE_PARENT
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
    cache = _CACHE_PARENT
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
    with _index_for(root, _CACHE_PARENT) as index:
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

    with _index_for(root, _CACHE_PARENT) as index:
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
    cache = _CACHE_PARENT
    with _index_for(root, cache) as index:
        index.shadow_sync(root)
        database = index.path
    original_mode = database.stat().st_mode
    os.chmod(database, stat_module.S_IREAD)
    try:
        with _index_for(root, cache) as index:
            # Reopening a compatible database is read-only in steady state.
            steady = index.shadow_sync(root)
            assert steady.equal is True and steady.write_transactions == 0
            _write(root, "app.py", "changed\n")
            with pytest.raises(IndexUnavailable) as exc:
                index.shadow_sync(root)
            assert exc.value.reason == "database-error"
    finally:
        os.chmod(database, original_mode)
        # A read-only WAL connection can leave sidecars with the main file's
        # read-only mode on POSIX. Restore the whole fixture before reopening.
        for suffix in ("-wal", "-shm"):
            sidecar = database.with_name(database.name + suffix)
            if sidecar.exists():
                sidecar.chmod(original_mode)
    assert collect_source(root).code_digest  # strict read still works
    with _index_for(root, cache) as reopened:
        recovered = reopened.shadow_sync(root)
        assert recovered.equal is True
        assert recovered.rows_updated == 1 and recovered.epoch == steady.epoch + 1


def test_two_process_epoch_conflict_then_reread_recovers(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, _CACHE_PARENT) as index:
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
                expected_entries=rows,
            )
        assert exc.value.expected_epoch == 1 and exc.value.actual_epoch == 2
        after_conflict = index.read_consistent_batch(identity.workspace_id)
        assert after_conflict.epoch == 2
        assert after_conflict.entries[0].content_sha256 == base.entries[0].content_sha256
        recovered = index.shadow_sync(root)
        assert recovered.equal is True and recovered.epoch == 3


def test_shadow_run_rebuilds_corrupt_database_and_keeps_strict_result(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "app.py", "x\n")
    cache = _CACHE_PARENT
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=cache)
    assert database is not None
    with _index_for(root, cache) as index:
        index.shadow_sync(root)
    database.write_bytes(b"corrupt now")
    old_bytes = database.read_bytes()
    result = run_shadow(root, cache_dir=cache)
    assert result.outcome is not None
    assert result.equal is True
    assert result.fallback_reason is None
    assert result.code_digest == collect_source(root).code_digest
    assert result.file_count == 1
    assert database.read_bytes() == old_bytes
    rebuilt = wi.index_database_path(identity, root=root, cache_dir=cache)
    assert rebuilt is not None and rebuilt != database and rebuilt.is_file()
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


def test_final_database_path_cannot_enter_source_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "source-index"
    root.mkdir()
    _write(root, "a.py", "x\n")
    monkeypatch.setattr(wi, "_git_boundary", lambda path: (None, False))
    identity = wi.compute_workspace_identity(root)
    assert wi.safe_cache_dir(root, cache_dir=tmp_path) == tmp_path.resolve()
    assert wi.index_database_path(identity, root=root, cache_dir=tmp_path) is None
    result = run_shadow(root, cache_dir=tmp_path)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert list_source_files(root) == ["a.py"]


def test_cache_inside_parent_git_worktree_is_disabled(tmp_path: Path) -> None:
    parent = tmp_path / "gitrepo"
    parent.mkdir()
    (parent / ".git").mkdir()
    workspace = parent / "workspace"
    workspace.mkdir()
    _write(workspace, "a.py", "x\n")
    cache = parent / "user-cache"
    assert wi.safe_cache_dir(workspace, cache_dir=cache) is None
    result = run_shadow(workspace, cache_dir=cache)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert not cache.exists()


def test_base_epoch_is_read_before_strict_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, _CACHE_PARENT) as index:
        original_collect = si.collect_source
        triggered = [False]

        def child_writes_between_base_and_collect(root_arg):
            if not triggered[0]:
                triggered[0] = True
                _write(root_arg, "b.py", "b\n")
                with _index_for(root_arg, _CACHE_PARENT) as other:
                    child = other.shadow_sync(root_arg)
                assert child.epoch == 1 and child.file_count == 2
            return original_collect(root_arg)

        with monkeypatch.context() as m:
            m.setattr(si, "collect_source", child_writes_between_base_and_collect)
            with pytest.raises(IndexConflict) as exc:
                index.shadow_sync(root)
        assert exc.value.expected_epoch == 0 and exc.value.actual_epoch == 1
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.epoch == 1 and [e.relative_path for e in batch.entries] == ["a.py", "b.py"]
        assert index.shadow_sync(root).equal is True


def test_candidate_mismatch_is_never_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, _CACHE_PARENT) as index:
        first = index.shadow_sync(root)
        _write(root, "a.py", "changed\n")
        original_entries = si.entries_for_snapshot

        def changed_rows(root_arg, snapshot, *, git_generation=0):
            rows = list(original_entries(root_arg, snapshot, git_generation=git_generation))
            rows[0] = replace(rows[0], content_sha256="0" * 64)
            return tuple(rows)

        with monkeypatch.context() as m:
            m.setattr(si, "entries_for_snapshot", changed_rows)
            with pytest.raises(IndexUnavailable, match="candidate-digest-mismatch"):
                index.shadow_sync(root)
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.epoch == first.epoch
        assert batch.entries[0].content_sha256 != "0" * 64


def test_corrupt_state_values_become_index_unavailable(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute("UPDATE workspace_state SET epoch = 'bad'")
        index.connection.commit()
        with pytest.raises(IndexUnavailable, match="invalid-index-state"):
            index.read_consistent_batch(identity.workspace_id)


def test_wrong_schema_and_text_path_storage_become_index_unavailable(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute(
            "UPDATE source_entries SET relative_path = CAST(relative_path AS TEXT)"
        )
        index.connection.commit()
        with pytest.raises(IndexUnavailable, match="invalid-index-state"):
            index.read_consistent_batch(identity.workspace_id)

    # A same-user_version database with missing columns must fail schema validation.
    root2 = tmp_path / "repo2"
    root2.mkdir()
    _write(root2, "a.py", "a\n")
    identity2 = wi.compute_workspace_identity(root2)
    database = wi.index_database_path(identity2, root=root2, cache_dir=_CACHE_PARENT)
    assert database is not None
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE workspace_state (workspace_id TEXT)")
    connection.execute("CREATE TABLE source_entries (workspace_id TEXT)")
    connection.execute(f"PRAGMA user_version = {si.INDEX_SCHEMA_VERSION}")
    connection.commit()
    connection.close()
    with pytest.raises(IndexUnavailable) as exc:
        _index_for(root2, _CACHE_PARENT)
    assert exc.value.reason == "index-schema-mismatch"


def test_source_vanishing_between_snapshot_and_rows_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    _write(root, "b.py", "b\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        original_entries = si.entries_for_snapshot

        def vanish(root_arg, snapshot, *, git_generation=0):
            (root_arg / "a.py").unlink()
            return original_entries(root_arg, snapshot, git_generation=git_generation)

        with monkeypatch.context() as m:
            m.setattr(si, "entries_for_snapshot", vanish)
            with pytest.raises(IndexUnavailable, match="source-unstable"):
                index.shadow_sync(root)


def test_steady_reopen_is_read_only_even_with_writer_lock(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        first = index.shadow_sync(root)
        database = index.path
    observer = sqlite3.connect(str(database))
    before = observer.execute("PRAGMA data_version").fetchone()[0]
    with _index_for(root, _CACHE_PARENT) as reopened:
        steady = reopened.shadow_sync(root)
        assert steady.equal is True and steady.epoch == first.epoch
        assert steady.write_transactions == 0
    after = observer.execute("PRAGMA data_version").fetchone()[0]
    assert before == after

    blocker = sqlite3.connect(str(database))
    blocker.execute("BEGIN IMMEDIATE")
    try:
        with _index_for(root, _CACHE_PARENT) as under_lock:
            outcome = under_lock.shadow_sync(root)
            assert outcome.equal is True and outcome.epoch == first.epoch
    finally:
        blocker.rollback()
        blocker.close()
        observer.close()


def test_index_handle_rejects_other_workspace_and_other_id(tmp_path: Path) -> None:
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()
    _write(root_a, "a.py", "a\n")
    _write(root_b, "b.py", "b\n")
    with _index_for(root_a, _CACHE_PARENT) as index:
        index.shadow_sync(root_a)
        with pytest.raises(ValueError, match="workspace identity"):
            index.shadow_sync(root_b)
        with pytest.raises(ValueError, match="workspace_id"):
            index.read_consistent_batch("another-workspace")
        with pytest.raises(ValueError, match="workspace_id"):
            index.publish_shadow(
                "another-workspace",
                expected_epoch=index.read_consistent_batch(index.identity.workspace_id).epoch,
                upserts=(),
                deletes=(),
                state={"workspace_id": "another-workspace", "canonical_root": index.identity.canonical_root},
            )


def _commit(root: Path, message: str) -> None:
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(
        [
            "git", "-C", str(root),
            "-c", "user.name=Index Test", "-c", "user.email=index@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-q", "-m", message,
        ],
        check=True,
        capture_output=True,
    )


def test_file_rows_share_workspace_git_generation(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    gf.init_git(root)
    _commit(root, "initial")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, _CACHE_PARENT) as index:
        first = index.shadow_sync(root)
        assert first.equal is True and first.epoch == 1
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.state is not None and batch.state["git_generation"] == 1
        assert {entry.git_generation for entry in batch.entries} == {1}
        assert index.shadow_sync(root).equal is True
        _write(root, "a.py", "changed\n")
        _commit(root, "change")
        second = index.shadow_sync(root)
        assert second.equal is True
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.state is not None and batch.state["git_generation"] == 2
        assert {entry.git_generation for entry in batch.entries} == {2}
        assert batch.state["collection_generation"] == 1


def test_partial_upsert_then_state_failure_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    with _index_for(root, _CACHE_PARENT) as index:
        first = index.shadow_sync(root)
        old_digest = first.code_digest
        _write(root, "a.py", "changed\n")
        original_publish = index._publish_state

        def fail_state(state):
            raise RuntimeError("state publish interrupted")

        index._publish_state = fail_state
        with pytest.raises(RuntimeError, match="state publish interrupted"):
            index.shadow_sync(root)
        index._publish_state = original_publish
        batch = index.read_consistent_batch(identity.workspace_id)
        assert batch.epoch == first.epoch
        assert code_digest_from_entries(batch.entries) == old_digest
        assert batch.entries[0].content_sha256 != "0" * 64


def test_shadow_fault_fallback_matches_strict_evaluation(svc) -> None:
    before = make_verified(svc, "index-fault-eval", track="standard", capability="auth", req_id="FR-001", author="Alice")
    before_report = svc.check("index-fault-eval")[0]
    assert before["verified"] is True and before_report.verified is True
    first = run_shadow(svc.root, cache_dir=_CACHE_PARENT)
    assert first.equal is True and first.fallback_reason is None

    _write(svc.root, "app.py", "changed after proof\n")
    stale = svc.check("index-fault-eval")[0]
    assert stale.verified is False
    assert "evidence-stale" in {issue.code for issue in stale.issues}
    identity = wi.compute_workspace_identity(svc.root)
    database = wi.index_database_path(identity, root=svc.root, cache_dir=_CACHE_PARENT)
    assert database is not None
    database.write_bytes(b"corrupt after sync")
    rebuilt = run_shadow(svc.root, cache_dir=_CACHE_PARENT)
    assert rebuilt.outcome is not None and rebuilt.fallback_reason is None
    assert rebuilt.code_digest == collect_source(svc.root).code_digest
    after = svc.check("index-fault-eval")[0]
    assert after.to_dict() == stale.to_dict()
    assert (svc.root / "app.py").read_text(encoding="utf-8") == "changed after proof\n"


def test_index_batch_rows_alias_and_gitdir_file_resolution(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "x\n")
    with _index_for(root, _CACHE_PARENT) as index:
        batch = index.read_consistent_batch(index.identity.workspace_id)
        assert batch.rows == batch.entries
        assert si._git_dir(None) is None

    plain = tmp_path / "plain"
    plain.mkdir()
    assert si._git_dir(str(plain)) is None
    gitdir = tmp_path / "realgit"
    gitdir.mkdir()
    (plain / ".git").write_text("gitdir: ../realgit\n", encoding="utf-8")
    assert si._git_dir(str(plain)) == gitdir.resolve()
    (plain / ".git").write_text("garbage\n", encoding="utf-8")
    assert si._git_dir(str(plain)) is None
    (plain / ".git").write_text("", encoding="utf-8")
    assert si._git_dir(str(plain)) is None


def test_strict_only_reason_converts_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_cache(*args, **kwargs):
        raise OSError("cannot inspect cache")

    monkeypatch.setattr(si, "safe_cache_dir", fail_cache)
    assert "cache-path-unavailable" in (si.strict_only_reason(tmp_path) or "")


def test_run_shadow_conflict_returns_strict_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "x\n")

    def conflict(self, root_arg):
        raise IndexConflict(0, 1)

    monkeypatch.setattr(SourceIndex, "shadow_sync", conflict)
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.equal is None
    assert result.fallback_reason == "epoch-conflict"
    assert result.code_digest == collect_source(root).code_digest


def test_publish_rejects_mismatched_state_identity(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "x\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        batch = index.read_consistent_batch(index.identity.workspace_id)
        assert batch.state is not None
        wrong_workspace = dict(batch.state)
        wrong_workspace["workspace_id"] = "someone-else"
        with pytest.raises(ValueError, match="state workspace_id"):
            index.publish_shadow(
                index.identity.workspace_id,
                expected_epoch=batch.epoch,
                upserts=(),
                deletes=(),
                state=wrong_workspace,
            )
        wrong_root = dict(batch.state)
        wrong_root["canonical_root"] = str(tmp_path / "elsewhere")
        with pytest.raises(ValueError, match="state canonical_root"):
            index.publish_shadow(
                index.identity.workspace_id,
                expected_epoch=batch.epoch,
                upserts=(),
                deletes=(),
                state=wrong_root,
            )


def test_hardlinked_cache_database_cannot_modify_source(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    source = root / "empty.py"
    source.write_bytes(b"")
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None
    database.parent.mkdir(parents=True, exist_ok=True)
    os.link(source, database)
    before_bytes = source.read_bytes()
    before_digest = collect_source(root).code_digest
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "unsafe-index-path"
    assert source.read_bytes() == before_bytes
    assert collect_source(root).code_digest == before_digest
    assert source.stat().st_size == 0

    with pytest.raises(IndexUnavailable, match="source root"):
        SourceIndex.open(identity, root / "inside.sqlite3")


def test_schema_without_state_primary_key_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None
    database.parent.mkdir(parents=True, exist_ok=True)
    bad_schema = si._SCHEMA_SQL.replace(
        "workspace_id TEXT PRIMARY KEY NOT NULL", "workspace_id TEXT NOT NULL"
    )
    assert bad_schema != si._SCHEMA_SQL
    connection = sqlite3.connect(database)
    connection.executescript(bad_schema)
    connection.execute(f"PRAGMA user_version = {si.INDEX_SCHEMA_VERSION}")
    connection.commit()
    connection.close()
    with pytest.raises(IndexUnavailable) as exc:
        _index_for(root, _CACHE_PARENT)
    assert exc.value.reason == "index-schema-mismatch"


def test_corrupt_state_identity_is_rejected_on_read(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute("UPDATE workspace_state SET canonical_root = 'OTHER'")
        index.connection.commit()
        with pytest.raises(IndexUnavailable, match="identity mismatch"):
            index.read_consistent_batch(index.identity.workspace_id)


def test_publish_requires_complete_state_identity_fields(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        batch = index.read_consistent_batch(index.identity.workspace_id)
        assert batch.state is not None
        missing_workspace = dict(batch.state)
        missing_workspace.pop("workspace_id")
        with pytest.raises(ValueError, match="workspace_id"):
            index.publish_shadow(
                index.identity.workspace_id,
                expected_epoch=batch.epoch,
                upserts=(),
                deletes=(),
                state=missing_workspace,
            )
        wrong_filesystem = dict(batch.state)
        wrong_filesystem["filesystem_identity"] = "other"
        with pytest.raises(ValueError, match="filesystem_identity"):
            index.publish_shadow(
                index.identity.workspace_id,
                expected_epoch=batch.epoch,
                upserts=(),
                deletes=(),
                state=wrong_filesystem,
            )


@pytest.mark.parametrize(
    "assignment",
    [
        "collection_generation = 'bad'",
        "git_generation = 'bad'",
        "git_generation = -2",
        "epoch = 9223372036854775807",
        "epoch = 9223372036854775806",
        "collection_generation = 1e999",
        "git_generation = 1e999",
        "watcher_continuous = 'bad'",
    ],
)
def test_malformed_counters_fall_back_instead_of_escaping(
    tmp_path: Path, assignment: str
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute(f"UPDATE workspace_state SET {assignment}")
        index.connection.commit()
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "invalid-index-state"
    assert result.code_digest == collect_source(root).code_digest


def test_persisted_row_verification_is_independent_of_select_order(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    _write(root, "b.py", "b\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute("PRAGMA reverse_unordered_selects = ON")
        _write(root, "0.py", "0\n")
        outcome = index.shadow_sync(root)
        assert outcome.equal is True and outcome.rows_inserted == 1


def test_linked_worktree_ignore_identity_uses_commondir_and_all_gitignores(
    tmp_path: Path,
) -> None:
    main = tmp_path / "main"
    main.mkdir()
    common_dir = main / ".git"
    common_dir.mkdir()
    git_dir = common_dir / "worktrees" / "wt"
    git_dir.mkdir(parents=True)
    (git_dir / "commondir").write_text("../..\n", encoding="utf-8")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {git_dir}\n", encoding="utf-8")
    assert si._git_dir(str(worktree)) == git_dir.resolve()
    assert si._git_common_dir(git_dir) == common_dir.resolve()
    (common_dir / "info").mkdir()
    exclude = common_dir / "info" / "exclude"
    exclude.write_text("*.tmp\n", encoding="utf-8")
    _write(worktree, ".gitignore", "build/\n")
    _write(worktree, "sub/.gitignore", "*.log\n")
    snapshot = SimpleNamespace(root=worktree, paths=[".gitignore", "sub/.gitignore"])
    first = si._git_ignore_token(str(worktree), snapshot)
    assert first is not None
    (worktree / "sub" / ".gitignore").write_text("*.bak\n", encoding="utf-8")
    second = si._git_ignore_token(str(worktree), snapshot)
    assert second is not None and second != first
    exclude.write_text("*.log\n", encoding="utf-8")
    third = si._git_ignore_token(str(worktree), snapshot)
    assert third is not None and third != second

    (worktree / ".git").write_bytes(b"\xff")
    assert si._git_dir(str(worktree)) is None


def test_versioned_cache_namespace_ignores_old_text_cache(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    current = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert current is not None and current.name.endswith(f".v{si.INDEX_SCHEMA_VERSION}.sqlite3")
    legacy = current.with_name(current.name.replace(f".v{si.INDEX_SCHEMA_VERSION}.sqlite3", ".sqlite3"))
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(b"legacy text-path cache")
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is not None and result.equal is True


@pytest.mark.skipif(os.name != "nt", reason="Windows extended path alias")
def test_windows_extended_paths_cannot_escape_cache_guard(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    source = root / "empty.py"
    source.write_bytes(b"")
    identity = wi.compute_workspace_identity(root)
    extended_source = Path("\\\\?\\" + str(source))
    with pytest.raises(IndexUnavailable):
        SourceIndex.open(identity, extended_source)
    assert source.stat().st_size == 0
    assert (
        wi.compute_workspace_identity(Path("\\\\?\\" + str(root))).canonical_root
        != identity.canonical_root
    )
    extended_cache = Path("\\\\?\\" + str(root / "cache"))
    result = run_shadow(root, cache_dir=extended_cache)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert not (root / "cache").exists()


def test_generation_exhaustion_falls_back_before_increment(tmp_path: Path) -> None:
    max_generation = 2**63 - 2
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute(
            "UPDATE workspace_state SET collection_generation = ?", (max_generation,)
        )
        index.connection.commit()
    _write(root, "b.py", "b\n")
    collection = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert collection.outcome is None and collection.fallback_reason == "invalid-index-state"

    root_git = tmp_path / "repo_git"
    root_git.mkdir()
    _write(root_git, "a.py", "a\n")
    with _index_for(root_git, _CACHE_PARENT) as index:
        index.shadow_sync(root_git)
        index.connection.execute(
            "UPDATE workspace_state SET git_generation = ?, git_head = 'previous-head'",
            (max_generation,),
        )
        index.connection.commit()
    git_gen = run_shadow(root_git, cache_dir=_CACHE_PARENT)
    assert git_gen.outcome is None and git_gen.fallback_reason == "invalid-index-state"


def test_nul_git_metadata_does_not_escape_shadow(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    (root / ".git").write_bytes(b"gitdir: x\x00x\n")
    assert si._git_dir(str(root)) is None
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert result.code_digest == collect_source(root).code_digest

    commondir_root = tmp_path / "commondir-repo"
    commondir_root.mkdir()
    _write(commondir_root, "a.py", "a\n")
    git_dir = commondir_root / ".git"
    git_dir.mkdir()
    (git_dir / "commondir").write_bytes(b"x\x00x")
    assert si._git_common_dir(git_dir) is None
    second = run_shadow(commondir_root, cache_dir=_CACHE_PARENT)
    assert second.outcome is not None


def test_blob_checksum_trigger_returns_strict_fallback(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute(
            "CREATE TRIGGER corrupt_checksum AFTER UPDATE OF content_sha256 "
            "ON source_entries BEGIN UPDATE source_entries "
            "SET content_sha256 = CAST(NEW.content_sha256 AS BLOB) "
            "WHERE workspace_id = NEW.workspace_id "
            "AND relative_path = NEW.relative_path; END"
        )
        index.connection.commit()
        _write(root, "a.py", "changed\n")
        with pytest.raises(IndexUnavailable, match="invalid-index-state"):
            index.shadow_sync(root)
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "invalid-index-state"
    assert result.code_digest == collect_source(root).code_digest


def test_publish_shadow_requires_expected_entries(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        batch = index.read_consistent_batch(index.identity.workspace_id)
        assert batch.state is not None
        with pytest.raises(ValueError, match="expected_entries"):
            index.publish_shadow(
                index.identity.workspace_id,
                expected_epoch=batch.epoch,
                upserts=(),
                deletes=(),
                state=batch.state,
            )


def test_missing_git_root_key_rejected_for_no_git_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as m:
        m.setattr(wi, "_git_boundary", lambda path: (None, False))
        root = tmp_path / "repo"
        root.mkdir()
        _write(root, "a.py", "a\n")
        with _index_for(root, _CACHE_PARENT) as index:
            index.shadow_sync(root)
            batch = index.read_consistent_batch(index.identity.workspace_id)
            assert batch.state is not None and batch.state["git_root"] is None
            state = dict(batch.state)
            state.pop("git_root")
            with pytest.raises(ValueError, match="git_root"):
                index.publish_shadow(
                    index.identity.workspace_id,
                    expected_epoch=batch.epoch,
                    upserts=(),
                    deletes=(),
                    state=state,
                    expected_entries=batch.entries,
                )


def test_ignored_and_nested_gitignore_rules_still_affect_identity(tmp_path: Path) -> None:
    root = tmp_path / "outer"
    root.mkdir()
    _write(root, ".gitignore", "one.txt\n")
    sub = root / "sub"
    sub.mkdir()
    _write(sub, ".gitignore", "*.log\n")
    outer_token = si._git_ignore_token(str(root), SimpleNamespace(root=root, paths=("a.py",)))
    assert outer_token is not None
    assert si._git_ignore_token(str(root), SimpleNamespace(root=root, paths=())) == outer_token
    _write(root, ".gitignore", "two.txt\n")
    changed_outer = si._git_ignore_token(str(root), SimpleNamespace(root=root, paths=()))
    assert changed_outer is not None and changed_outer != outer_token

    nested = si._git_ignore_token(str(root), SimpleNamespace(root=sub, paths=("a.py",)))
    assert nested is not None
    nested_via_root_snapshot = si._git_ignore_token(
        str(root), SimpleNamespace(root=root, paths=("a.py", "sub/one.txt"))
    )
    assert nested_via_root_snapshot is not None
    _write(sub, ".gitignore", "*.bak\n")
    changed_nested = si._git_ignore_token(str(root), SimpleNamespace(root=sub, paths=("a.py",)))
    assert changed_nested is not None and changed_nested != nested
    changed_via_root_snapshot = si._git_ignore_token(
        str(root), SimpleNamespace(root=root, paths=("a.py", "sub/one.txt"))
    )
    assert changed_via_root_snapshot is not None
    assert changed_via_root_snapshot != nested_via_root_snapshot


@pytest.mark.skipif(os.name != "nt", reason="Windows namespace/path aliases")
def test_volume_namespace_cache_path_is_rejected_not_reinterpreted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    fake_volume = Path(
        "\\\\?\\Volume{00000000-0000-0000-0000-000000000000}\\nonexistent\\cache"
    )
    assert wi.safe_cache_dir(root, cache_dir=fake_volume) is None
    result = run_shadow(root, cache_dir=fake_volume)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert list(cwd.iterdir()) == []
    identity = wi.compute_workspace_identity(root)
    with pytest.raises(IndexUnavailable, match="namespace"):
        SourceIndex.open(identity, fake_volume / "x.sqlite3")


@pytest.mark.skipif(os.name != "nt", reason="Windows extended path semantics")
def test_trailing_dot_workspace_is_distinct(tmp_path: Path) -> None:
    normal = tmp_path / "root"
    normal.mkdir()
    _write(normal, "a.py", "a\n")
    trailing = Path("\\\\?\\" + str(tmp_path / "root."))
    trailing.mkdir()
    _write(trailing, "one.py", "one\n")
    _write(trailing, "two.py", "two\n")
    assert not normal.samefile(trailing)
    assert wi.compute_workspace_identity(normal).workspace_id != wi.compute_workspace_identity(
        trailing
    ).workspace_id
    result = run_shadow(trailing, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert result.code_digest == collect_source(trailing).code_digest
    assert result.file_count == 2


@pytest.mark.skipif(os.name != "nt", reason="Windows extended path semantics")
def test_extended_git_root_digest_is_same_with_or_without_cache(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    gf.init_git(root)
    _write(root, "a.py", "a\n")
    _write(root, ".gitignore", "ignored.py\n")
    _write(root, "ignored.py", "ignored\n")
    _commit(root, "initial")
    extended = Path("\\\\?\\" + str(root))
    strict = collect_source(extended)
    assert strict.file_count == 3
    enabled = run_shadow(extended, cache_dir=_CACHE_PARENT)
    assert enabled.outcome is None and enabled.fallback_reason == "cache-path-unavailable"
    assert enabled.code_digest == strict.code_digest and enabled.file_count == strict.file_count
    disabled = run_shadow(extended, cache_dir=root / "cache")
    assert disabled.outcome is None and disabled.code_digest == strict.code_digest
    warm = run_shadow(extended, cache_dir=_CACHE_PARENT)
    assert warm.outcome is None and warm.code_digest == strict.code_digest


@pytest.mark.skipif(os.name != "nt", reason="NTFS timestamp range test")
def test_out_of_range_file_time_returns_strict_fallback(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    source = _write(root, "a.py", "a\n")
    try:
        os.utime(source, (10413792000, 10413792000))
    except (OSError, OverflowError):
        pytest.skip("filesystem rejects out-of-range timestamp")
    if os.lstat(source).st_mtime_ns <= 2**63 - 1:
        pytest.skip("filesystem clamped the timestamp")
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None
    assert result.fallback_reason == "unsupported-file-metadata"
    assert result.code_digest == collect_source(root).code_digest


def test_core_excludes_file_changes_ignore_identity(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    gf.init_git(root)
    external = tmp_path / "external-ignore"
    external.write_text("*.log\n", encoding="utf-8")
    config = subprocess.run(
        ["git", "-C", str(root), "config", "core.excludesFile", str(external)],
        capture_output=True,
        text=True,
        check=False,
    )
    if config.returncode != 0:
        pytest.skip("git config unavailable")
    snapshot = SimpleNamespace(root=root, paths=())
    first = si._git_ignore_token(str(root), snapshot)
    assert first is not None
    external.write_text("*.bak\n", encoding="utf-8")
    second = si._git_ignore_token(str(root), snapshot)
    assert second is not None and second != first


def test_open_rejects_git_root_and_nonregular_database_paths(tmp_path: Path) -> None:
    outer = tmp_path / "outer"
    outer.mkdir()
    gf.init_git(outer)
    root = outer / "workspace"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    assert identity.git_root == str(outer)
    with pytest.raises(IndexUnavailable, match="Git root"):
        SourceIndex.open(identity, outer / "outside-source.sqlite3")
    not_a_file = _CACHE_PARENT / "directory-as-database.sqlite3"
    not_a_file.mkdir(parents=True)
    with pytest.raises(IndexUnavailable, match="not a regular file"):
        SourceIndex.open(identity, not_a_file)


def test_state_bool_conversion_and_git_root_identity_mismatch(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute(
            "UPDATE workspace_state SET watcher_continuous = 1, watcher_overflowed = 0"
        )
        index.connection.commit()
        batch = index.read_consistent_batch(index.identity.workspace_id)
        assert batch.state is not None
        assert batch.state["watcher_continuous"] is True
        assert batch.state["watcher_overflowed"] is False
        index.connection.execute("UPDATE workspace_state SET git_root = 'OTHER'")
        index.connection.commit()
        with pytest.raises(IndexUnavailable, match="identity mismatch"):
            index.read_consistent_batch(index.identity.workspace_id)


def test_git_ignore_token_without_snapshot_handles_missing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "empty-home"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    subprocess.run(
        ["git", "-C", str(root), "config", "--unset", "core.excludesFile"],
        check=False,
        capture_output=True,
    )
    assert si._git_ignore_token(str(root)) is not None
    assert si._path_from_db(b"a.py") == "a.py"


def test_shadow_identity_recompute_failure_and_change_are_fallbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        original_identity = index.identity
        with monkeypatch.context() as m:
            m.setattr(si, "compute_workspace_identity", lambda path: replace(
                original_identity, workspace_id="other"
            ))
            with pytest.raises(IndexUnavailable, match="workspace-identity-changed"):
                index.shadow_sync(root)
        with monkeypatch.context() as m:
            def broken_identity(path):
                raise OSError("identity stat failed")

            m.setattr(si, "compute_workspace_identity", broken_identity)
            with pytest.raises(IndexUnavailable, match="workspace-identity-unavailable"):
                index.shadow_sync(root)


def test_publish_rejects_invalid_epoch_and_detects_ignored_state_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        batch = index.read_consistent_batch(index.identity.workspace_id)
        assert batch.state is not None
        with pytest.raises(IndexUnavailable, match="expected_epoch"):
            index.publish_shadow(
                index.identity.workspace_id,
                expected_epoch=-1,
                upserts=(),
                deletes=(),
                state=batch.state,
            )
        original_publish = index._publish_state

        def ignored_state(state):
            return None

        with monkeypatch.context() as m:
            m.setattr(index, "_publish_state", ignored_state)
            _write(root, "a.py", "changed\n")
            with pytest.raises(IndexUnavailable, match="post-write-verification-failed"):
                index.shadow_sync(root)
        index._publish_state = original_publish


def test_core_worktree_boundary_blocks_cache_inside_actual_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    gf.init_git(repo)
    (repo / "a.py").write_text("a\n", encoding="utf-8")
    pkg = repo / "pkg"
    pkg.mkdir()
    (repo / ".git").rename(pkg / ".git")
    subprocess.run(
        ["git", "-C", str(pkg), "config", "core.worktree", "../.."],
        check=True,
        capture_output=True,
    )
    top = subprocess.check_output(
        ["git", "-C", str(pkg), "rev-parse", "--show-toplevel"],
        text=True,
        encoding="utf-8",
    ).strip()
    assert Path(top).samefile(repo)
    identity = wi.compute_workspace_identity(pkg)
    assert identity.git_root is not None and Path(identity.git_root).samefile(repo)
    assert si._git_metadata_dir(pkg, identity.git_root) == (pkg / ".git").resolve()
    cache = repo / "cache"
    assert wi.safe_cache_dir(pkg, cache_dir=cache) is None
    assert wi.index_database_path(identity, root=pkg, cache_dir=cache) is None
    result = run_shadow(pkg, cache_dir=cache)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert not cache.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows unpaired surrogate filename")
def test_ignored_surrogate_directory_does_not_escape_shadow(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    gf.init_git(root)
    _write(root, "a.py", "A")
    _write(root, ".gitignore", "tmp/\n")
    first = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert first.outcome is not None and first.equal is True and first.outcome.epoch == 1
    try:
        bad = root / "tmp" / "bad_\ud800"
        bad.mkdir(parents=True)
        (bad / ".gitignore").write_text("*.py\n", encoding="utf-8")
    except (OSError, UnicodeError):
        pytest.skip("host cannot create unpaired surrogate filename")
    second = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert second.outcome is not None and second.equal is True and second.outcome.epoch == 1
    (bad / ".gitignore").write_text("*.txt\n", encoding="utf-8")
    third = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert third.outcome is not None and third.equal is True and third.outcome.epoch == 1
    assert collect_source(root).file_count == 2


def test_cache_path_with_nul_returns_fallback_without_raising(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    bad = Path(str(tmp_path / "external") + "\x00y")
    assert wi.safe_cache_dir(root, cache_dir=bad) is None
    result = run_shadow(root, cache_dir=bad)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    assert result.code_digest == collect_source(root).code_digest
    with pytest.raises(IndexUnavailable, match="unsafe-index-path"):
        SourceIndex.open(wi.compute_workspace_identity(root), bad / "x.sqlite3")


@pytest.mark.skipif(os.name != "nt", reason="NTFS junction test")
def test_junction_in_ignored_directory_is_not_scanned(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    gf.init_git(root)
    _write(root, "a.py", "a\n")
    _write(root, ".gitignore", "build/\n")
    (root / "build").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    junction = root / "build" / "vendor"
    created = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            f"New-Item -ItemType Junction -Path '{junction}' -Target '{outside}' | Out-Null",
        ],
        capture_output=True,
        text=True,
    )
    if created.returncode != 0:
        pytest.skip("cannot create a junction on this host")
    (outside / "forced.py").write_text("A", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(root), "add", "-f", "build/vendor/forced.py"],
        check=True,
        capture_output=True,
    )
    first = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert first.outcome is not None and first.equal is True and first.outcome.epoch == 1
    rule = outside / ".gitignore"
    rule.write_text("*.txt\n", encoding="utf-8")
    second = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert second.outcome is not None and second.equal is True
    assert second.outcome is not None
    assert second.outcome.epoch == first.outcome.epoch and second.outcome.state_written is False
    rule.write_text("*.py\n", encoding="utf-8")
    third = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert third.outcome is not None and third.equal is True
    assert third.outcome.epoch == first.outcome.epoch
    assert collect_source(root).paths == (".gitignore", "a.py", "build/vendor/forced.py")


def test_interrupted_old_initialization_rebuilds_as_usable_index(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    gf.init_git(root)
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.executescript(si._SCHEMA_SQL)
    connection.commit()
    connection.close()
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is not None and result.equal is True
    assert result.fallback_reason is None
    assert result.code_digest == collect_source(root).code_digest
    current = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert current is not None and current != database and current.is_file()
    again = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert again.outcome is not None and again.equal is True
    assert again.outcome.epoch == result.outcome.epoch


def test_default_global_git_ignore_sources_affect_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("a", encoding="utf-8")
    home = tmp_path / "home"
    (home / "xdg" / "git").mkdir(parents=True)
    (home / ".config" / "git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "empty-global"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    subprocess.run(
        ["git", "-C", str(root), "config", "--unset", "core.excludesFile"],
        check=False,
        capture_output=True,
    )
    snapshot = SimpleNamespace(root=root, paths=("a.py",))
    xdg_rule = home / "xdg" / "git" / "ignore"
    xdg_rule.write_text("*.txt\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg"))
    first = si._git_ignore_token(str(root), snapshot)
    xdg_rule.write_text("*.py\n", encoding="utf-8")
    second = si._git_ignore_token(str(root), snapshot)
    assert first is not None and second is not None and first != second
    monkeypatch.delenv("XDG_CONFIG_HOME")
    home_rule = home / ".config" / "git" / "ignore"
    home_rule.write_text("*.txt\n", encoding="utf-8")
    third = si._git_ignore_token(str(root), snapshot)
    home_rule.write_text("*.py\n", encoding="utf-8")
    fourth = si._git_ignore_token(str(root), snapshot)
    assert third is not None and fourth is not None and third != fourth


def test_pointer_path_and_invalid_pointer_are_rejected(tmp_path: Path) -> None:
    assert wi.index_current_pointer_path(Path("abc.db")) == Path("abc.db.current")
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None
    pointer = wi.index_current_pointer_path(database)
    pointer.write_text("missing.sqlite3", encoding="utf-8")
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    pointer.write_text("bad\x00.sqlite3", encoding="utf-8")
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    pointer.write_text(database.name, encoding="utf-8")
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    other = database.parent / "notes.txt"
    other.write_bytes(b"")
    pointer.write_text(other.name, encoding="utf-8")
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    assert other.read_bytes() == b""


def test_index_database_path_rejects_namespaced_or_unresolvable_identity(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    assert identity.canonical_root
    namespaced_root = replace(identity, canonical_root="\\\\?\\" + identity.canonical_root)
    assert wi.index_database_path(namespaced_root, root=root, cache_dir=_CACHE_PARENT) is None
    namespaced_git = replace(identity, git_root="\\\\?\\" + (identity.git_root or "x"))
    assert wi.index_database_path(namespaced_git, root=root, cache_dir=_CACHE_PARENT) is None
    # Use an absolute path so this still exercises the resolution failure.
    bad_git = replace(identity, git_root=str(root / "\x00bad"))
    assert wi.index_database_path(bad_git, root=root, cache_dir=_CACHE_PARENT) is None


@pytest.mark.parametrize("field", ["canonical_root", "git_root"])
def test_relative_workspace_input_is_normalized_but_relative_identity_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    monkeypatch.chdir(tmp_path)
    root = Path("repo")
    root.mkdir()
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None
    relative = replace(identity, **{field: "repo"})
    assert wi.index_database_path(relative, root=root, cache_dir=_CACHE_PARENT) is None
    with pytest.raises(IndexUnavailable, match="unsafe-index-path"), SourceIndex.open(relative, database):
        pytest.fail("direct open accepted a relative identity")
    assert not database.exists()


def test_git_common_dir_without_commondir_and_path_from_db_text(tmp_path: Path) -> None:
    git_dir = tmp_path / "plain-git"
    git_dir.mkdir()
    assert si._git_common_dir(git_dir) == git_dir
    assert si._path_from_db("a.py") == "a.py"


@pytest.mark.parametrize("assignment", ["rebuild_required = 2", "watcher_generation = 'bad'"])
def test_more_malformed_state_values_fall_back(
    tmp_path: Path, assignment: str
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:
        index.shadow_sync(root)
        index.connection.execute(f"UPDATE workspace_state SET {assignment}")
        index.connection.commit()
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "invalid-index-state"


def test_rebuild_helpers_cleanup_and_pointer_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with pytest.raises(IndexUnavailable, match="cache-path-unavailable"):
        si.rebuild_source_index(root, cache_dir=root / "cache")
    candidate = tmp_path / "rebuild.sqlite3"
    for suffix in ("", "-wal", "-shm"):
        Path(str(candidate) + suffix).write_bytes(b"x")
    si._remove_rebuild_files(candidate)
    assert not candidate.exists() and not Path(str(candidate) + "-wal").exists()

    default = tmp_path / "index.sqlite3"
    built = tmp_path / "index.rebuild.sqlite3"
    built.write_bytes(b"x")
    plan = si.RebuildPlan.capture(default, 80)

    def fail_replace(source, target):
        raise OSError("replace failed")

    with monkeypatch.context() as m:
        m.setattr(si.os, "replace", fail_replace)
        with pytest.raises(IndexUnavailable, match="rebuild-publish-failed"):
            si._publish_rebuild_pointer(plan, built)
    pointer = wi.index_current_pointer_path(default)
    assert not pointer.exists()
    assert not list(default.parent.glob("*.tmp"))


def test_state_construction_unicode_error_becomes_invalid_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with _index_for(root, _CACHE_PARENT) as index:

        def broken_state(*args, **kwargs):
            raise UnicodeError("invalid state label")

        with monkeypatch.context() as m:
            m.setattr(si, "_state_for_epoch", broken_state)
            with pytest.raises(IndexUnavailable, match="invalid-index-state"):
                index.shadow_sync(root)


def test_failed_initialization_rolls_back_schema_and_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    with monkeypatch.context() as m:
        m.setattr(si, "_SCHEMA_SQL", "CREATE TABLE rollback_probe (x); NOT SQL;")
        with pytest.raises(IndexUnavailable):
            _index_for(root, _CACHE_PARENT)
    assert run_shadow(root, cache_dir=_CACHE_PARENT).outcome is not None
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None
    connection = sqlite3.connect(database)
    assert connection.execute(
        "SELECT name FROM sqlite_master WHERE name = 'rollback_probe'"
    ).fetchone() is None
    connection.close()


def test_sqlite_connect_error_becomes_database_open_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None

    def fail_connect(*args, **kwargs):
        raise sqlite3.OperationalError("cannot open")

    with monkeypatch.context() as m:
        m.setattr(si.sqlite3, "connect", fail_connect)
        with pytest.raises(IndexUnavailable, match="database-open-failed"):
            _index_for(root, _CACHE_PARENT)


def test_git_probe_uncertainty_disables_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    monkeypatch.setattr(wi, "_run_git", lambda *args, **kwargs: None)
    identity = wi.compute_workspace_identity(root)
    assert identity.git_probe_uncertain is True
    assert wi.safe_cache_dir(root, cache_dir=_CACHE_PARENT) is None
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "cache-path-unavailable"
    with pytest.raises(IndexUnavailable, match="uncertain"):
        SourceIndex.open(identity, _CACHE_PARENT / "not-a-db.sqlite3")


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only pointer semantics")
def test_readonly_pointer_rebuild_failures_do_not_accumulate_candidates(
    tmp_path: Path,
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    first = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert first.outcome is not None and first.equal is True
    identity = wi.compute_workspace_identity(root)
    default = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert default is not None
    default.write_bytes(b"broken 1")
    recovered = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert recovered.outcome is not None and recovered.equal is True
    current = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert current is not None and current != default
    current.write_bytes(b"broken 2")
    pointer = wi.index_current_pointer_path(default)
    original_mode = pointer.stat().st_mode
    pointer.chmod(stat_module.S_IREAD)
    try:
        for _ in range(2):
            failed = run_shadow(root, cache_dir=_CACHE_PARENT)
            assert failed.outcome is None
            assert failed.fallback_reason == "rebuild-publish-failed"
            assert [
                path
                for path in default.parent.glob(
                    f"{identity.workspace_id}.v*.rebuild-*.sqlite3"
                )
                if path != current
            ] == []
    finally:
        pointer.chmod(original_mode)
    repaired = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert repaired.outcome is not None and repaired.equal is True


def test_rebuild_conflict_does_not_overwrite_changed_pointer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    first = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert first.outcome is not None
    identity = wi.compute_workspace_identity(root)
    default = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert default is not None
    default.write_bytes(b"broken database")
    pointer = wi.index_current_pointer_path(default)
    original_publish = si._publish_rebuild_pointer

    def pause_then_publish(plan: si.RebuildPlan, candidate: Path) -> None:
        pointer.write_text("changed-during-build", encoding="utf-8")
        original_publish(plan, candidate)

    with monkeypatch.context() as m:
        m.setattr(si, "_publish_rebuild_pointer", pause_then_publish)
        result = run_shadow(root, cache_dir=_CACHE_PARENT)
    assert result.outcome is None and result.fallback_reason == "rebuild-conflict"
    assert pointer.read_text(encoding="utf-8") == "changed-during-build"
    assert list(default.parent.glob(f"{identity.workspace_id}.v*.rebuild-*.sqlite3")) == []


def test_hidden_nested_gitignore_found_without_visible_subdir_files(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    gf.init_git(root)
    _write(root, "a.py", "a\n")
    (root / ".git" / "info" / "exclude").write_text(".gitignore\n", encoding="utf-8")
    sub = root / "sub"
    sub.mkdir()
    (sub / "one.txt").write_text("one\n", encoding="utf-8")
    rule = sub / ".gitignore"
    rule.write_text("*.txt\n", encoding="utf-8")
    snapshot = SimpleNamespace(root=root, paths=("a.py",))
    first = si._git_ignore_token(str(root), snapshot)
    rule.write_text("one.txt\n", encoding="utf-8")
    second = si._git_ignore_token(str(root), snapshot)
    assert first is not None and second is not None and first != second


def test_pointer_invalid_bytes_size_directory_and_dangling_candidate(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _write(root, "a.py", "a\n")
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT)
    assert database is not None
    pointer = wi.index_current_pointer_path(database)
    pointer.write_bytes(b"\xff")
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    pointer.write_bytes(b"x" * 5000)
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    pointer.unlink()
    pointer.mkdir()
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
    pointer.rmdir()
    dangling = f"{identity.workspace_id}.v{si.INDEX_SCHEMA_VERSION}.rebuild-{'a' * 32}.sqlite3"
    pointer.write_text(dangling, encoding="utf-8")
    assert wi.index_database_path(identity, root=root, cache_dir=_CACHE_PARENT) is None
