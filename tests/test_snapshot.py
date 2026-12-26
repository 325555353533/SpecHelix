"""PR-02: one read-only operation collects the source tree exactly once."""

from __future__ import annotations

import time as real_time
from pathlib import Path

import golden_fixtures as gf
import pytest
from conftest import cdir, make_verified

import spechelix.snapshot as snapshot_module
from spechelix import cli
from spechelix import service as service_module
from spechelix.evaluation import evaluate_change
from spechelix.fingerprint import (
    SourceUnstableError,
    bind_change,
    collect_source,
    compute_fingerprint,
    fingerprint_diagnostics,
    git_snapshot,
    hash_source_tree,
    list_source_files,
)
from spechelix.service import SpecHelix
from spechelix.snapshot import ReadScope


def _install_collect_counter(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls = [0]
    original = snapshot_module.collect_source

    def spy(root: Path, **kwargs):
        calls[0] += 1
        return original(root, **kwargs)

    monkeypatch.setattr(snapshot_module, "collect_source", spy)
    return calls


def test_collect_source_and_bind_change_match_legacy_entry_points(svc: SpecHelix) -> None:
    svc.new_change("snap-one", "Snapshot one", track="light", capabilities=["auth"], author="Alice")
    cdir_path = cdir(svc.root, "snap-one")
    manifest = svc.ws.read_manifest(cdir_path)

    source = collect_source(svc.root)
    assert source.root == svc.root.resolve()
    assert source.paths == tuple(list_source_files(svc.root))
    assert source.file_count == len(source.paths)
    assert source.code_digest == hash_source_tree(svc.root)[0]
    assert source.git_context.to_dict() == git_snapshot(svc.root)

    bound = bind_change(source, cdir_path, manifest)
    legacy = compute_fingerprint(svc.root, cdir_path, manifest)
    assert bound == legacy
    assert bound.to_dict() == legacy.to_dict()

    # bind_change still re-reads the per-change inputs: one changed file changes
    # only the binding digest, not source.code_digest.
    (cdir_path / "proposal.md").write_text(
        (cdir_path / "proposal.md").read_text(encoding="utf-8") + "\nChanged line.\n",
        encoding="utf-8",
    )
    bound_again = bind_change(source, cdir_path, manifest)
    assert bound_again.code_digest == bound.code_digest
    assert bound_again.digest != bound.digest


def test_check_status_next_collect_source_once_for_zero_one_and_twenty(
    svc: SpecHelix,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    calls = _install_collect_counter(monkeypatch)

    # Zero valid active changes: no scan.
    assert svc.check() == [] and calls[0] == 0
    assert svc.status()["active_changes"] == [] and calls[0] == 0

    # One change: one scan.
    svc.new_change("snap-00", "Snapshot 00", track="light", capabilities=["auth"], author="Alice")
    calls[0] = 0
    one = svc.check()
    assert len(one) == 1 and calls[0] == 1

    # Twenty active changes: still one scan for check / status / next.
    for index in range(1, 20):
        svc.new_change(
            f"snap-{index:02}",
            f"Snapshot {index:02}",
            track="light",
            capabilities=["auth"],
            author="Alice",
        )
    calls[0] = 0
    normal = svc.check()
    assert len(normal) == 20 and calls[0] == 1

    calls[0] = 0
    status = svc.status()
    assert len(status["active_changes"]) == 20 and calls[0] == 1

    calls[0] = 0
    assert cli.main(["-C", str(svc.root), "next", "--json"]) == 0
    capsys.readouterr()
    assert calls[0] == 1

    calls[0] = 0
    trace = svc.trace("snap-00")
    assert trace["change"]["id"] == "snap-00" and calls[0] == 1

    # Explicit ReadScope exposes the same request/collection counts.
    shared_scope = ReadScope(svc.ws, mode="strict")
    calls[0] = 0
    shared = svc.check(scope=shared_scope)
    assert calls[0] == 1
    assert shared_scope.source_collections == 1
    assert shared_scope.source_requests == 20
    assert [r.to_dict() for r in shared] == [r.to_dict() for r in normal]

    # A scope is single-use and bound to its own workspace; reusing it after
    # source changes must not return the earlier green result.
    with pytest.raises(ValueError, match="single-use"):
        svc.check(scope=shared_scope)
    other_root = tmp_path / "other-workspace"
    other_root.mkdir()
    other = SpecHelix.init(other_root, project="other", agent="generic")
    with pytest.raises(ValueError, match="different workspace"):
        svc.check(scope=ReadScope(other.ws, mode="strict"))
    # A finished query's snapshot is closed, so the evaluator itself refuses
    # to accept the scope after check() returned.
    with pytest.raises(RuntimeError, match="not active"):
        evaluate_change(svc.ws, "snap-00", scope=shared_scope)

    # Verification-only per-change fallback restores the old 20-scan route and
    # produces the same reports.
    fallback_scope = ReadScope(svc.ws, mode="strict", per_change_fallback=True)
    calls[0] = 0
    fallback = svc.check(scope=fallback_scope)
    assert calls[0] == 20
    assert fallback_scope.source_collections == 20
    assert [r.to_dict() for r in fallback] == [r.to_dict() for r in normal]


def test_git_top_level_and_ls_files_once_for_twenty_changes(tmp_path: Path) -> None:
    root = tmp_path / "snapshot-git"
    root.mkdir()
    svc = SpecHelix.init(root, project="snapshot-git", agent="generic")
    gf.init_git(root)
    for index in range(20):
        svc.new_change(
            f"git-{index:02}",
            f"Git snapshot {index:02}",
            track="light",
            capabilities=["auth"],
            author="Alice",
        )

    with gf.isolated_git_environment(), fingerprint_diagnostics() as diag:
        reports = svc.check()
    assert len(reports) == 20
    data = diag.to_dict()
    assert data["git_subcommands"]["top_level_probe"] == 1
    assert data["git_subcommands"]["ls_files"] == 1
    assert data["git_subprocess_count"] == 5


def test_two_queries_reread_evidence_and_task_state(svc: SpecHelix) -> None:
    make_verified(svc, "snap-a", track="standard", capability="auth", req_id="FR-001", author="Alice")
    make_verified(svc, "snap-b", track="standard", capability="auth", req_id="FR-002", author="Alice")

    first = svc.check()
    assert [r.id for r in first] == ["snap-a", "snap-b"]
    assert all(r.verified for r in first)

    # Corrupting snap-b's report is observed on the next independent query;
    # snap-a remains verified.
    report = cdir(svc.root, "snap-b") / "evidence" / "reports" / "tests.json"
    original = report.read_bytes()
    report.write_bytes(b'{"schema_version": 1, "tests_run": 0}\n')
    second = svc.check()
    state = {r.id: r for r in second}
    assert state["snap-a"].verified is True
    assert state["snap-b"].verified is False
    assert "invalid-evidence" in {issue.code for issue in state["snap-b"].issues}
    report.write_bytes(original)

    assert all(r.verified for r in svc.check())

    # Reopening a task is also re-read on the next query.
    svc.set_task("snap-a", "T001", done=False)
    third = svc.check()
    state = {r.id: r for r in third}
    assert state["snap-a"].tasks_done() == 0
    assert state["snap-b"].tasks_done() == 1
    assert state["snap-a"].verified is False
    assert state["snap-b"].verified is True


def test_gate_change_in_one_change_does_not_stale_another(svc: SpecHelix) -> None:
    make_verified(svc, "gate-a", track="standard", capability="auth", req_id="FR-001", author="Alice")
    make_verified(svc, "gate-b", track="standard", capability="auth", req_id="FR-002", author="Alice")

    gates_b = cdir(svc.root, "gate-b") / "gates.json"
    gates_b.write_text(gates_b.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    reports = {report.id: report for report in svc.check()}
    assert reports["gate-a"].verified is True
    assert reports["gate-b"].verified is False
    assert "evidence-stale" in {issue.code for issue in reports["gate-b"].issues}
    assert reports["gate-b"].gate_statuses[0].state == "stale"


def test_shared_scope_retries_once_when_a_file_vanishes_during_collection(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_verified(svc, "retry-one", track="standard", capability="auth", req_id="FR-001", author="Alice")
    import spechelix.fingerprint as fingerprint_module

    original_hash = fingerprint_module._hash_file_for_snapshot
    raised = [0]

    def flaky(path: Path):
        if path.name == "check.py" and raised[0] == 0:
            raised[0] += 1
            raise SourceUnstableError("simulated vanish: check.py")
        return original_hash(path)

    monkeypatch.setattr(fingerprint_module, "_hash_file_for_snapshot", flaky)
    scope = ReadScope(svc.ws, mode="strict")
    reports = svc.check(scope=scope)
    assert reports[0].verified is True
    assert scope.source_requests == 1
    assert scope.source_attempts == 2
    assert scope.source_retries == 1
    assert scope.source_collections == 1
    assert "simulated vanish" in scope.last_retry_reason
    assert raised[0] == 1


def test_shared_scope_reports_reason_if_source_stays_unstable(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc.new_change("retry-two", "Retry twice", track="light", capabilities=["auth"], author="Alice")
    (svc.root / "check.py").write_text("print('ok')\n", encoding="utf-8")
    from spechelix import fingerprint as fingerprint_module

    original_hash = fingerprint_module._hash_file_for_snapshot
    attempts = [0]

    def always_missing(path: Path):
        if path.name == "check.py":
            attempts[0] += 1
            raise SourceUnstableError("vanished again: check.py")
        return original_hash(path)

    monkeypatch.setattr(fingerprint_module, "_hash_file_for_snapshot", always_missing)
    with pytest.raises(SourceUnstableError, match="after one retry"):
        svc.check()
    assert attempts[0] == 2


def test_default_check_does_not_read_timers_but_diagnostics_do(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc.new_change("timers-off", "Timers off", track="light", capabilities=["auth"], author="Alice")

    class TrackingClock:
        def __init__(self) -> None:
            self.perf_counter_calls = 0
            self.perf_counter_ns_calls = 0

        def perf_counter(self) -> float:
            self.perf_counter_calls += 1
            return real_time.perf_counter()

        def perf_counter_ns(self) -> int:
            self.perf_counter_ns_calls += 1
            return real_time.perf_counter_ns()

        def __getattr__(self, name: str):
            return getattr(real_time, name)

    clock = TrackingClock()
    monkeypatch.setattr(snapshot_module, "time", clock)
    monkeypatch.setattr(service_module, "time", clock)
    svc.check()
    assert clock.perf_counter_calls == 0
    assert clock.perf_counter_ns_calls == 0

    with fingerprint_diagnostics() as diag:
        svc.check()
    assert clock.perf_counter_ns_calls >= 1
    assert "total" in diag.timings_ms


def test_symlink_vanish_is_an_unstable_source_signal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spechelix import fingerprint as fingerprint_module

    link = tmp_path / "link"
    link.write_text("placeholder", encoding="utf-8")
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == link)

    def vanished_readlink(path):
        raise FileNotFoundError("link vanished")

    monkeypatch.setattr(fingerprint_module.os, "readlink", vanished_readlink)
    with pytest.raises(SourceUnstableError, match="vanished during collection"):
        fingerprint_module._hash_file_for_snapshot(link)
