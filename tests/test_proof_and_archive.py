from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import (
    cdir,
    finish_reviews,
    make_verified,
    populate_single,
    set_tasks,
    write_script,
    write_utf8,
)

import spechelix.service as service_module
from spechelix.errors import ArchiveBlockedError, HelixError
from spechelix.fingerprint import compute_fingerprint
from spechelix.service import SpecHelix


def _gate_evidence_files(root: Path, change_id: str, gate_id: str = "tests") -> list[Path]:
    return sorted((cdir(root, change_id) / "evidence" / "gates" / gate_id).glob("*.json"))


def _codes(report: object) -> set[str]:
    return {issue.code for issue in report.errors}  # type: ignore[attr-defined]


# --------------------------------------------------------------------- proof evidence


def test_failed_gate_evidence_then_fix_then_verified(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("proof", "Prove behavior", track="standard", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "proof",
        script="gate.py",
        script_code="import sys\nprint('failure detail', file=sys.stderr)\nsys.exit(3)\n",
    )
    set_tasks(svc, "proof")
    failed = svc.prove("proof")
    assert failed["passed"] is False
    item = failed["results"][0]
    assert item["gate"] == "tests" and item["exit_code"] == 3 and item["passed"] is False
    assert item["detail"] == "exit code 3"
    files = _gate_evidence_files(root, "proof")
    assert len(files) == 1
    record = json.loads(files[0].read_text(encoding="utf-8"))
    assert record["passed"] is False and record["exit_code"] == 3
    assert record["fingerprint"] == record["fingerprint_after"]
    assert "failure detail" in record["output"]["stderr_tail"]
    for key in ("stdout_sha256", "stderr_sha256", "stdout_bytes", "stderr_bytes"):
        assert key in record["output"]
    report = svc.check("proof")[0]
    assert report.phase == "implemented"
    assert "gate-failed" in _codes(report)
    assert report.gate_statuses[0].state == "failed"
    assert report.coverage["AC-001.1"] == "failed"
    assert not report.can_archive

    write_script(root, "gate.py", "print('now passing')\n")
    passed = svc.prove("proof")
    assert passed["passed"] is True
    assert passed["results"][0]["exit_code"] == 0
    report = svc.check("proof")[0]
    assert report.gate_statuses[0].state == "passed"
    assert "review-required" in _codes(report)
    finish_reviews(svc, "proof", track="standard")
    report = svc.check("proof")[0]
    assert report.verified, [issue.to_dict() for issue in report.errors]


def test_proof_becomes_stale_after_artifacts_or_source_change(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("stale", "Staleness", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "stale")
    set_tasks(svc, "stale")
    (root / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    result = svc.prove("stale")
    assert result["passed"] is True
    finish_reviews(svc, "stale", track="standard")
    assert svc.check("stale")[0].verified

    (root / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    report = svc.check("stale")[0]
    assert not report.verified and not report.can_archive
    assert "evidence-stale" in _codes(report)
    assert "review-required" in _codes(report)
    assert report.gate_statuses[0].state == "stale"
    assert report.acceptance_covered == 0 and report.coverage["AC-001.1"] == "stale"
    assert all(not review.fresh for review in report.reviews)

    result = svc.prove("stale")
    assert result["passed"] is True
    finish_reviews(svc, "stale", track="standard")
    assert svc.check("stale")[0].verified

    # Editing a requirement (delta) also invalidates proof and review freshness.
    delta = cdir(root, "stale") / "specs" / "auth" / "spec.md"
    delta.write_text(delta.read_text(encoding="utf-8") + "\n<!-- minor edit -->\n", encoding="utf-8")
    # A pure comment edit still changes bytes and therefore intentionally invalidates evidence.
    report = svc.check("stale")[0]
    assert "evidence-stale" in _codes(report)
    assert "review-required" in _codes(report)

    # Proposal and design are part of the proof input too.
    svc.prove("stale")
    finish_reviews(svc, "stale", track="standard")
    proposal = cdir(root, "stale") / "proposal.md"
    proposal.write_text(proposal.read_text(encoding="utf-8") + "\nExtra rationale.\n", encoding="utf-8")
    report = svc.check("stale")[0]
    assert "evidence-stale" in _codes(report)


def test_marking_tasks_done_does_not_invalidate_evidence(svc: SpecHelix) -> None:
    svc.new_change("task-stable", "Task checkboxes excluded", track="standard", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "task-stable",
        tasks_text=(
            "# Tasks: task-stable\n\n"
            "- [ ] T001 [FR-001] First vertical slice\n"
            "- [ ] T002 [FR-001] Second vertical slice\n"
        ),
    )
    assert svc.prove("task-stable")["passed"] is True
    set_tasks(svc, "task-stable", ("T001", "T002"))
    report = svc.check("task-stable")[0]
    assert report.gate_statuses[0].state == "passed"
    assert "evidence-stale" not in _codes(report)
    assert report.phase == "implemented"


def test_proof_fails_when_gate_mutates_workspace_and_when_it_times_out(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("mutate", "Mutating gate", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "mutate",
        track="light",
        script="mutate.py",
        script_code="from pathlib import Path\nPath('mutated.txt').write_text('changed', encoding='utf-8')\nprint('ok')\n",
    )
    result = svc.prove("mutate")
    assert result["passed"] is False
    item = result["results"][0]
    assert item["exit_code"] == 0
    assert item["fingerprint_changed"] is True
    assert item["passed"] is False
    assert "workspace changed" in item["detail"]
    report = svc.check("mutate")[0]
    # The gate changed the inputs, so its evidence is now stale as well as failed.
    assert "evidence-stale" in _codes(report)
    assert report.gate_statuses[0].state == "stale"
    assert not report.verified
    record = json.loads(_gate_evidence_files(root, "mutate")[-1].read_text(encoding="utf-8"))
    assert record["fingerprint"] != record["fingerprint_after"]
    assert record["passed"] is False
    (root / "mutated.txt").unlink()

    svc.new_change("slow", "Slow gate", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "slow",
        track="light",
        script="slow.py",
        script_code="import time\ntime.sleep(5)\nprint('too late')\n",
    )
    import time as _time

    started = _time.monotonic()
    result = svc.prove("slow", timeout=1)
    elapsed = _time.monotonic() - started
    assert elapsed < 4.0, f"timeout should terminate the process tree promptly, took {elapsed:.1f}s"
    assert result["passed"] is False
    item = result["results"][0]
    assert item["timed_out"] is True
    assert item["exit_code"] is None
    assert "Timed out" in item["detail"]
    report = svc.check("slow")[0]
    assert "gate-failed" in _codes(report)
    assert report.gate_statuses[0].state == "failed"


def test_prove_requires_valid_gate_selection_and_mapping(svc: SpecHelix) -> None:
    svc.new_change("select", "Select gates", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "select")
    with pytest.raises(HelixError, match="Unknown gate"):
        svc.prove("select", gate_ids=["nope"])
    with pytest.raises(HelixError, match="timeout"):
        svc.prove("select", timeout=0)
    gates_path = cdir(svc.root, "select") / "gates.json"
    gates_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "gates": [
                    {
                        "id": "tests",
                        "command": "echo hi",
                        "acceptance": ["AC-999.1"],
                        "report": {"format": "spechelix-json", "path": "evidence/reports/tests.json"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(HelixError, match="not in this change"):
        svc.prove("select")
    gates_path.write_text(json.dumps({"schema_version": 2, "gates": []}), encoding="utf-8")
    with pytest.raises(HelixError, match="No verification gates"):
        svc.prove("select")
    with pytest.raises(HelixError, match="Unknown active change"):
        svc.prove("missing-change")


def test_invalid_or_tampered_evidence_is_flagged(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("evidence-check", "Check evidence", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "evidence-check", track="light", script="checks.py")
    set_tasks(svc, "evidence-check")
    assert svc.prove("evidence-check")["passed"] is True
    files = _gate_evidence_files(root, "evidence-check")
    original = files[0].read_text(encoding="utf-8")
    files[0].write_text("not json", encoding="utf-8")
    report = svc.check("evidence-check")[0]
    assert "invalid-evidence" in _codes(report)
    assert report.gate_statuses[0].state == "invalid"
    assert not report.verified

    # A correctly shaped record for a different command is stale relative to gates.
    data = json.loads(original)
    data["command"] = "echo forged"
    files[0].write_text(json.dumps(data), encoding="utf-8")
    report = svc.check("evidence-check")[0]
    assert "evidence-stale" in _codes(report)
    assert report.gate_statuses[0].state == "stale"

    files[0].write_text(original, encoding="utf-8")
    assert svc.check("evidence-check")[0].verified


# --------------------------------------------------------------------- reviews and independence


def test_self_review_file_is_never_counted(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("self-review", "Self review", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "self-review")
    set_tasks(svc, "self-review")
    assert svc.prove("self-review")["passed"] is True
    cdir_path = cdir(root, "self-review")
    manifest = svc.ws.read_manifest(cdir_path)
    fp = compute_fingerprint(root, cdir_path, manifest)
    review = {
        "schema_version": 1,
        "change_id": "self-review",
        "reviewer": "Alice",
        "mode": "independent",
        "verdict": "pass",
        "notes": "Self approval should not count.",
        "recorded_at": "2026-12-25T00:00:00.000000Z",
        "fingerprint": fp.digest,
    }
    write_utf8(cdir_path / "evidence" / "reviews" / "self.json", json.dumps(review))
    report = svc.check("self-review")[0]
    assert "self-review-not-allowed" in _codes(report)
    assert "review-required" in _codes(report)
    assert not report.verified
    with pytest.raises(HelixError, match="cannot be the change author"):
        svc.record_review(
            "self-review", reviewer="ALICE", mode="independent", verdict="pass", notes="same person"
        )


def test_review_validation_and_multiple_modes(svc: SpecHelix) -> None:
    svc.new_change("revs", "Reviews", track="deep", capabilities=["auth"], author="Alice")
    populate_single(svc, "revs", track="deep")
    set_tasks(svc, "revs")
    svc.prove("revs")
    with pytest.raises(HelixError, match="non-empty"):
        svc.record_review("revs", reviewer="Bob", mode="independent", verdict="pass", notes="  ")
    with pytest.raises(HelixError, match="mode"):
        svc.record_review("revs", reviewer="Bob", mode="other", verdict="pass", notes="x")
    with pytest.raises(HelixError, match="verdict"):
        svc.record_review("revs", reviewer="Bob", mode="independent", verdict="maybe", notes="x")
    with pytest.raises(HelixError, match="Reviewer"):
        svc.record_review("revs", reviewer="", mode="independent", verdict="pass", notes="x")
    svc.record_review("revs", reviewer="Bob", mode="independent", verdict="pass", notes="Checked spec and tests.")
    report = svc.check("revs")[0]
    # Deep needs adversarial; Bob's independent pass is not enough.
    assert "review-required" in _codes(report)
    assert len(report.reviews) == 1 and report.reviews[0].fresh
    svc.record_review("revs", reviewer="Carol", mode="adversarial", verdict="pass", notes="Tried to bypass expiry.")
    report = svc.check("revs")[0]
    assert report.verified


def test_review_shape_errors_are_reported(svc: SpecHelix) -> None:
    svc.new_change("badrev", "Bad review", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "badrev")
    set_tasks(svc, "badrev")
    svc.prove("badrev")
    review_dir = cdir(svc.root, "badrev") / "evidence" / "reviews"
    write_utf8(review_dir / "bad.json", json.dumps({"schema_version": 1, "reviewer": "Bob"}))
    report = svc.check("badrev")[0]
    assert "invalid-review" in _codes(report)
    assert "review-required" in _codes(report)


# --------------------------------------------------------------------- baseline, rebase, concurrency


def test_second_change_goes_stale_then_rebase_allows_clean_merge(svc: SpecHelix) -> None:
    root = svc.root
    make_verified(svc, "first", title="First requirement", req_id="FR-001")
    make_verified(svc, "second", title="Second requirement", req_id="FR-002")
    svc.archive("first")
    canonical = svc.ws.canonical_path("auth")
    first_content = canonical.read_text(encoding="utf-8")
    assert "FR-001" in first_content and "FR-002" not in first_content

    report = svc.check("second")[0]
    assert report.baseline_stale and not report.verified
    assert "baseline-stale" in _codes(report)
    with pytest.raises(ArchiveBlockedError):
        svc.archive("second")
    assert canonical.read_text(encoding="utf-8") == first_content

    with pytest.raises(HelixError, match="reason"):
        svc.rebase("second", reason="   ")
    report = svc.rebase("second", reason="FR-002 is independent of FR-001 and remains satisfied.")
    assert report.baseline_stale is False
    # Accepting a new baseline changes the fingerprint: old proof and review are stale.
    assert not report.verified
    assert "evidence-stale" in _codes(report) and "review-required" in _codes(report)
    with pytest.raises(ArchiveBlockedError):
        svc.archive("second")
    manifest = json.loads((cdir(root, "second") / "change.json").read_text(encoding="utf-8"))
    assert manifest["history"][-1]["event"] == "rebased"
    assert "FR-002" in manifest["history"][-1]["reason"]
    assert svc.prove("second")["passed"] is True
    finish_reviews(svc, "second", track="standard")
    assert svc.check("second")[0].verified
    result = svc.archive("second")
    spec_text = canonical.read_text(encoding="utf-8")
    assert "FR-001" in spec_text and "FR-002" in spec_text
    assert result["specs_before"]["auth"] != result["specs_after"]["auth"]
    assert svc.doctor()["ok"] is True


def test_conflicting_concurrent_added_requirement_is_blocked_after_rebase(svc: SpecHelix) -> None:
    make_verified(svc, "add-one", title="First add", req_id="FR-001")
    make_verified(svc, "add-dup", title="Duplicate add", req_id="FR-001")
    svc.archive("add-one")
    report = svc.check("add-dup")[0]
    assert "baseline-stale" in _codes(report)
    report = svc.rebase("add-dup", reason="Trying to reconcile duplicate addition.")
    assert "delta-conflict" in _codes(report)
    assert report.phase == "draft" and not report.can_archive
    with pytest.raises(ArchiveBlockedError):
        svc.archive("add-dup")
    spec_text = svc.ws.canonical_path("auth").read_text(encoding="utf-8")
    assert spec_text.count("### FR-001") == 1


def test_archive_rollback_restores_canonical_and_active_change_on_failure(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = svc.root
    make_verified(svc, "rollback-test", title="Rollback test")
    original_write_json = service_module.write_json

    def failing_write_json(path: Path, value: object) -> None:
        if Path(path).name == "manifest.json":
            raise OSError("simulated disk full")
        original_write_json(path, value)

    monkeypatch.setattr(service_module, "write_json", failing_write_json)
    with pytest.raises(HelixError, match="rolled back"):
        svc.archive("rollback-test")
    # Canonical spec created by the failed attempt was removed; active change was restored.
    assert not svc.ws.canonical_path("auth").exists()
    assert cdir(root, "rollback-test").is_dir()
    assert (cdir(root, "rollback-test") / "change.json").is_file()
    assert not list(svc.ws.archive_dir.iterdir())
    assert svc.check("rollback-test")[0].verified

    monkeypatch.setattr(service_module, "write_json", original_write_json)
    result = svc.archive("rollback-test")
    assert svc.ws.canonical_path("auth").is_file()
    assert not cdir(root, "rollback-test").exists()
    assert (root / result["archive_path"] / "manifest.json").is_file()
    assert svc.doctor()["ok"] is True


def test_archive_blocks_invalid_other_canonical_and_global_duplicate(svc: SpecHelix) -> None:
    make_verified(svc, "dup-across", title="Auth requirement", capability="auth", req_id="FR-001")
    other = svc.ws.canonical_path("billing")
    write_utf8(
        other,
        "# Capability: billing\n\n## Requirements\n\n### FR-001 Billing clash\n"
        "The system MUST bill.\n\n#### AC-001.1 Bill\n- **Given** x\n- **When** y\n- **Then** z\n",
    )
    # The other capability now already owns FR-001 and AC-001.1, so check flags the cross-capability collision.
    report = svc.check("dup-across")[0]
    assert "cross-capability-duplicate" in _codes(report)
    assert not report.verified
    with pytest.raises(ArchiveBlockedError):
        svc.archive("dup-across")


@pytest.mark.parametrize(
    ("req_id", "ac_id", "collision"),
    [("FR-001", "AC-003.1", "FR-001"), ("FR-003", "AC-001.1", "AC-001.1")],
)
def test_check_includes_unchanged_requirements_in_touched_capabilities(
    svc: SpecHelix, req_id: str, ac_id: str, collision: str
) -> None:
    make_verified(svc, "seed", capability="auth", track="light")
    svc.archive("seed")
    svc.new_change("extend", "Extend both", track="light", capabilities=["auth", "billing"])
    populate_single(
        svc, "extend", track="light", capability="auth", req_id="FR-002",
        gate_acceptance=["AC-002.1", ac_id],
        tasks_text=f"- [x] T001 [FR-002, {req_id}] Extend both capabilities\n",
    )
    billing = cdir(svc.root, "extend") / "specs" / "billing" / "spec.md"
    write_utf8(
        billing, f"## ADDED\n### {req_id} Tax\nInvoices MUST show tax.\n"
        f"#### {ac_id} Display\nGiven an invoice, When opened, Then tax is shown.\n",
    )
    assert svc.prove("extend")["passed"]
    report = svc.check("extend")[0]
    assert not report.can_archive and not report.canonical_ready
    assert len(report.errors) == 1
    assert report.errors[0].code == "cross-capability-duplicate"
    assert collision in report.errors[0].message and "auth" in report.errors[0].message


def test_check_allows_an_acceptance_id_released_by_a_modified_requirement(svc: SpecHelix) -> None:
    make_verified(svc, "seed", capability="auth", track="light")
    svc.archive("seed")
    svc.new_change("move", "Move one scenario", track="standard", capabilities=["auth", "billing"], author="Alice")
    populate_single(
        svc, "move", capability="billing", req_id="FR-002", ac_id="AC-001.1",
        gate_acceptance=["AC-001.1", "AC-001.2"],
        tasks_text="- [x] T001 [FR-001, FR-002] Move scenario\n",
    )
    write_utf8(
        cdir(svc.root, "move") / "specs" / "auth" / "spec.md",
        "## MODIFIED\n### FR-001 Expiry\nSessions MUST expire.\n"
        "#### AC-001.2 Timeout\nGiven a session, When idle, Then it expires.\n",
    )
    assert svc.prove("move")["passed"]
    finish_reviews(svc, "move")
    assert svc.check("move")[0].can_archive
    svc.archive("move")
    assert svc.doctor()["ok"]


# --------------------------------------------------------------------- doctor and archive integrity


def test_doctor_ok_then_detects_archive_tampering_and_missing_files(svc: SpecHelix) -> None:
    root = svc.root
    canonical = svc.ws.canonical_path("auth")
    canonical.parent.mkdir(parents=True, exist_ok=True)
    canonical.write_text("# Capability: auth\n\n## Requirements\n\nNo active requirements.\n", encoding="utf-8")
    make_verified(svc, "tamper", title="Tamper test")
    result = svc.archive("tamper")
    archive_dir = root / result["archive_path"]
    first_doctor = svc.doctor()
    assert first_doctor["ok"] is True
    assert first_doctor["archived_changes"] == 1

    archived_proposal = archive_dir / "proposal.md"
    archived_proposal.write_text(archived_proposal.read_text(encoding="utf-8") + "\nTampered.\n", encoding="utf-8")
    second = svc.doctor()
    assert second["ok"] is False
    assert any("integrity check failed" in error for error in second["errors"])

    # Restore and instead remove an archived evidence file.
    archived_proposal.write_text(archived_proposal.read_text(encoding="utf-8").replace("\nTampered.\n", ""), encoding="utf-8")
    assert svc.doctor()["ok"] is True
    evidence_files = list((archive_dir / "evidence" / "gates" / "tests").glob("*.json"))
    assert evidence_files
    evidence_files[0].unlink()
    third = svc.doctor()
    assert third["ok"] is False
    assert any("missing=" in error for error in third["errors"])


def test_doctor_reports_bad_canonical_and_unfinished_active_change(svc: SpecHelix) -> None:
    canonical = svc.ws.canonical_path("auth")
    write_utf8(
        canonical,
        "# Capability: auth\n\n## Requirements\n\n### Requirement: No stable id\nMust exist.\n",
    )
    result = svc.doctor()
    assert result["ok"] is False
    assert any("Canonical spec 'auth'" in error for error in result["errors"])

    canonical.unlink()
    canonical.parent.rmdir()
    svc.new_change("wip", "Work in progress", track="light", capabilities=["auth"], author="Alice")
    result = svc.doctor()
    assert result["ok"] is True
    assert result["active_changes"] == 1
    assert any("wip" in warning for warning in result["warnings"])


def test_doctor_checks_agents_block_and_missing_skill(svc: SpecHelix) -> None:
    (svc.root / "AGENTS.md").unlink()
    (svc.root / ".spechelix" / "skills" / "spechelix" / "SKILL.md").unlink()
    result = svc.doctor()
    assert result["ok"] is False
    assert any("Missing required skill" in error for error in result["errors"])
    assert any("AGENTS.md" in warning for warning in result["warnings"])


def test_trace_includes_reviews_and_removed_requirement_shapes(svc: SpecHelix) -> None:
    make_verified(svc, "traceable", title="Traceable")
    trace = svc.trace("traceable")
    assert trace["change"]["verified"] is True
    assert trace["requirements"][0]["acceptance"][0]["gates"][0]["state"] == "passed"
    assert trace["reviews"][0]["mode"] == "independent"
    report = svc.check("traceable")[0]
    assert report.acceptance_total == 1 and report.acceptance_covered == 1
    with pytest.raises(HelixError, match="Unknown active change"):
        svc.trace("missing")
    with pytest.raises(HelixError, match="Unknown active change"):
        svc.archive("missing")
    with pytest.raises(HelixError, match="Unknown active change"):
        svc.record_review("missing", reviewer="Bob", mode="independent", verdict="pass", notes="x")
