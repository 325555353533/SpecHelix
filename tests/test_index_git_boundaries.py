"""PR-04: real Git worktree aliases and index/ignore metadata (review 7)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import golden_fixtures as gf
import pytest

from spechelix import source_index as si
from spechelix import workspace_identity as wi
from spechelix.fingerprint import collect_source


@pytest.fixture
def repo(tmp_path: Path, index_git_env: None) -> Path:
    root = tmp_path / "repo"
    gf.init_git(root)
    (root / "a.py").write_bytes(b"a\n")
    return root


def _git(root: Path, *args: str) -> str:
    # Keep the caller's GIT_INDEX_FILE when exercising the custom index.
    return subprocess.check_output(
        ["git", "-C", str(root), *args], timeout=20, encoding="utf-8"
    ).strip()


def _junction(link: Path, target: Path) -> None:
    if os.name != "nt":
        pytest.skip("requires an NTFS directory junction")
    subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "New-Item -ItemType Junction -Path $env:TEST_LINK -Target $env:TEST_TARGET "
            "-ErrorAction Stop | Out-Null",
        ],
        env={**os.environ, "TEST_LINK": str(link), "TEST_TARGET": str(target)},
        check=True,
        timeout=20,
    )
    assert link.samefile(target)


def _sync(root: Path, cache: Path) -> si.IndexBatch:
    strict = collect_source(root)
    with si.open_source_index(root, cache_dir=cache) as index:
        result = index.shadow_sync(root)
        assert result.equal and result.code_digest == strict.code_digest
        batch = index.read_consistent_batch(index.identity.workspace_id)
    assert batch.state is not None and batch.epoch == result.epoch
    assert set(batch.entry_map()) == set(strict.paths)
    return batch


@pytest.mark.parametrize("layout", ["empty", "tracked", "force-added", "redirected"])
def test_cache_reachable_from_worktree_is_never_written(
    repo: Path, monkeypatch: pytest.MonkeyPatch, layout: str
) -> None:
    cache = repo.parent / "outside"
    cache.mkdir()
    monkeypatch.setenv(wi.CACHE_ENV, str(cache))
    identity = wi.compute_workspace_identity(repo)
    db = wi.index_database_path(identity, root=repo)
    assert db is not None
    visible = cache
    if layout == "redirected":
        # The two roots are disjoint; their children can still meet.
        visible = repo.parent / "shared-target"
        visible.mkdir()
        _junction(db.parent, visible)
    _junction(repo / "vendor", visible)
    if layout != "empty":
        db.parent.mkdir(exist_ok=True)
        db.touch()
        rel = f"vendor/{db.resolve().relative_to(visible).as_posix()}"
        if layout == "force-added":
            (repo / ".gitignore").write_bytes(b"vendor/\n")
            _git(repo, "add", "-f", rel)
        else:
            _git(repo, "add", rel)
        assert db.samefile(repo / rel)
        assert _git(repo, "ls-files", "--", rel) == rel
    gf.git_add_commit(repo, "base")
    before = collect_source(repo)
    assert _git(repo, "status", "--porcelain") == ""
    if layout != "redirected":
        assert wi.safe_cache_dir(repo) is None
        assert wi.index_database_path(identity, root=repo) is None
    for _ in range(2):
        result = si.run_shadow(repo)
        assert result.outcome is None and result.fallback_reason
        assert (result.code_digest, result.file_count) == (before.code_digest, before.file_count)
    with pytest.raises(si.IndexUnavailable):
        si.rebuild_source_index(repo)
    with pytest.raises(si.IndexUnavailable), si.SourceIndex.open(identity, db):
        pytest.fail("direct open must reject a database aliased into the worktree")
    if layout == "empty":
        assert not list(cache.iterdir())
    else:
        assert db.read_bytes() == b"" and list(db.parent.iterdir()) == [db]
    assert collect_source(repo) == before
    assert _git(repo, "status", "--porcelain") == ""


def test_disjoint_git_worktree_does_not_hide_source_alias(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, cache = repo.parent / "src", repo.parent / "cache"
    source.mkdir()
    cache.mkdir()
    (source / "a.py").write_bytes(b"x")
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(repo))
    identity = wi.compute_workspace_identity(source)
    assert Path(identity.git_root).samefile(repo)
    db = wi.index_database_path(identity, root=source, cache_dir=cache)
    assert db is not None
    db.parent.mkdir()
    db.touch()
    _junction(source / "vendor", cache)
    before = collect_source(source)
    assert wi.safe_cache_dir(source, cache_dir=cache) is None
    with pytest.raises(si.IndexUnavailable):
        si.SourceIndex.open(identity, db)
    with pytest.raises(si.IndexUnavailable):
        si.rebuild_source_index(source, cache_dir=cache)
    result = si.run_shadow(source, cache_dir=cache)
    assert result.outcome is None and result.fallback_reason
    assert (result.code_digest, result.file_count) == (before.code_digest, before.file_count)
    assert db.read_bytes() == b"" and list(db.parent.iterdir()) == [db]
    assert collect_source(source) == before


def test_custom_git_index_changes_persisted_identity(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gf.git_add_commit(repo, "base")
    cache = repo.parent / "cache"
    custom = repo.parent / "custom.index"
    monkeypatch.setenv("GIT_INDEX_FILE", str(custom))
    _git(repo, "read-tree", "HEAD")
    actual = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    assert actual.samefile(custom)
    tokens = []
    for flag, expected in (("--assume-unchanged", "h a.py"), ("--no-assume-unchanged", "H a.py")):
        _git(repo, "update-index", flag, "a.py")
        assert _git(repo, "ls-files", "-v") == expected
        batch = _sync(repo, cache)
        tokens.append(batch.state["git_index_identity"])
        assert tokens[-1] == si._stat_token(actual)
    assert tokens[0] != tokens[1] and batch.epoch == 2


@pytest.mark.parametrize("relative", [False, True], ids=["absolute", "relative"])
def test_excludes_config_uses_actual_git_context(repo: Path, relative: bool) -> None:
    pkg = repo / "pkg"
    pkg.mkdir()
    (repo / ".git").rename(pkg / ".git")
    _git(pkg, "config", "core.worktree", "../..")
    assert Path(_git(pkg, "rev-parse", "--show-toplevel")).samefile(repo)
    rule = repo.parent / "excludes"
    _git(pkg, "config", "core.excludesFile", "../excludes" if relative else rule.as_posix())
    (pkg / "x.py").write_bytes(b"x\n")
    tokens = []
    for pattern in ("*.txt", "one.txt"):
        rule.write_text(pattern + "\n", encoding="utf-8")
        assert pattern in _git(pkg, "check-ignore", "-v", "one.txt")
        batch = _sync(pkg, repo.parent / "cache")
        tokens.append(batch.state["git_ignore_identity"])
    assert None not in tokens and tokens[0] != tokens[1] and batch.epoch == 2


def test_visible_junction_contributes_hidden_ignore_rules(repo: Path) -> None:
    outside = repo.parent / "outside"
    outside.mkdir()
    _junction(repo / "sub", outside)
    (repo / ".git" / "info" / "exclude").write_bytes(b".gitignore\n")
    (outside / "a.py").touch()
    (outside / "one.txt").touch()
    tokens = set()
    for epoch, pattern in enumerate(("*.txt", "one.txt", "two.txt"), start=1):
        (outside / ".gitignore").write_text(pattern + "\n", encoding="utf-8")
        name = "two.txt" if epoch == 3 else "one.txt"
        assert f"sub/.gitignore:1:{pattern}" in _git(repo, "check-ignore", "-v", f"sub/{name}")
        batch = _sync(repo, repo.parent / "cache")
        assert batch.epoch == epoch
        assert ("sub/one.txt" in batch.entry_map()) == (epoch == 3)
        assert "sub/a.py" in batch.entry_map() and "sub/.gitignore" not in batch.entry_map()
        tokens.add(batch.state["git_ignore_identity"])
    assert None not in tokens and len(tokens) == 3


def test_visible_aliases_apply_their_own_parent_ignore_rules(repo: Path) -> None:
    outside = repo.parent / "outside"
    sub = outside / "sub"
    sub.mkdir(parents=True)
    for path in ("aa", "bb"):
        _junction(repo / path, outside)
    (repo / ".git" / "info" / "exclude").write_bytes(b".gitignore\n")
    (sub / "test.txt").touch()
    (sub / "x.py").touch()
    for ignored, visible in (("aa", "bb"), ("bb", "aa")):
        (repo / ".gitignore").write_bytes(f"/{ignored}/sub/\n".encode())
        tokens = set()
        for rule in ("*.txt", "test.txt"):
            (sub / ".gitignore").write_bytes(f"{rule}\n".encode())
            match = _git(repo, "check-ignore", "-v", f"{visible}/sub/test.txt")
            assert f"{visible}/sub/.gitignore:1:{rule}" in match
            batch = _sync(repo, repo.parent / "cache")
            assert f"{visible}/sub/x.py" in batch.entry_map()
            assert f"{ignored}/sub/x.py" not in batch.entry_map()
            tokens.add(batch.state["git_ignore_identity"])
        assert len(tokens) == 2


@pytest.mark.parametrize("step", ["index", "info/exclude", "config", "check-ignore"])
def test_metadata_probe_failure_returns_strict_without_publish(
    repo: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    cache = repo.parent / "cache"
    (repo / "sub").mkdir()
    strict = collect_source(repo)
    original = si._run_git

    def fail_one(context, args, **kwargs):
        if args[0] == step or ("--git-path" in args and args[-1] == step):
            return None
        return original(context, args, **kwargs)

    monkeypatch.setattr(si, "_run_git", fail_one)
    result = si.run_shadow(repo, cache_dir=cache)
    assert result.fallback_reason == "git-metadata-unavailable" and result.outcome is None
    assert (result.code_digest, result.file_count) == (strict.code_digest, strict.file_count)
    with si.open_source_index(repo, cache_dir=cache) as index:
        batch = index.read_consistent_batch(index.identity.workspace_id)
        assert batch.epoch == 0 and batch.entries == ()


def test_unreadable_directory_disables_persistent_cache(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = repo.parent / "cache"
    folder = repo / "sub"
    folder.mkdir()
    original = os.scandir

    def blocked(path):
        if path == folder:
            raise PermissionError("cannot enumerate aliases")
        return original(path)

    monkeypatch.setattr(os, "scandir", blocked)
    assert wi.safe_cache_dir(repo, cache_dir=cache) is None
    assert not cache.exists()
