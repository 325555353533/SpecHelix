"""Branch-coverage tests for service.py locks, creation, status and reviews."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from conftest import cdir, populate_single, set_tasks

from spechelix import service as service_module
from spechelix.capture import StreamCaptureResult
from spechelix.errors import HelixError
from spechelix.runner import CommandOutcome
from spechelix.service import SpecHelix, _dir_hashes


def _lock_path(svc: SpecHelix, name: str = "archive.lock") -> Path:
    return svc.ws.helix_dir / "locks" / name


def test_dir_hashes_missing_directory(tmp_path: Path) -> None:
    assert _dir_hashes(tmp_path / "does-not-exist") == {}


def test_change_lock_unreadable_existing_lock(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = _lock_path(svc, "clash.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("{}", encoding="utf-8")
    original_read_text = Path.read_text

    def unreadable(self: Path, *args, **kwargs):
        if self == lock:
            raise OSError("lock is unreadable")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", unreadable)
    with pytest.raises(HelixError, match="lock file is unreadable"):
        with svc._change_lock("clash", "test"):
            pass


def test_change_lock_os_open_error(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_open(*args, **kwargs):
        raise OSError("no file handles")

    monkeypatch.setattr(service_module.os, "open", fail_open)
    with pytest.raises(HelixError, match="Could not acquire lock for change"):
        with svc._change_lock("openfail", "test"):
            pass


def test_change_lock_write_error_removes_empty_lock(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_fsync(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(service_module.os, "fsync", fail_fsync)
    with pytest.raises(HelixError, match="Could not write lock for change"):
        with svc._change_lock("writefail", "test"):
            pass
    assert not _lock_path(svc, "writefail.lock").exists()


def test_change_lock_exit_with_corrupt_metadata_is_tolerated(svc: SpecHelix) -> None:
    lock = _lock_path(svc, "corrupt.lock")
    with svc._change_lock("corrupt", "test"):
        lock.write_text("{broken json", encoding="utf-8")
    assert lock.exists()


def test_project_archive_lock_errors_and_corrupt_metadata(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = _lock_path(svc)
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("{}", encoding="utf-8")
    original_read_text = Path.read_text

    def unreadable(self: Path, *args, **kwargs):
        if self == lock:
            raise OSError("lock is unreadable")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", unreadable)
    with pytest.raises(HelixError, match="lock file is unreadable"):
        with svc._project_archive_lock("a"):
            pass
    monkeypatch.undo()

    lock.unlink(missing_ok=True)
    with svc._project_archive_lock("a"):
        lock.write_text("{broken json", encoding="utf-8")

    def fail_open(*args, **kwargs):
        raise OSError("no file handles")

    monkeypatch.setattr(service_module.os, "open", fail_open)
    with pytest.raises(HelixError, match="Could not acquire workspace archive lock"):
        with svc._project_archive_lock("a"):
            pass
    monkeypatch.undo()
    lock.unlink(missing_ok=True)

    def fail_fsync(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(service_module.os, "fsync", fail_fsync)
    with pytest.raises(HelixError, match="Could not write workspace archive lock"):
        with svc._project_archive_lock("a"):
            pass
    assert not lock.exists()
    monkeypatch.undo()

    with svc._project_archive_lock("a"):
        lock.write_text("{broken json", encoding="utf-8")


def test_new_change_bad_author_duplicate_and_cleanup(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(HelixError, match="Author must be a single non-empty line"):
        svc.new_change("bad-author", "Bad", track="light", author="Alice\nBob")

    svc.new_change("duplicate-id", "First", track="light", author="Alice")
    with pytest.raises(HelixError, match="already exists"):
        svc.new_change("duplicate-id", "Second", track="light", author="Alice")

    real_atomic = service_module.atomic_write_text

    def fail_after_some(path, text, *args, **kwargs):
        if path.name == "tasks.md":
            raise RuntimeError("disk full")
        return real_atomic(path, text, *args, **kwargs)

    monkeypatch.setattr(service_module, "atomic_write_text", fail_after_some)
    with pytest.raises(HelixError, match="Could not create change"):
        svc.new_change("cleanup-id", "Cleanup", track="light", capabilities=["auth"], author="Alice")
    assert not list(svc.ws.changes_dir.glob(".tmp-cleanup-id-*"))


def test_status_handles_invalid_missing_and_hidden_archive_manifests(svc: SpecHelix) -> None:
    archive = svc.ws.archive_dir
    archive.mkdir(parents=True, exist_ok=True)
    (archive / ".hidden").mkdir()
    invalid = archive / "2999-01-01-bad"
    invalid.mkdir()
    (invalid / "manifest.json").write_text("{broken json", encoding="utf-8")
    missing = archive / "2999-01-02-missing"
    missing.mkdir()

    status = svc.status()
    by_folder = {entry["folder"]: entry for entry in status["archived_changes"]}
    assert by_folder["2999-01-01-bad"]["manifest"] == "invalid"
    assert by_folder["2999-01-02-missing"]["manifest"] == "missing"
    assert ".hidden" not in by_folder


def test_set_task_without_tasks_file(svc: SpecHelix) -> None:
    svc.new_change("no-tasks", "No tasks", track="light", author="Alice")
    (cdir(svc.root, "no-tasks") / "tasks.md").unlink()
    with pytest.raises(HelixError, match=r"tasks\.md is missing"):
        svc.set_task("no-tasks", "T001")


def test_record_review_notes_limit_and_strict_manifest_mismatch(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc.new_change("review-errors", "Review errors", track="standard", author="Alice")
    populate_single(svc, "review-errors", track="standard", capability="auth", req_id="FR-001")
    with pytest.raises(HelixError, match="Review notes are too long"):
        svc.record_review(
            "review-errors",
            reviewer="Bob Reviewer",
            mode="independent",
            verdict="pass",
            notes="x" * 12001,
        )

    original_state = svc._strict_change_state

    def changed_state(change_dir: Path):
        state = original_state(change_dir)
        different = replace(state.manifest, title=state.manifest.title + " (changed)")
        return replace(state, manifest=different)

    monkeypatch.setattr(svc, "_strict_change_state", changed_state)
    with pytest.raises(HelixError, match="Change inputs changed while recording a review"):
        svc.record_review(
            "review-errors",
            reviewer="Bob Reviewer",
            mode="independent",
            verdict="pass",
            notes="Looks good.",
        )


_MODIFIED_DELTA = """# Delta Spec: auth

