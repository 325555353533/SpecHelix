"""Behavioral tests for evaluation.py validation branches (branch coverage)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import cdir, populate_single, run_cli, set_tasks

from spechelix.evaluation import active_review_requirements, evaluate_change
from spechelix.service import SpecHelix


def _codes(report) -> set[str]:
    return {issue.code for issue in report.issues}


def _base_change(svc: SpecHelix, change_id: str = "eval-base") -> str:
    svc.new_change(change_id, "Evaluation coverage", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="standard", capability="auth", req_id="FR-001")
    return change_id


def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _proved_evidence(svc: SpecHelix, change_id: str) -> Path:
    svc.new_change(change_id, "Evidence coverage", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="standard", capability="auth", req_id="FR-001")
    set_tasks(svc, change_id, ("T001",))
    assert svc.prove(change_id)["passed"] is True
    return sorted((cdir(svc.root, change_id) / "evidence" / "gates" / "tests").glob("*.json"))[-1]


def test_invalid_manifest_including_empty_issue_list(svc: SpecHelix, monkeypatch: pytest.MonkeyPatch) -> None:
    report = evaluate_change(svc.ws, "ghost")
    assert report.id == "ghost" and "invalid-manifest" in _codes(report)

    monkeypatch.setattr(
        type(svc.ws), "parse_manifest", lambda self, change_dir: (None, [])
    )
    report = evaluate_change(svc.ws, "ghost")
    assert report.issues[0].message == "change.json is missing"
    assert report.next_steps == [
        "Repair .spechelix/changes/ghost/change.json: change.json is missing"
    ]


def test_invalid_track_history_is_reported(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    manifest_path = cdir(svc.root, change_id) / "change.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["history"] = [
        {"event": "created", "track": "standard"},
        {"event": "retracked", "from": "standard", "to": "deep", "at": "not-a-time", "reason": "x"},
    ]
    _write_json(manifest_path, data)
    assert "track-history-invalid" in _codes(svc.check(change_id)[0])


def test_missing_proposal_design_tasks_and_gates(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    base = cdir(svc.root, change_id)
    (base / "proposal.md").unlink()
    (base / "tasks.md").unlink()
    (base / "gates.json").unlink()
    report = svc.check(change_id)[0]
    assert {"missing-proposal", "missing-tasks", "missing-gates"} <= _codes(report)


def test_spec_directory_shape_branches(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    specs = cdir(svc.root, change_id) / "specs"
    (specs / ".hidden").mkdir()
    (specs / "Bad Cap").mkdir()
    (specs / "extra").write_text("not a directory", encoding="utf-8")
    (specs / "billing").mkdir()
    report = svc.check(change_id)[0]
    assert "invalid-capability" in _codes(report)
    assert "unexpected-delta" in _codes(report)
    assert "missing-delta" in _codes(report)


def test_no_delta_branch(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    spec_file = cdir(svc.root, change_id) / "specs" / "auth" / "spec.md"
    spec_file.unlink()
    report = svc.check(change_id)[0]
    assert "missing-delta" in _codes(report)


def test_no_active_requirement_branch(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    spec = cdir(svc.root, change_id) / "specs" / "auth" / "spec.md"
    spec.write_text("# Delta Spec: auth\n\n## REMOVED Requirements\n", encoding="utf-8")
    report = svc.check(change_id)[0]
    assert "no-active-requirements" in _codes(report)


def test_non_normative_and_incomplete_scenario_branches(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    spec = cdir(svc.root, change_id) / "specs" / "auth" / "spec.md"
    text = spec.read_text(encoding="utf-8").replace("MUST", "may")
    text = "\n".join(line for line in text.splitlines() if "**Given**" not in line) + "\n"
    spec.write_text(text, encoding="utf-8")
    codes = _codes(svc.check(change_id)[0])
    assert "non-normative-requirement" in codes
    assert "incomplete-scenario" in codes


def test_duplicate_ids_across_capabilities(svc: SpecHelix) -> None:
    svc.new_change("eval-dup", "Duplicates", track="standard", capabilities=["auth", "billing"], author="Alice")
    populate_single(svc, "eval-dup", track="standard", capability="auth", req_id="FR-001")
    source = cdir(svc.root, "eval-dup") / "specs" / "auth" / "spec.md"
    target = cdir(svc.root, "eval-dup") / "specs" / "billing" / "spec.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        source.read_text(encoding="utf-8").replace("Delta Spec: auth", "Delta Spec: billing"),
        encoding="utf-8",
    )
    codes = _codes(svc.check("eval-dup")[0])
    assert "duplicate-requirement-id" in codes
    assert "duplicate-ac-id" in codes


def test_invalid_and_unreadable_canonical_spec(svc: SpecHelix, monkeypatch: pytest.MonkeyPatch) -> None:
    change_id = _base_change(svc)
    canonical = svc.ws.canonical_path("auth")
    canonical.parent.mkdir(parents=True, exist_ok=True)
    canonical.write_text(
        "# Capability: auth\n## Weird Section\n### Requirement: No identifier\n", encoding="utf-8"
    )
    codes = _codes(svc.check(change_id)[0])
    assert "invalid-canonical" in codes

    original_read_text = Path.read_text

    def fail_for_canonical(self: Path, *args, **kwargs):
        if self.resolve() == canonical.resolve():
            raise OSError("canonical unreadable")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fail_for_canonical)
    report = svc.check(change_id)[0]
    assert any(issue.code == "invalid-canonical" and "cannot be read" in issue.message for issue in report.issues)


def test_missing_tasks_and_task_reference_errors(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    (cdir(svc.root, change_id) / "tasks.md").unlink()
    assert "missing-tasks" in _codes(svc.check(change_id)[0])

    other_id = _base_change(svc, "eval-tasks-other")
    tasks = cdir(svc.root, other_id) / "tasks.md"
    tasks.write_text("# Tasks\n\n- [ ] T001 [FR-999] Unknown reference\n", encoding="utf-8")
    codes = _codes(svc.check(other_id)[0])
    assert "unknown-task-reference" in codes
    assert "uncovered-requirement" in codes


@pytest.mark.parametrize("contents", [b"null", b"{", b"\xff\xfe{\x00}\x00"])
def test_check_reports_invalid_gate_input_and_recovers(svc: SpecHelix, contents: bytes) -> None:
    change_id = "gate-input"
    svc.new_change(change_id, "Gate input", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="light")
    set_tasks(svc, change_id)
    path = cdir(svc.root, change_id) / "gates.json"
    original = path.read_bytes()
    path.write_bytes(contents)

    check = run_cli(svc.root, "check", change_id, "--json")
    assert check.returncode == 1 and check.stdout, check.stderr
    report = json.loads(check.stdout)
    assert not report["ok"] and not report["changes"][0]["verified"]
    issues = report["changes"][0]["issues"]
    assert sum(issue["code"] == "invalid-gates" for issue in issues) == 1
    assert svc.doctor()["compatibility"]["active_gates_schemas"] == {"unknown": 1}
    assert path.read_bytes() == contents

    path.write_bytes(original)
    assert svc.prove(change_id)["passed"]
    assert svc.check(change_id)[0].verified


def test_gate_mapping_errors(svc: SpecHelix) -> None:
    change_id = _base_change(svc)
    gates_path = cdir(svc.root, change_id) / "gates.json"
    document = json.loads(gates_path.read_text(encoding="utf-8"))
    document["gates"][0]["acceptance"] = ["AC-999.1"]
    _write_json(gates_path, document)
    report = svc.check(change_id)[0]
    codes = _codes(report)
    assert "unmapped-gate" in codes
    assert "acceptance-not-mapped" in codes


def test_active_review_requirements_unknown_track() -> None:
    assert active_review_requirements(SimpleNamespace(track="unknown")) == []


def _mutate_evidence(path: Path, mutate) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    "mode",
    [
        "not-object",
        "schema",
        "ids",
        "no-fingerprint",
        "no-recorded",
        "bad-exit",
        "bad-report-meta",
        "no-report-sha",
        "claims-result-without-report",
        "invalid-report-claims-green",
    ],
)
def test_invalid_gate_evidence_shape_variants(
    svc: SpecHelix, mode: str
) -> None:
    change_id = f"ev-invalid-{mode}"
    evidence = _proved_evidence(svc, change_id)

    def mutate(data):
        if mode == "not-object":
            return
        if mode == "schema":
            data["schema_version"] = 999
        elif mode == "ids":
            data["gate_id"] = "other"
        elif mode == "no-fingerprint":
            data.pop("fingerprint")
        elif mode == "no-recorded":
            data.pop("recorded_at")
        elif mode == "bad-exit":
            data["exit_code"] = "0"
        elif mode == "bad-report-meta":
            data["report"] = None
        elif mode == "no-report-sha":
            data["report"]["sha256"] = None
        elif mode == "claims-result-without-report":
            data["report"]["sha256"] = None
            report_path = cdir(svc.root, change_id) / "evidence" / "reports" / "tests.json"
            report_path.unlink()
        elif mode == "invalid-report-claims-green":
            report_path = cdir(svc.root, change_id) / "evidence" / "reports" / "tests.json"
            report_path.write_text("not a structured report", encoding="utf-8")
            data["report"]["sha256"] = hashlib.sha256(report_path.read_bytes()).hexdigest()

    if mode == "not-object":
        evidence.write_text("[]", encoding="utf-8")
    else:
        _mutate_evidence(evidence, mutate)

    report = svc.check(change_id)[0]
    assert "invalid-evidence" in _codes(report), mode
    assert report.gate_statuses[0].state == "invalid"
