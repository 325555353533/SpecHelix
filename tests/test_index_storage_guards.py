"""PR-04: reject unbound index targets and keep damaged pointer reads bounded."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import golden_fixtures as gf
import pytest

from spechelix import source_index as si
from spechelix import workspace_identity as wi
from spechelix.fingerprint import collect_source


@pytest.fixture
def storage(tmp_path_factory: pytest.TempPathFactory, index_git_env: None) -> tuple[Path, Path, Path]:
    # Short sibling paths leave room for versioned rebuild names on Windows.
    temp = tmp_path_factory.mktemp("guard")
    root, cache = temp / "repo", temp / "cache"
    gf.init_git(root)
    (root / "app.py").write_bytes(b"x = 1\n")
    identity = wi.compute_workspace_identity(root)
    database = wi.index_database_path(identity, root=root, cache_dir=cache)
    assert database is not None
    database.parent.mkdir(parents=True, exist_ok=True)
    return root, cache, database


def _assert_rejected_without_writes(root: Path, cache: Path, target: Path) -> None:
    before = target.read_bytes()
    assert list(target.parent.glob(target.name + "*")) == [target]
    strict = collect_source(root)
    with pytest.raises(si.IndexUnavailable):
        si.open_source_index(root, cache_dir=cache).close()
    assert target.read_bytes() == before
    assert list(target.parent.glob(target.name + "*")) == [target]

    # A safe rebuild can change the pointer, but must leave the old target alone.
    result = si.run_shadow(root, cache_dir=cache)
    assert target.read_bytes() == before
    assert list(target.parent.glob(target.name + "*")) == [target]
    assert result.code_digest == strict.code_digest and result.file_count == strict.file_count
    if result.outcome is None:
        assert result.fallback_reason and result.equal is None
    else:
        assert result.equal is True and result.fallback_reason is None
        with si.open_source_index(root, cache_dir=cache) as index:
            assert index.path != target
            batch = index.read_consistent_batch(index.identity.workspace_id)
            assert batch.state is not None and batch.epoch == result.outcome.epoch
            assert si.code_digest_from_entries(batch.entries) == strict.code_digest


@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "foreign-db",
        "foreign-wal",
        "absent-state",
        "wrong-root",
        "bad-epoch",
        "foreign-entries",
        "bad-checksum",
        "schema-mismatch",
    ],
)
def test_published_target_must_be_bound(
    storage: tuple[Path, Path, Path], case: str
) -> None:
    root, cache, database = storage
    target = database.with_name(f"{database.stem}.rebuild-{'a' * 32}.sqlite3")
    if case == "empty":
        target.touch()
    else:
        source = root
        if case in ("foreign-db", "foreign-wal"):
            source = root.parent / "other"
            gf.init_git(source)
            (source / "other.py").write_bytes(b"z = 1\n")
        with si.open_source_index(source, cache_dir=cache) as index:
            assert index.shadow_sync(source).equal
            original = index.path
        shutil.copyfile(original, target)
        if case == "foreign-wal":
            # The standalone WAL-mode file has no sidecars. Even mode=ro
            # alone would leave -wal and -shm files in this directory.
            wi.index_current_pointer_path(database).write_bytes(target.name.encode("ascii"))
            _assert_rejected_without_writes(root, cache, target)
            return
        with closing(sqlite3.connect(target)) as db:
            # A write-mode open that flips DELETE to WAL is already a mutation.
            assert db.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
            if case == "absent-state":
                db.execute("DELETE FROM workspace_state")
            elif case == "wrong-root":
                db.execute("UPDATE workspace_state SET canonical_root='wrong'")
            elif case == "bad-epoch":
                db.execute("UPDATE workspace_state SET epoch=-1")
            elif case == "foreign-entries":
                db.execute("UPDATE source_entries SET workspace_id='other'")
            elif case == "bad-checksum":
                db.execute("UPDATE source_entries SET content_sha256='not-a-digest'")
            elif case == "schema-mismatch":
                db.execute("UPDATE workspace_state SET index_schema_version=0")
            db.commit()
    wi.index_current_pointer_path(database).write_bytes(target.name.encode("ascii"))
    _assert_rejected_without_writes(root, cache, target)


@pytest.mark.parametrize("kind", ["table", "view"])
def test_v0_objects_are_preserved(storage: tuple[Path, Path, Path], kind: str) -> None:
    root, cache, database = storage
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        if kind == "table":
            db.execute("CREATE TABLE legacy(payload TEXT)")
            db.execute("INSERT INTO legacy VALUES ('untouched')")
        else:
            db.execute("CREATE VIEW legacy AS SELECT 'untouched' AS payload")
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (0,)

    _assert_rejected_without_writes(root, cache, database)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert db.execute("PRAGMA user_version").fetchone() == (0,)
        assert db.execute("SELECT payload FROM legacy").fetchall() == [("untouched",)]


def test_pointer_read_bound(
    storage: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, cache, database = storage
    pointer = wi.index_current_pointer_path(database)
    strict = collect_source(root)
    original_open = Path.open

    # Verify the actual read size, without machine-dependent memory thresholds.
    def checked_open(path: Path, *args, **kwargs):
        stream = original_open(path, *args, **kwargs)
        if path == pointer and "r" in stream.mode:
            read = stream.read
            consumed = 0

            def checked_read(size: int = -1) -> bytes:
                nonlocal consumed
                assert 0 <= size <= 4097 - consumed
                data = read(size)
                consumed += len(data)
                return data

            stream.read = checked_read
        return stream

    monkeypatch.setattr(Path, "open", checked_open)
    for size in (4097, 16 * 1024 * 1024):
        with pointer.open("wb") as stream:
            stream.truncate(size)
        result = si.run_shadow(root, cache_dir=cache)
        assert wi._read_pointer_state(pointer) == ("oversize", b"")
        assert result.outcome is None and result.fallback_reason
        assert result.code_digest == strict.code_digest and result.file_count == strict.file_count
        with pytest.raises(si.IndexUnavailable):
            si.rebuild_source_index(root, cache_dir=cache)
        assert pointer.stat().st_size == size and not database.exists()

    pointer.write_bytes(b"a" * 4096)
    assert wi._read_pointer_state(pointer) == ("file", b"a" * 4096)


@pytest.mark.parametrize("alias", ["pointer", "target"])
def test_hardlinked_pointer_or_target_disables_index(
    storage: tuple[Path, Path, Path], alias: str
) -> None:
    root, cache, database = storage
    # Start with a real published target so a bad filename cannot explain rejection.
    assert si.rebuild_source_index(root, cache_dir=cache).equal
    pointer = wi.index_current_pointer_path(database)
    target = pointer.with_name(pointer.read_text(encoding="utf-8").strip())
    source_alias = root / "external-copy"
    source_alias.hardlink_to(pointer if alias == "pointer" else target)
    before = source_alias.read_bytes()
    snapshot = collect_source(root)
    result = si.run_shadow(root, cache_dir=cache)
    assert result.outcome is None and result.fallback_reason
    assert result.code_digest == snapshot.code_digest and result.file_count == snapshot.file_count
    assert source_alias.read_bytes() == before