## MODIFIED Requirements

### FR-001 Session expiry
The system MUST reject session tokens once they are expired.

#### AC-001.1 Expired token is rejected
- **Given** an expired token
- **When** the client calls a protected endpoint
- **Then** the response status is 401
"""

_CANONICAL_AUTH = """# Capability: auth

## Requirements

### FR-001 Session expiry
The system MUST reject expired sessions.

#### AC-001.1 Expired token is rejected
- **Given** a token expired one minute ago
- **When** the client calls a protected endpoint
- **Then** the response status is 401
"""


def test_rebase_no_specs_and_invalid_delta(svc: SpecHelix) -> None:
    svc.new_change("rb-nospec", "No spec", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "rb-nospec", track="standard", capability="auth", req_id="FR-001")
    (cdir(svc.root, "rb-nospec") / "specs" / "auth" / "spec.md").unlink()
    with pytest.raises(HelixError, match="No delta specs found"):
        svc.rebase("rb-nospec", reason="test")

    svc.new_change("rb-baddelta", "Bad delta", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "rb-baddelta", track="standard", capability="auth", req_id="FR-001")
    (cdir(svc.root, "rb-baddelta") / "specs" / "auth" / "spec.md").write_text(
        "# Delta Spec: auth\n\n## ADDED Requirements\n\n### Nope\n",
        encoding="utf-8",
    )
    with pytest.raises(HelixError, match="Cannot rebase while delta 'auth' is invalid"):
        svc.rebase("rb-baddelta", reason="test")


def test_rebase_invalid_baseline_and_current_canonical(svc: SpecHelix) -> None:
    svc.new_change("rb-badsnap", "Bad snapshot", track="standard", capabilities=["auth"], author="Alice")
    base = cdir(svc.root, "rb-badsnap")
    (base / "specs" / "auth" / "spec.md").write_text(_MODIFIED_DELTA, encoding="utf-8")
    snapshot = base / "baseline" / "auth.md"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text("# Capability: auth\n## Weird Section\n", encoding="utf-8")
    with pytest.raises(HelixError, match="baseline snapshot for 'auth' is invalid"):
        svc.rebase("rb-badsnap", reason="test")

    svc.new_change("rb-badcanon", "Bad canonical", track="standard", capabilities=["auth"], author="Alice")
    base = cdir(svc.root, "rb-badcanon")
    (base / "specs" / "auth" / "spec.md").write_text(_MODIFIED_DELTA, encoding="utf-8")
    snapshot = base / "baseline" / "auth.md"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text(_CANONICAL_AUTH, encoding="utf-8")
    canonical = svc.ws.canonical_path("auth")
    canonical.parent.mkdir(parents=True, exist_ok=True)
    canonical.write_text("# Capability: auth\n## Weird Section\n", encoding="utf-8")
    with pytest.raises(HelixError, match="current canonical spec 'auth' is invalid"):
        svc.rebase("rb-badcanon", reason="test")


def test_rebase_missing_snapshot_and_missing_canonical(svc: SpecHelix) -> None:
    svc.new_change("rb-nosnap", "No snapshot", track="standard", capabilities=["auth"], author="Alice")
    (cdir(svc.root, "rb-nosnap") / "specs" / "auth" / "spec.md").write_text(
        _MODIFIED_DELTA, encoding="utf-8"
    )
    with pytest.raises(HelixError, match="Rebase blocked by overlapping requirement"):
        svc.rebase("rb-nosnap", reason="test")

    svc.new_change("rb-nocurrent", "No current", track="standard", capabilities=["auth"], author="Alice")
    base = cdir(svc.root, "rb-nocurrent")
    (base / "specs" / "auth" / "spec.md").write_text(_MODIFIED_DELTA, encoding="utf-8")
    snapshot = base / "baseline" / "auth.md"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text(_CANONICAL_AUTH, encoding="utf-8")
    with pytest.raises(HelixError, match="Rebase blocked by overlapping requirement"):
        svc.rebase("rb-nocurrent", reason="test")


def test_rebase_rollback_restores_snapshot(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "rb-rollback"
    svc.new_change(change_id, "Rollback", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="standard", capability="auth", req_id="FR-001")
    snapshot = cdir(svc.root, change_id) / "baseline" / "auth.md"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text("old snapshot bytes", encoding="utf-8")

    def fail_write_manifest(self, change_dir, manifest):
        raise OSError("manifest write failed")

    monkeypatch.setattr(type(svc.ws), "write_manifest", fail_write_manifest)
    with pytest.raises(HelixError, match="Rebase failed and was rolled back"):
        svc.rebase(change_id, reason="test")
    assert snapshot.read_text(encoding="utf-8") == "old snapshot bytes"


def test_rebase_rollback_reports_rollback_problems(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "rb-rollback-bad"
    svc.new_change(change_id, "Rollback bad", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="standard", capability="auth", req_id="FR-001")
    snapshot = cdir(svc.root, change_id) / "baseline" / "auth.md"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text("old snapshot bytes", encoding="utf-8")

    def fail_write_manifest(self, change_dir, manifest):
        raise OSError("manifest write failed")

    monkeypatch.setattr(type(svc.ws), "write_manifest", fail_write_manifest)
    real_atomic = service_module.atomic_write_bytes

    def fail_manifest_restore(path: Path, data: bytes, *args, **kwargs):
        if path.name == "change.json":
            raise OSError("rollback failed")
        return real_atomic(path, data, *args, **kwargs)

    monkeypatch.setattr(service_module, "atomic_write_bytes", fail_manifest_restore)
    with pytest.raises(HelixError, match="Rollback problems"):
        svc.rebase(change_id, reason="test")


def test_retrack_invalid_history_branches(svc: SpecHelix) -> None:
    svc.new_change("rt-empty", "Empty history", track="light", author="Alice")
    manifest_path = cdir(svc.root, "rt-empty") / "change.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["history"] = []
    manifest_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(HelixError, match="track history is invalid"):
        svc.retrack_change("rt-empty", track="standard", reason="raise")

    svc.new_change("rt-mismatch", "Mismatch", track="light", author="Alice")
    manifest_path = cdir(svc.root, "rt-mismatch") / "change.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["track"] = "standard"
    manifest_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(HelixError, match="does not match the effective track"):
        svc.retrack_change("rt-mismatch", track="deep", reason="raise")


def _prove_ready(svc: SpecHelix, change_id: str) -> Path:
    svc.new_change(change_id, "Prove coverage", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="light", capability="auth", req_id="FR-001")
    set_tasks(svc, change_id, ("T001",))
    return cdir(svc.root, change_id)


def test_strict_change_state_io_parse_and_reread_errors(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = _prove_ready(svc, "strict-io")
    gates = c / "gates.json"
    good_gates = gates.read_bytes()
    real_read_bytes = Path.read_bytes

    def fail_gates(self: Path, *args, **kwargs):
        if self == gates:
            raise OSError("gates unreadable")
        return real_read_bytes(self, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", fail_gates)
        with pytest.raises(HelixError, match=r"Cannot read gates\.json"):
            svc._strict_change_state(c)

    gates.write_text("{bad", encoding="utf-8")
    with pytest.raises(HelixError, match=r"Cannot parse gates\.json"):
        svc._strict_change_state(c)
    gates.write_text('{"schema_version": 2, "gates": [{"id": "x"}]}', encoding="utf-8")
    with pytest.raises(HelixError, match=r"Fix gates\.json before running proof"):
        svc._strict_change_state(c)
    gates.write_bytes(good_gates)

    real_read_manifest = type(svc.ws).read_manifest
    for mode in ("error", "changed"):
        calls = [0]

        def reread(self, change_dir, *, _mode=mode, _calls=calls):
            manifest = real_read_manifest(self, change_dir)
            _calls[0] += 1
            if _calls[0] == 2:
                if _mode == "error":
                    raise HelixError("manifest reread failed")
                return replace(manifest, title=manifest.title + " changed")
            return manifest

        with monkeypatch.context() as m:
            m.setattr(type(svc.ws), "read_manifest", reread)
            message = (
                "Cannot confirm change inputs after fingerprinting"
                if mode == "error"
                else "Change inputs changed while fingerprinting"
            )
            with pytest.raises(HelixError, match=message):
                svc._strict_change_state(c)


def test_prove_gates_missing_malformed_and_bad_capability_skipped(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = _prove_ready(svc, "prove-gates-error")
    gates = c / "gates.json"
    good = gates.read_bytes()
    gates.unlink()
    with pytest.raises(HelixError, match=r"gates\.json is missing"):
        svc.prove("prove-gates-error")
    gates.write_text("{bad", encoding="utf-8")
    with pytest.raises(HelixError, match=r"Cannot parse gates\.json"):
        svc.prove("prove-gates-error")
    gates.write_bytes(good)

    bad_cap = c / "specs" / "Bad Cap"
    bad_cap.mkdir()
    (bad_cap / "spec.md").write_text("ignored", encoding="utf-8")
    result = svc.prove("prove-gates-error")
    assert result["passed"] is True


def test_prove_plan_mismatch_before_gate(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prove_ready(svc, "prove-plan-mismatch")
    original = svc._strict_change_state

    def changed(change_dir: Path):
        state = original(change_dir)
        return replace(state, manifest=replace(state.manifest, title="changed"))

    monkeypatch.setattr(svc, "_strict_change_state", changed)
    with pytest.raises(HelixError, match="Gate plan changed before gate"):
        svc.prove("prove-plan-mismatch")


def test_prove_could_not_remove_previous_report(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = _prove_ready(svc, "prove-unlink")
    assert svc.prove("prove-unlink")["passed"] is True
    report_path = c / "evidence" / "reports" / "tests.json"
    assert report_path.is_file()
    original_unlink = Path.unlink

    def fail_report_unlink(self: Path, *args, **kwargs):
        if self.resolve() == report_path.resolve():
            raise PermissionError("report is locked")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_report_unlink)
    with pytest.raises(HelixError, match="Could not remove the previous report"):
        svc.prove("prove-unlink")


def test_prove_launch_error_and_unexpected_gate_exception(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prove_ready(svc, "prove-launch")
    def launch_error(command: str, cwd: Path, timeout: int):
        empty = StreamCaptureResult.empty()
        return CommandOutcome(127, empty, empty, False, "launch failed")

    with monkeypatch.context() as m:
        m.setattr(service_module, "_run_gate_command", launch_error)
        result = svc.prove("prove-launch")
    assert result["passed"] is False
    assert "could not start gate command: launch failed" in result["results"][0]["detail"]

    _prove_ready(svc, "prove-exception")

    def raising_gate(command: str, cwd: Path, timeout: int):
        raise RuntimeError("gate runner exploded")

    with monkeypatch.context() as m:
        m.setattr(service_module, "_run_gate_command", raising_gate)
        result = svc.prove("prove-exception")
    item = result["results"][0]
    assert result["passed"] is False and item["passed"] is False
    assert "gate execution raised: gate runner exploded" in item["detail"]
    evidence = json.loads((svc.root / item["evidence_path"]).read_text(encoding="utf-8"))
    assert evidence["passed"] is False

    _prove_ready(svc, "prove-after-error")
    original_state = svc._strict_change_state
    calls = [0]

    def after_error(change_dir: Path):
        calls[0] += 1
        if calls[0] == 2:
            raise RuntimeError("after state unreadable")
        return original_state(change_dir)

    with monkeypatch.context() as m:
        m.setattr(svc, "_strict_change_state", after_error)
        result = svc.prove("prove-after-error")
    assert result["passed"] is False
    assert "after state unreadable" in result["results"][0]["detail"]


def test_prove_report_reread_oserror_is_a_failed_gate(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = _prove_ready(svc, "prove-report-reread-oserror")
    report_path = c / "evidence" / "reports" / "tests.json"
    original_read_bytes = Path.read_bytes
    reads = [0]

    def fail_second_report_read(self: Path, *args, **kwargs):
        if self.resolve() == report_path.resolve():
            reads[0] += 1
            if reads[0] == 2:
                raise OSError("report became unreadable")
        return original_read_bytes(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", fail_second_report_read)
    result = svc.prove("prove-report-reread-oserror")
    assert result["passed"] is False
    assert result["results"][0]["fingerprint_changed"] is True
    assert reads[0] >= 2


def _archive_ready(svc: SpecHelix, change_id: str) -> None:
    _prove_ready(svc, change_id)
    assert svc.prove(change_id)["passed"] is True
    assert svc.check(change_id)[0].can_archive


def test_archive_rejects_final_gate_status_set_mismatch(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "ar-gate-set"
    _archive_ready(svc, change_id)
    original_evaluate = service_module.evaluate_change
    calls = [0]

    def truncate_statuses(workspace, cid, *, scope=None):
        calls[0] += 1
        report = original_evaluate(workspace, cid, scope=scope)
        if calls[0] == 2:
            return replace(report, gate_statuses=report.gate_statuses[:-1])
        return report

    monkeypatch.setattr(service_module, "evaluate_change", truncate_statuses)
    with pytest.raises(HelixError, match="final gate evaluation does not match"):
        svc.archive(change_id)
    assert calls[0] == 2


def test_archive_rejects_rerun_fingerprint_disagreement(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "ar-fp-mismatch"
    _archive_ready(svc, change_id)
    gates_path = cdir(svc.root, change_id) / "gates.json"
    document = json.loads(gates_path.read_text(encoding="utf-8"))
    second = dict(document["gates"][0])
    second["id"] = "tests2"
    document["gates"].append(second)
    gates_path.write_text(json.dumps(document), encoding="utf-8")
    assert svc.prove(change_id)["passed"] is True

    original_prove_locked = svc._prove_locked

    def disagree_after_rerun(cdir_arg, **kwargs):
        result = original_prove_locked(cdir_arg, **kwargs)
        if kwargs.get("purpose") == "archive":
            result["results"][1]["fingerprint"] = "0" * 64
        return result

    monkeypatch.setattr(svc, "_prove_locked", disagree_after_rerun)
    with pytest.raises(HelixError, match="do not share one binding fingerprint"):
        svc.archive(change_id)


def test_archive_invalid_capability_and_merge_failure(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "ar-invalid-cap"
    _archive_ready(svc, change_id)
    bad = svc.ws.specs_dir / "Bad Cap" / "spec.md"
    bad.parent.mkdir(parents=True)
    bad.write_text("", encoding="utf-8")
    with pytest.raises(HelixError, match="Cannot archive safely"):
        svc.archive(change_id)
    bad.unlink()
    bad.parent.rmdir()

    monkeypatch.setattr(service_module, "merge_delta", lambda existing, delta: (None, ["boom"]))
    with pytest.raises(HelixError, match="Delta merge failed unexpectedly"):
        svc.archive(change_id)


def test_archive_destination_exists_before_merge(svc: SpecHelix) -> None:
    change_id = "ar-dest-exists"
    _archive_ready(svc, change_id)
    date_part = datetime.now().astimezone().strftime("%Y-%m-%d")
    (svc.ws.archive_dir / f"{date_part}-{change_id}").mkdir(parents=True)
    with pytest.raises(HelixError, match="Archive destination already exists"):
        svc.archive(change_id)


@pytest.mark.parametrize("mode", ["drop", "change"])
def test_archive_evidence_dropped_or_changed_after_artifacts_snapshot(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    change_id = "ar-artifact-race"
    _archive_ready(svc, change_id)
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"
    original_dir_hashes = service_module._dir_hashes
    mutated = [False]

    def tamper(path: Path):
        def mutate() -> None:
            for evidence in gates_dir.rglob("*.json"):
                if json.loads(evidence.read_text(encoding="utf-8")).get("purpose") == "archive":
                    if mode == "drop":
                        evidence.unlink()
                    else:
                        evidence.write_bytes(evidence.read_bytes() + b"\n")
                    mutated[0] = True
                    break

        if mode == "change":
            result = original_dir_hashes(path)
            mutate()
            return result
        mutate()
        return original_dir_hashes(path)

    monkeypatch.setattr(service_module, "_dir_hashes", tamper)
    expected = (
        "missing from the artifact snapshot"
        if mode == "drop"
        else "changed after the artifact snapshot"
    )
    with pytest.raises(HelixError, match=expected):
        svc.archive(change_id)
    assert mutated[0] is True


@pytest.mark.parametrize("mode", ["delete", "change"])
def test_archive_report_deleted_or_changed_after_artifacts_snapshot(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    change_id = "ar-report-race"
    _archive_ready(svc, change_id)
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"
    original_dir_hashes = service_module._dir_hashes
    mutated = [False]

    def tamper(path: Path):
        result = original_dir_hashes(path)
        if not mutated[0]:
            for evidence in gates_dir.rglob("*.json"):
                data = json.loads(evidence.read_text(encoding="utf-8"))
                if data.get("purpose") == "archive":
                    report_path = cdir(svc.root, change_id) / data["report"]["path"]
                    if mode == "delete":
                        report_path.unlink()
                    else:
                        report_path.write_bytes(report_path.read_bytes() + b" ")
                    mutated[0] = True
                    break
        return result

    monkeypatch.setattr(service_module, "_dir_hashes", tamper)
    expected = (
        "structured report for gate 'tests' cannot be read"
        if mode == "delete"
        else "no longer matches its re-verification evidence"
    )
    with pytest.raises(HelixError, match=expected):
        svc.archive(change_id)
    assert mutated[0] is True


def test_archive_rejects_non_object_evidence_record(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "ar-nonobject"
    _archive_ready(svc, change_id)
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"
    original_dir_hashes = service_module._dir_hashes
    mutated = [False]

    def corrupt(path: Path):
        if not mutated[0]:
            for evidence in gates_dir.rglob("*.json"):
                if json.loads(evidence.read_text(encoding="utf-8")).get("purpose") == "archive":
                    evidence.write_text("[]", encoding="utf-8")
                    mutated[0] = True
                    break
        return original_dir_hashes(path)

    monkeypatch.setattr(service_module, "_dir_hashes", corrupt)
    with pytest.raises(HelixError, match="has an invalid shape"):
        svc.archive(change_id)


def test_archive_rejects_unparseable_archive_evidence_bytes(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "ar-evidence-json"
    _archive_ready(svc, change_id)
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"
    original_dir_hashes = service_module._dir_hashes
    mutated = [False]

    def corrupt(path: Path):
        if not mutated[0]:
            for evidence in gates_dir.rglob("*.json"):
                if json.loads(evidence.read_text(encoding="utf-8")).get("purpose") == "archive":
                    evidence.write_text("{broken json", encoding="utf-8")
                    mutated[0] = True
                    break
        return original_dir_hashes(path)

    monkeypatch.setattr(service_module, "_dir_hashes", corrupt)
    with pytest.raises(HelixError, match="cannot be parsed"):
        svc.archive(change_id)
    assert mutated[0] is True


def test_rebase_rollback_without_old_snapshot(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "rb-rollback-no-snap"
    svc.new_change(change_id, "Rollback without snapshot", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="standard", capability="auth", req_id="FR-001")
    assert not (cdir(svc.root, change_id) / "baseline" / "auth.md").exists()

    def fail_write_manifest(self, change_dir, manifest):
        raise OSError("manifest write failed")

    monkeypatch.setattr(type(svc.ws), "write_manifest", fail_write_manifest)
    with pytest.raises(HelixError, match="Rebase failed and was rolled back"):
        svc.rebase(change_id, reason="test")
