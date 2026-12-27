from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import (
    cdir,
    command_for,
    finish_reviews,
    make_verified,
    populate_single,
    run_cli,
    set_tasks,
    wrapped_gate_command,
    write_utf8,
)

import spechelix.service as service_module
from spechelix.errors import ArchiveBlockedError, HelixError
from spechelix.fingerprint import compute_fingerprint
from spechelix.service import SpecHelix


def _codes(report: object) -> set[str]:
    return {issue.code for issue in report.errors}  # type: ignore[attr-defined]


def _ev_files(root: Path, change_id: str, gate_id: str = "tests") -> list[Path]:
    return sorted((cdir(root, change_id) / "evidence" / "gates" / gate_id).glob("*.json"))


def _modified_delta(statement: str, scenario_then: str) -> str:
    return (
        "# Delta Spec: auth\n\n## MODIFIED Requirements\n\n"
        "### FR-001 Session expiry\n"
        f"{statement}\n\n"
        "#### AC-001.1 Expired token is rejected\n"
        "- **Given** a session token expired one minute ago\n"
        "- **When** the client calls a protected endpoint\n"
        f"- **Then** {scenario_then}\n"
    )


# ----------------------------------------------------------------- archive re-verification


def test_archive_reruns_gates_and_fails_when_current_run_fails(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    svc.new_change("rerun", "Archive re-verification", track="light", capabilities=["auth"], author="Alice")
    base = cdir(root, "rerun")
    flag = base / "rerun.flag"
    gate_code = (
        "from pathlib import Path\n"
        "flag = Path('.spechelix/changes/rerun/rerun.flag')\n"
        "print('rerun gate saw flag=' + str(flag.exists()))\n"
        "raise SystemExit(1 if flag.exists() else 0)\n"
    )
    populate_single(svc, "rerun", track="light", script="rerun_gate.py", script_code=gate_code)
    set_tasks(svc, "rerun")
    assert svc.prove("rerun")["passed"] is True
    assert svc.check("rerun")[0].verified

    # This state file is under .spechelix, so it is not part of the input
    # fingerprint: check still sees fresh evidence, but archive must execute the
    # gate again and discover the real failure.
    flag.write_text("fail on archive", encoding="utf-8")
    pre = svc.check("rerun")[0]
    assert pre.verified is True
    with pytest.raises(ArchiveBlockedError) as excinfo:
        svc.archive("rerun")
    blocked = excinfo.value.report
    assert not blocked.can_archive and not blocked.verified
    assert "gate-failed" in _codes(blocked)
    assert not svc.ws.canonical_path("auth").exists()
    assert cdir(root, "rerun").is_dir()
    assert not (svc.ws.helix_dir / "locks" / "rerun.lock").exists()

    latest = json.loads(_ev_files(root, "rerun")[-1].read_text(encoding="utf-8"))
    assert latest["purpose"] == "archive"
    assert latest["passed"] is False and latest["exit_code"] == 1
    assert "rerun gate saw flag=True" in latest["output"]["stdout_tail"]

    flag.unlink()
    # The failed archive run is now the latest evidence; rerun prove to supersede it.
    assert not svc.check("rerun")[0].verified
    assert svc.prove("rerun")["passed"] is True
    result = svc.archive("rerun")
    assert result["reverified"] is True
    assert result["reverification"][0]["gate"] == "tests"
    assert result["reverification"][0]["passed"] is True
    manifest = json.loads((root / result["archive_path"] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["archive_reverification"]["results"][0]["passed"] is True
    assert manifest["archive_reverification"]["fingerprint"]
    assert svc.ws.canonical_path("auth").is_file()
    assert svc.doctor()["ok"] is True
    assert not (svc.ws.helix_dir / "locks" / "rerun.lock").exists()


def test_archive_reverification_failure_leaves_existing_canonical_untouched(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    make_verified(svc, "seed", title="Seed requirement", capability="auth", track="light", req_id="FR-001")
    seed_path = cdir(root, "seed")
    # Modify existing acceptance criteria, so the stronger light-contract floor requires standard.
    svc.archive("seed")
    canonical = svc.ws.canonical_path("auth")
    before = canonical.read_bytes()

    svc.new_change("modify-existing", "Modify existing requirement", track="standard", capabilities=["auth"], author="Alice")
    base = cdir(root, "modify-existing")
    flag = base / "rerun.flag"
    gate_code = (
        "from pathlib import Path\n"
        "raise SystemExit(1 if Path('.spechelix/changes/modify-existing/rerun.flag').exists() else 0)\n"
    )
    populate_single(svc, "modify-existing", track="standard", script="mod_gate.py", script_code=gate_code)
    (base / "specs" / "auth" / "spec.md").write_text(
        _modified_delta(
            "The system MUST reject expired sessions and MUST record the rejection.",
            "the response status is 401 and a rejection is recorded",
        ),
        encoding="utf-8",
    )
    set_tasks(svc, "modify-existing")
    assert svc.prove("modify-existing")["passed"] is True
    finish_reviews(svc, "modify-existing", track="standard")
    assert svc.check("modify-existing")[0].verified
    flag.write_text("fail", encoding="utf-8")
    with pytest.raises(ArchiveBlockedError):
        svc.archive("modify-existing")
    assert canonical.read_bytes() == before
    assert cdir(root, "modify-existing").is_dir()
    assert not list(svc.ws.archive_dir.glob("*-modify-existing"))
    flag.unlink()
    assert svc.prove("modify-existing")["passed"] is True
    svc.archive("modify-existing")
    updated = canonical.read_text(encoding="utf-8")
    assert "MUST record the rejection" in updated
    assert svc.doctor()["ok"] is True
    assert seed_path.exists() is False


def test_archive_still_blocks_before_rerun_when_tasks_or_reviews_are_missing(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    svc.new_change("not-ready", "Not ready", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "not-ready", track="standard")
    # No task done, no prove, no review. Archive must refuse before running any gate.
    with pytest.raises(ArchiveBlockedError):
        svc.archive("not-ready")
    assert not (cdir(root, "not-ready") / "evidence" / "gates").exists()
    assert not (svc.ws.helix_dir / "locks" / "not-ready.lock").exists()


# ----------------------------------------------------------------- lock behavior


def test_change_lock_blocks_mutations_and_doctor_reports_stale_lock(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("locked", "Locked change", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "locked", track="standard")
    locks = root / ".spechelix" / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    lock_path = locks / "locked.lock"
    holder = {
        "schema_version": 1,
        "change_id": "locked",
        "operation": "archive",
        "pid": 999999,
        "host": "elsewhere",
        "acquired_at": "2026-12-25T00:00:00Z",
        "nonce": "held-by-test",
    }
    lock_path.write_text(json.dumps(holder), encoding="utf-8")

    for label, action in (
        ("prove", lambda: svc.prove("locked")),
        ("task", lambda: svc.set_task("locked", "T001")),
        ("review", lambda: svc.record_review("locked", reviewer="Bob", mode="independent", verdict="pass", notes="checked")),
        ("rebase", lambda: svc.rebase("locked", reason="no-op")),
        ("archive", lambda: svc.archive("locked")),
    ):
        with pytest.raises(HelixError, match="locked") as excinfo:
            action()
        assert excinfo.value.exit_code == 2, label
        assert "held-by-test" in excinfo.value.message
    assert lock_path.is_file()
    assert not (cdir(root, "locked") / "evidence").exists()
    assert (cdir(root, "locked") / "tasks.md").read_text(encoding="utf-8").count("- [ ] T001") == 1

    doctor = svc.doctor()
    assert doctor["ok"] is True
    assert any("Lock file present" in warning and "locked.lock" in warning for warning in doctor["warnings"])

    # A malformed lock file is also reported safely.
    lock_path.write_text("not json", encoding="utf-8")
    with pytest.raises(HelixError, match="unreadable"):
        svc.prove("locked")
    doctor = svc.doctor()
    assert any("unreadable holder metadata" in warning for warning in doctor["warnings"])

    lock_path.unlink()
    assert svc.prove("locked")["passed"] is True
    assert not lock_path.exists()


def test_archive_refusal_releases_lock_and_normal_success_releases_lock(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("lock-release", "Release lock", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "lock-release", track="light", script="lock_check.py")
    lock_path = root / ".spechelix" / "locks" / "lock-release.lock"
    with pytest.raises(ArchiveBlockedError):
        svc.archive("lock-release")
    assert not lock_path.exists()
    set_tasks(svc, "lock-release")
    assert svc.prove("lock-release")["passed"] is True
    assert not lock_path.exists()
    result = svc.archive("lock-release")
    assert result["reverified"] is True
    assert not lock_path.exists()


def test_lock_is_released_when_a_mutating_operation_raises_validation_error(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("lock-error", "Lock error", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "lock-error", track="light", script="lock_check.py")
    with pytest.raises(HelixError, match="Invalid task id"):
        svc.set_task("lock-error", "bad", done=True)
    with pytest.raises(HelixError, match="cannot be the change author"):
        svc.record_review("lock-error", reviewer="Alice", mode="independent", verdict="pass", notes="self")
    with pytest.raises(HelixError, match="Unknown active change"):
        svc.prove("does-not-exist")
    assert not list((root / ".spechelix" / "locks").glob("lock-error.lock"))
    # The change is still usable.
    assert svc.prove("lock-error")["passed"] is True
    assert not list((root / ".spechelix" / "locks").glob("lock-error.lock"))


# ----------------------------------------------------------------- baseline snapshot + overlap guard


def _prepare_shared_baseline(svc: SpecHelix) -> None:
    make_verified(svc, "seed", title="Seed requirement", track="light", capability="auth", req_id="FR-001")
    svc.archive("seed")


def test_new_change_captures_baseline_snapshot_and_detects_snapshot_tampering(svc: SpecHelix) -> None:
    _prepare_shared_baseline(svc)
    canonical = svc.ws.canonical_path("auth")
    svc.new_change("snapshot-test", "Snapshot test", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "snapshot-test", track="light", script="snap_gate.py")
    base = cdir(svc.root, "snapshot-test")
    manifest = json.loads((base / "change.json").read_text(encoding="utf-8"))
    snapshot = base / "baseline" / "auth.md"
    assert snapshot.read_bytes() == canonical.read_bytes()
    from spechelix.util import sha256_file

    assert manifest["baseline"]["auth"] == sha256_file(canonical)
    snapshot.unlink()
    report = svc.check("snapshot-test")[0]
    assert "baseline-snapshot-invalid" in _codes(report)
    assert not report.verified
    # A rebase refreshes the snapshot (no overlapping modified/removed requirements here).
    report = svc.rebase("snapshot-test", reason="Restore baseline snapshot from current canonical.")
    assert "baseline-snapshot-invalid" not in _codes(report)
    assert snapshot.read_bytes() == canonical.read_bytes()
    assert report.baseline_stale is False


def test_rebase_does_not_accept_an_edit_after_the_overlap_check(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare_shared_baseline(svc)
    svc.new_change("audit", "Record rejected sessions", capabilities=["auth"])
    populate_single(svc, "audit")
    base = cdir(svc.root, "audit")
    write_utf8(
        base / "specs" / "auth" / "spec.md",
        _modified_delta("The system MUST record expired sessions.", "expiry is recorded"),
    )
    manifest = base / "change.json"
    snapshot = base / "baseline" / "auth.md"
    original = manifest.read_bytes(), snapshot.read_bytes()
    canonical = svc.ws.canonical_path("auth")
    # Distinguish the current spec from the baseline without changing FR-001.
    observed = canonical.read_text(encoding="utf-8") + "<!-- formatting -->\n"
    canonical.write_bytes(observed.encode())
    concurrent = observed.replace("Session expiry", "Expiry and revocation").encode()
    parse = service_module.parse_canonical

    def edit_after_parse(text: str, capability: str):
        result = parse(text, capability)
        if text == observed:
            canonical.write_bytes(concurrent)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(service_module, "parse_canonical", edit_after_parse)
        with pytest.raises(HelixError, match=r"auth.*changed") as excinfo:
            svc.rebase("audit", reason="Only formatting changed.")
        assert excinfo.value.exit_code == 1
    assert canonical.read_bytes() == concurrent
    assert (manifest.read_bytes(), snapshot.read_bytes()) == original
    with pytest.raises(HelixError, match="--accept-overlap FR-001"):
        svc.rebase("audit", reason="Retry after concurrent edit.")
    report = svc.rebase("audit", reason="Reviewed the new title.", accept_overlap=["FR-001"])
    assert not report.baseline_stale
    assert snapshot.read_bytes() == concurrent


def test_rebase_does_not_treat_an_unreadable_spec_as_absent(svc: SpecHelix) -> None:
    svc.new_change("report", "Add reporting", capabilities=["auth"])
    populate_single(svc, "report")
    manifest = cdir(svc.root, "report") / "change.json"
    original = manifest.read_bytes()
    svc.ws.canonical_path("auth").mkdir(parents=True)
    with pytest.raises(HelixError, match="canonical spec 'auth'"):
        svc.rebase("report", reason="Read the new baseline.")
    assert manifest.read_bytes() == original


def test_rebase_overlap_guard_requires_explicit_acceptance_and_reproof(svc: SpecHelix) -> None:
    root = svc.root
    _prepare_shared_baseline(svc)
    canonical = svc.ws.canonical_path("auth")

    svc.new_change("change-a", "Tighten expiry", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "change-a", track="standard")
    write_utf8(
        cdir(root, "change-a") / "specs" / "auth" / "spec.md",
        _modified_delta(
            "The system MUST reject expired sessions and MUST revoke their refresh tokens.",
            "the response status is 401 and the refresh token is revoked",
        ),
    )

    svc.new_change("change-b", "Audit expiry", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "change-b", track="standard")
    write_utf8(
        cdir(root, "change-b") / "specs" / "auth" / "spec.md",
        _modified_delta(
            "The system MUST reject expired sessions and MUST record the rejection.",
            "the response status is 401 and a rejection is recorded",
        ),
    )
    for change_id in ("change-a", "change-b"):
        set_tasks(svc, change_id)
        assert svc.prove(change_id)["passed"] is True
        finish_reviews(svc, change_id, track="standard")
        assert svc.check(change_id)[0].verified

    svc.archive("change-a")
    after_a = canonical.read_text(encoding="utf-8")
    assert "revoke their refresh tokens" in after_a

    b_report = svc.check("change-b")[0]
    assert b_report.baseline_stale and "baseline-stale" in _codes(b_report)
    manifest_before = json.loads((cdir(root, "change-b") / "change.json").read_text(encoding="utf-8"))
    snapshot_before = (cdir(root, "change-b") / "baseline" / "auth.md").read_bytes()

    with pytest.raises(HelixError, match="overlapping requirement") as excinfo:
        svc.rebase("change-b", reason="FR-001 is the same requirement")
    assert "FR-001" in excinfo.value.message and "--accept-overlap FR-001" in excinfo.value.message
    assert excinfo.value.exit_code == 1
    # Refusal must not change the baseline or snapshot.
    assert json.loads((cdir(root, "change-b") / "change.json").read_text(encoding="utf-8"))["baseline"] == manifest_before["baseline"]
    assert (cdir(root, "change-b") / "baseline" / "auth.md").read_bytes() == snapshot_before

    with pytest.raises(HelixError, match="no detected overlap"):
        svc.rebase("change-b", reason="wrong id", accept_overlap=["FR-002"])

    # The author must merge A's new canonical wording into B's full replacement.
    write_utf8(
        cdir(root, "change-b") / "specs" / "auth" / "spec.md",
        _modified_delta(
            "The system MUST reject expired sessions, revoke their refresh tokens, and record the rejection.",
            "the response status is 401, the refresh token is revoked, and a rejection is recorded",
        ),
    )
    report = svc.rebase(
        "change-b",
        reason="Merged A's refresh-token revocation with B's rejection audit requirement.",
        accept_overlap=["FR-001"],
    )
    assert report.baseline_stale is False
    assert not report.verified and report.phase == "implemented"
    assert "evidence-stale" in _codes(report) and "review-required" in _codes(report)
    manifest_after = json.loads((cdir(root, "change-b") / "change.json").read_text(encoding="utf-8"))
    assert manifest_after["history"][-1]["accepted_overlaps"] == ["FR-001"]
    assert (cdir(root, "change-b") / "baseline" / "auth.md").read_bytes() == canonical.read_bytes()

    # Old proof/review from the previous baseline must not authorize archive.
    with pytest.raises(ArchiveBlockedError):
        svc.archive("change-b")
    assert canonical.read_text(encoding="utf-8") == after_a

    assert svc.prove("change-b")["passed"] is True
    finish_reviews(svc, "change-b", track="standard")
    assert svc.check("change-b")[0].verified
    svc.archive("change-b")
    final = canonical.read_text(encoding="utf-8")
    assert "revoke their refresh tokens" in final and "record the rejection" in final
    assert svc.doctor()["ok"] is True


def test_rebase_of_unrelated_added_requirement_still_requires_reproof(svc: SpecHelix) -> None:
    make_verified(svc, "first", title="First", track="standard", req_id="FR-001")
    make_verified(svc, "second", title="Second", track="standard", req_id="FR-002")
    svc.archive("first")
    report = svc.check("second")[0]
    assert report.baseline_stale and "baseline-stale" in _codes(report)
    # FR-002 is ADDED, not modified/removed, so no overlap flag is required.
    report = svc.rebase("second", reason="FR-002 is a new independent requirement.")
    assert not report.baseline_stale
    assert "evidence-stale" in _codes(report) and "review-required" in _codes(report)
    assert not report.verified
    with pytest.raises(ArchiveBlockedError):
        svc.archive("second")
    assert svc.prove("second")["passed"] is True
    finish_reviews(svc, "second", track="standard")
    assert svc.check("second")[0].verified
    svc.archive("second")
    assert "FR-002" in svc.ws.canonical_path("auth").read_text(encoding="utf-8")
    assert svc.doctor()["ok"] is True


def test_rebase_when_other_change_removed_the_modified_requirement(svc: SpecHelix) -> None:
    root = svc.root
    _prepare_shared_baseline(svc)
    svc.new_change("remover", "Remove old requirement", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "remover", track="standard", script="remover_gate.py", req_title="Placeholder")
    (cdir(root, "remover") / "specs" / "auth" / "spec.md").write_text(
        "# Delta Spec: auth\n\n## ADDED Requirements\n\n"
        "### FR-002 Stateless signed sessions\n"
        "The system MUST use signed stateless sessions for authentication.\n\n"
        "#### AC-002.1 Signed session is accepted\n"
        "- **Given** a valid signed session\n- **When** the client calls a protected endpoint\n"
        "- **Then** the request is accepted\n\n"
        "## REMOVED Requirements\n\n"
        "### FR-001 Session expiry\nSuperseded by the new session model.\n",
        encoding="utf-8",
    )
    (cdir(root, "remover") / "tasks.md").write_text(
        "# Tasks: remover\n\n- [ ] T001 [FR-002] Implement signed sessions\n", encoding="utf-8"
    )
    (cdir(root, "remover") / "gates.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "gates": [
                    {
                        "id": "tests",
                        "command": wrapped_gate_command(root, "remover_gate.py", "remover", "tests"),
                        "acceptance": ["AC-002.1"],
                        "report": {"format": "spechelix-json", "path": "evidence/reports/tests.json"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    svc.new_change("modifier", "Modify soon-removed requirement", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "modifier", track="standard", script="other_check.py")
    write_utf8(
        cdir(root, "modifier") / "specs" / "auth" / "spec.md",
        _modified_delta(
            "The system MUST reject expired sessions and MUST record the rejection.",
            "the response status is 401 and a rejection is recorded",
        ),
    )
    # Create all root-level test scripts before proving either change; adding a
    # script later is a source-tree change and would (correctly) stale evidence.
    set_tasks(svc, "remover")
    assert svc.prove("remover")["passed"] is True
    finish_reviews(svc, "remover", track="standard")
    set_tasks(svc, "modifier")
    assert svc.prove("modifier")["passed"] is True
    finish_reviews(svc, "modifier", track="standard")
    svc.archive("remover")
    # The modifier's evidence stays fresh against the unchanged code/delta, but
    # baseline drift blocks archive.
    assert "baseline-stale" in _codes(svc.check("modifier")[0])
    with pytest.raises(HelixError, match="overlapping requirement"):
        svc.rebase("modifier", reason="I still want to modify FR-001")
    report = svc.rebase(
        "modifier", reason="Acknowledged that FR-001 was removed by the other change.", accept_overlap=["FR-001"]
    )
    # Rebase accepted the acknowledgement, but the old MODIFIED delta no longer merges.
    assert "delta-conflict" in _codes(report)
    assert report.phase == "draft"
    with pytest.raises(ArchiveBlockedError):
        svc.archive("modifier")


# ----------------------------------------------------------------- CLI behavior for iteration 1


def test_cli_rebase_overlap_requires_flag_and_archive_reports_reverification(svc: SpecHelix) -> None:
    root = svc.root
    _prepare_shared_baseline(svc)
    svc.new_change("cli-a", "Change A", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "cli-a", track="standard")
    write_utf8(
        cdir(root, "cli-a") / "specs" / "auth" / "spec.md",
        _modified_delta("The system MUST reject expired sessions and MUST invalidate refresh tokens.", "the token is invalidated"),
    )
    set_tasks(svc, "cli-a")

    svc.new_change("cli-b", "Change B", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "cli-b", track="standard", script="cli_b_gate.py")
    write_utf8(
        cdir(root, "cli-b") / "specs" / "auth" / "spec.md",
        _modified_delta("The system MUST reject expired sessions and MUST record denials.", "the denial is recorded"),
    )
    set_tasks(svc, "cli-b")
    assert run_cli(root, "prove", "cli-a", "--all").returncode == 0
    assert run_cli(root, "prove", "cli-b", "--all").returncode == 0
    finish_reviews(svc, "cli-a", track="standard")
    finish_reviews(svc, "cli-b", track="standard")
    assert run_cli(root, "archive", "cli-a").returncode == 0
    proc = run_cli(root, "rebase", "cli-b", "--reason", "Same requirement")
    assert proc.returncode == 1
    assert "FR-001" in proc.stderr and "--accept-overlap FR-001" in proc.stderr
    # Merge current wording, then accept explicitly via CLI.
    write_utf8(
        cdir(root, "cli-b") / "specs" / "auth" / "spec.md",
        _modified_delta(
            "The system MUST reject expired sessions, invalidate refresh tokens, and record denials.",
            "the token is invalidated and the denial is recorded",
        ),
    )
    proc = run_cli(root, "rebase", "cli-b", "--reason", "Merged A into B", "--accept-overlap", "FR-001", "--json")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["baseline_stale"] is False and data["verified"] is False
    assert "evidence-stale" in {issue["code"] for issue in data["issues"]}
    # Archive refuses until proof is refreshed.
    proc = run_cli(root, "archive", "cli-b", "--json")
    assert proc.returncode == 1
    assert json.loads(proc.stdout)["ok"] is False
    assert run_cli(root, "prove", "cli-b", "--all").returncode == 0
    finish_reviews(svc, "cli-b", track="standard")
    proc = run_cli(root, "archive", "cli-b", "--json")
    assert proc.returncode == 0, proc.stderr
    archived = json.loads(proc.stdout)
    assert archived["reverified"] is True and archived["reverification"][0]["gate"] == "tests"
    assert archived["manifest"]["archive_reverification"]["results"][0]["passed"] is True


# ----------------------------------------------------------------- structured result contract (G2)


def _write_direct_gate(
    svc: SpecHelix,
    change_id: str,
    script_code: str,
    *,
    report_format: str = "spechelix-json",
    report_name: str = "tests.json",
) -> None:
    """Create a light change whose gate script writes its own raw report and exits 0."""

    root = svc.root
    svc.new_change(change_id, f"Result contract {change_id}", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        change_id,
        track="light",
        script=f"{change_id}_gate.py",
        script_code=script_code,
    )
    base = cdir(root, change_id)
    report_rel = f"evidence/reports/{report_name}"
    # The direct script owns report writing (not the shared wrapper), so it can
    # simulate skipped, zero, failed, and JUnit outcomes while exiting 0.
    gates = {
        "schema_version": 2,
        "gates": [
            {
                "id": "tests",
                "command": command_for(f"{change_id}_gate.py"),
                "acceptance": ["AC-001.1"],
                "report": {"format": report_format, "path": report_rel},
            }
        ],
    }
    (base / "gates.json").write_text(json.dumps(gates), encoding="utf-8")
    set_tasks(svc, change_id)


def test_zero_exit_with_skipped_zero_or_failed_report_never_passes(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    report_cases = [
        (
            "all-skipped",
            {"schema_version": 1, "tests_run": 1, "tests_passed": 0, "tests_failed": 0, "tests_errors": 0, "tests_skipped": 1},
            "spechelix-json",
            "tests.json",
            "skipped",
        ),
        (
            "zero-tests",
            {"schema_version": 1, "tests_run": 0, "tests_passed": 0, "tests_failed": 0, "tests_errors": 0, "tests_skipped": 0},
            "spechelix-json",
            "tests.json",
            "0 checks",
        ),
        (
            "failed-test-exit-zero",
            {"schema_version": 1, "tests_run": 2, "tests_passed": 1, "tests_failed": 1, "tests_errors": 0, "tests_skipped": 0},
            "spechelix-json",
            "tests.json",
            "failed",
        ),
        (
            "junit-skipped",
            '<?xml version="1.0"?><testsuite name="s" tests="1" failures="0" errors="0" skipped="1"><testcase classname="c" name="t"><skipped message="not now"/></testcase></testsuite>',
            "junit-xml",
            "tests.xml",
            "skipped",
        ),
        (
            "junit-zero",
            '<?xml version="1.0"?><testsuite name="s" tests="0" failures="0" errors="0"></testsuite>',
            "junit-xml",
            "tests.xml",
            "0 checks",
        ),
        (
            "junit-failure-exit-zero",
            '<?xml version="1.0"?><testsuite name="s" tests="1" failures="1" errors="0"><testcase classname="c" name="t"><failure message="boom"/></testcase></testsuite>',
            "junit-xml",
            "tests.xml",
            "failed",
        ),
    ]
    for change_id, payload, report_format, report_name, needle in report_cases:
        report_rel = f".spechelix/changes/{change_id}/evidence/reports/{report_name}"
        if isinstance(payload, str):
            script_code = (
                "from pathlib import Path\n"
                f"Path({report_rel!r}).write_text({payload!r}, encoding='utf-8')\n"
                "print('runner exited zero')\n"
            )
        else:
            script_code = (
                "import json\nfrom pathlib import Path\n"
                f"Path({report_rel!r}).write_text(json.dumps({payload!r}), encoding='utf-8')\n"
                "print('runner exited zero')\n"
            )
        _write_direct_gate(
            svc, change_id, script_code, report_format=report_format, report_name=report_name
        )
        result = svc.prove(change_id)
        item = result["results"][0]
        assert item["exit_code"] == 0, (change_id, item)
        assert result["passed"] is False, (change_id, item)
        assert needle in (item["detail"] or ""), (change_id, item["detail"])
        report = svc.check(change_id)[0]
        assert "gate-failed" in _codes(report), (change_id, _codes(report))
        assert report.gate_statuses[0].state == "failed"
        assert not report.verified
        with pytest.raises(ArchiveBlockedError):
            svc.archive(change_id)
        assert not svc.ws.canonical_path("auth").exists()

    # A genuine green JUnit report with two passing cases is accepted.
    svc.new_change("junit-green", "JUnit green", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "junit-green", track="light", script="junit_green.py")
    report_rel = "evidence/reports/tests.xml"
    xml = '<?xml version="1.0"?><testsuites><testsuite name="s" tests="2" failures="0" errors="0"><testcase classname="c" name="a"/><testcase classname="c" name="b"/></testsuite></testsuites>'
    (cdir(root, "junit-green") / "gates.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "gates": [
                    {
                        "id": "tests",
                        "command": command_for("junit_green_script.py"),
                        "acceptance": ["AC-001.1"],
                        "report": {"format": "junit-xml", "path": report_rel},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    write_utf8(
        root / "junit_green_script.py",
        "from pathlib import Path\n"
        "Path('.spechelix/changes/junit-green/evidence/reports/tests.xml').write_text(" + repr(xml) + ", encoding='utf-8')\n",
    )
    set_tasks(svc, "junit-green")
    result = svc.prove("junit-green")
    assert result["passed"] is True, result
    assert result["results"][0]["result"] == {
        "tests_run": 2,
        "tests_passed": 2,
        "tests_failed": 0,
        "tests_errors": 0,
        "tests_skipped": 0,
    }
    assert svc.check("junit-green")[0].verified


def test_report_file_tampering_after_proof_is_detected(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("report-tamper", "Report tamper", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "report-tamper", track="light", script="rt_gate.py")
    set_tasks(svc, "report-tamper")
    assert svc.prove("report-tamper")["passed"] is True
    assert svc.check("report-tamper")[0].verified
    report_path = cdir(root, "report-tamper") / "evidence" / "reports" / "tests.json"
    original = report_path.read_text(encoding="utf-8")
    report_path.write_text(original.replace('"tests_passed": 1', '"tests_passed": 0'), encoding="utf-8")
    report = svc.check("report-tamper")[0]
    assert "invalid-evidence" in _codes(report)
    assert report.gate_statuses[0].state == "invalid"
    assert not report.verified
    report_path.unlink()
    report = svc.check("report-tamper")[0]
    assert "invalid-evidence" in _codes(report)
    report_path.write_text(original, encoding="utf-8")
    assert svc.check("report-tamper")[0].verified


def test_handwritten_self_review_with_case_or_whitespace_variant_is_not_counted(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    svc.new_change("case-self", "Case self review", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "case-self", track="standard")
    set_tasks(svc, "case-self")
    assert svc.prove("case-self")["passed"] is True
    base = cdir(root, "case-self")
    manifest = svc.ws.read_manifest(base)
    fp = compute_fingerprint(root, base, manifest)
    reviews_dir = base / "evidence" / "reviews"
    for index, reviewer in enumerate((" Alice ", "alice", "ALICE")):
        record = {
            "schema_version": 1,
            "change_id": "case-self",
            "reviewer": reviewer,
            "mode": "independent",
            "verdict": "pass",
            "notes": "Handwritten self approval should never count.",
            "recorded_at": f"2026-12-25T00:00:0{index}.000000Z",
            "fingerprint": fp.digest,
        }
        write_utf8(reviews_dir / f"self-{index}.json", json.dumps(record))
    report = svc.check("case-self")[0]
    assert "self-review-not-allowed" in _codes(report)
    assert "review-required" in _codes(report)
    assert "review-changes-requested" not in _codes(report)
    assert not report.verified
    with pytest.raises(ArchiveBlockedError):
        svc.archive("case-self")


# ----------------------------------------------------------------- doctor provenance (I2)


def test_doctor_detects_manifest_metadata_tampering_and_canonical_drift(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    svc.new_change("seed", "Seed", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "seed", track="light", script="seed_gate.py")
    set_tasks(svc, "seed")
    assert svc.prove("seed")["passed"] is True
    archived = svc.archive("seed")
    archive_dir = root / archived["archive_path"]
    manifest_path = archive_dir / "manifest.json"
    original_manifest = manifest_path.read_text(encoding="utf-8")
    canonical = svc.ws.canonical_path("auth")
    original_canonical = canonical.read_bytes()
    assert svc.doctor()["ok"] is True

    data = json.loads(original_manifest)
    data["title"] = "Tampered title"
    manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("field 'title' does not match" in error for error in result["errors"]), result["errors"]
    manifest_path.write_text(original_manifest, encoding="utf-8")
    assert svc.doctor()["ok"] is True

    data = json.loads(original_manifest)
    data["specs_after"]["auth"] = "0" * 64
    manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("does not match the latest archive manifest" in error for error in result["errors"]), result["errors"]
    manifest_path.write_text(original_manifest, encoding="utf-8")
    assert svc.doctor()["ok"] is True

    data = json.loads(original_manifest)
    data["policy_version"] = 999
    manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("policy_version 999" in error for error in result["errors"]), result["errors"]
    manifest_path.write_text(original_manifest, encoding="utf-8")
    assert svc.doctor()["ok"] is True

    # A valid-looking manual edit of the canonical spec is still drift: canonical
    # files may only change through archive.
    canonical.write_bytes(original_canonical + b"\n<!-- manual drift -->\n")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("does not match the latest archive manifest" in error for error in result["errors"]), result["errors"]
    canonical.write_bytes(original_canonical)
    assert svc.doctor()["ok"] is True


def test_doctor_detects_unproven_manual_canonical(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    canonical = svc.ws.canonical_path("auth")
    canonical.parent.mkdir(parents=True, exist_ok=True)
    canonical.write_text(
        "# Capability: auth\n\n## Requirements\n\n### FR-001 Manual\n"
        "The system MUST work.\n\n#### AC-001.1 Works\n- **Given** a\n- **When** b\n- **Then** c\n",
        encoding="utf-8",
    )
    result = svc.doctor()
    assert result["ok"] is False
    assert any("no archive provenance" in error for error in result["errors"]), result["errors"]


def test_doctor_detects_broken_archive_chain_and_operations_tampering(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    make_verified(svc, "one", title="First requirement", track="light", req_id="FR-001")
    first = svc.archive("one")
    make_verified(svc, "two", title="Second requirement", track="light", req_id="FR-002")
    second = svc.archive("two")
    assert svc.doctor()["ok"] is True
    first_dir = root / first["archive_path"]
    second_dir = root / second["archive_path"]
    second_manifest_path = second_dir / "manifest.json"
    second_original = second_manifest_path.read_text(encoding="utf-8")

    data = json.loads(second_original)
    data["specs_before"]["auth"] = "f" * 64
    second_manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("breaks the canonical chain for 'auth'" in error for error in result["errors"]), result["errors"]
    second_manifest_path.write_text(second_original, encoding="utf-8")
    assert svc.doctor()["ok"] is True

    data = json.loads(second_original)
    data["operations"]["added"] = ["FR-999"]
    second_manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("operations do not match" in error for error in result["errors"]), result["errors"]
    second_manifest_path.write_text(second_original, encoding="utf-8")
    assert svc.doctor()["ok"] is True

    # Linking the first archive's after-hash to the wrong value breaks the chain too.
    first_manifest_path = first_dir / "manifest.json"
    first_original = first_manifest_path.read_text(encoding="utf-8")
    first_data = json.loads(first_original)
    first_data["specs_after"]["auth"] = "e" * 64
    first_manifest_path.write_text(json.dumps(first_data, indent=2) + "\n", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("breaks the canonical chain for 'auth'" in error for error in result["errors"]), result["errors"]
    first_manifest_path.write_text(first_original, encoding="utf-8")
    assert svc.doctor()["ok"] is True


# ----------------------------------------------------------------- concurrency (G4)


def test_concurrent_task_updates_conflict_explicitly_and_lose_no_completed_work(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("concurrent", "Concurrent tasks", track="light", capabilities=["auth"], author="Alice")
    lines = ["# Tasks: concurrent", ""] + [
        f"- [ ] T{i:03d} [FR-001] Concurrent slice {i}" for i in range(1, 41)
    ]
    populate_single(svc, "concurrent", track="light", tasks_text="\n".join(lines) + "\n", script="concurrent_gate.py")

    def mark(index: int) -> tuple[str, str | None]:
        task_id = f"T{index:03d}"
        worker = SpecHelix.load(root)
        try:
            worker.set_task("concurrent", task_id, done=True)
            return task_id, None
        except HelixError as exc:
            return task_id, exc.message
        except Exception as exc:  # pragma: no cover - failure detail for debugging
            return task_id, f"UNEXPECTED {type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=16) as pool:
        outcomes = list(pool.map(mark, range(1, 41)))
    succeeded = [task_id for task_id, error in outcomes if error is None]
    failed = [(task_id, error or "") for task_id, error in outcomes if error is not None]
    assert succeeded, outcomes
    assert all("locked" in error.lower() and "UNEXPECTED" not in error for _task, error in failed), failed
    tasks_text = (cdir(root, "concurrent") / "tasks.md").read_text(encoding="utf-8")
    assert tasks_text.count("- [x] T") == len(succeeded), (len(succeeded), tasks_text)
    # Explicitly retrying the conflicts completes every slice; no update was lost.
    for task_id, _error in failed:
        svc.set_task("concurrent", task_id, done=True)
    report = svc.check("concurrent")[0]
    assert report.tasks_done() == 40
    assert "open-tasks" not in _codes(report)
    assert not list((root / ".spechelix" / "locks").glob("concurrent.lock"))
