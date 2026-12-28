"""PR-03: every gate has independent before/after strict reads."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from conftest import cdir, command_for, populate_single, run_cli, set_tasks, wrapped_gate_command

from spechelix import service as service_module
from spechelix.errors import HelixError
from spechelix.fingerprint import fingerprint_diagnostics
from spechelix.service import SpecHelix


def _five_gate_light_change(svc: SpecHelix, change_id: str) -> None:
    svc.new_change(change_id, "Independent recheck", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        change_id,
        track="light",
        capability="auth",
        req_id="FR-001",
        script="check.py",
        script_code="print('gate green')\n",
        gate_id="g1",
    )
    gates_path = cdir(svc.root, change_id) / "gates.json"
    document = json.loads(gates_path.read_text(encoding="utf-8"))
    base = document["gates"][0]
    gates = []
    for number in range(1, 6):
        gate_id = f"g{number}"
        gates.append(
            {
                **base,
                "id": gate_id,
                "command": wrapped_gate_command(svc.root, "check.py", change_id, gate_id),
                "report": {
                    "format": "spechelix-json",
                    "path": f"evidence/reports/{gate_id}.json",
                },
            }
        )
    document["gates"] = gates
    gates_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    set_tasks(svc, change_id, ("T001",))


def _run_prove(svc: SpecHelix, change_id: str) -> tuple[dict, int]:
    with fingerprint_diagnostics() as diag:
        result = svc.prove(change_id)
    return result, diag.compute_calls


def test_prove_strictly_rechecks_before_and_after_each_of_five_gates(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "strict-five"
    _five_gate_light_change(svc, change_id)
    original = svc._strict_change_state
    states = []

    def spy(cdir_path: Path):
        state = original(cdir_path)
        states.append(state)
        return state

    monkeypatch.setattr(svc, "_strict_change_state", spy)
    result, compute_calls = _run_prove(svc, change_id)
    assert result["passed"] is True
    assert [item["gate"] for item in result["results"]] == ["g1", "g2", "g3", "g4", "g5"]
    assert compute_calls == 10, "five gates => five before + five after fingerprint reads"
    assert len(states) == 10 and len({id(state) for state in states}) == 10
    for index in range(0, 10, 2):
        before, after = states[index], states[index + 1]
        assert before.fingerprint.digest == after.fingerprint.digest
        assert before.manifest == after.manifest


@pytest.mark.parametrize("case", ["cleanup", "shared-path"])
def test_prove_catches_earlier_report_lost_during_a_later_gate(svc: SpecHelix, case: str) -> None:
    change_id = "report-recheck"
    _five_gate_light_change(svc, change_id)
    base = cdir(svc.root, change_id)
    path = base / "gates.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["gates"] = document["gates"][:2]
    g1, g2 = document["gates"]
    first = (base / g1["report"]["path"]).relative_to(svc.root).as_posix()
    second = svc.root / "second.py"
    if case == "cleanup":
        g2["command"] = wrapped_gate_command(svc.root, "second.py", change_id, "g2")
        second.write_text(f"from pathlib import Path\nPath({first!r}).unlink()\n", encoding="utf-8")
    else:
        # Each gate writes a valid green report, but with different counts.
        g2["command"] = command_for("second.py")
        g2["report"] = g1["report"]
        counts = json.dumps({
            "schema_version": 1, "tests_run": 2, "tests_passed": 2,
            "tests_failed": 0, "tests_errors": 0, "tests_skipped": 0,
        })
        second.write_text(
            f"from pathlib import Path\nPath({first!r}).write_text({counts!r}, encoding='utf-8')\n",
            encoding="utf-8",
        )
    path.write_text(json.dumps(document), encoding="utf-8")

    proof = run_cli(svc.root, "prove", change_id, "--all", "--json")
    assert proof.returncode == 1, proof.stderr
    payload = json.loads(proof.stdout)
    assert not payload["passed"]
    earlier, later = payload["results"]
    assert not earlier["passed"] and earlier["exit_code"] == 0
    assert first in earlier["detail"]
    assert later["passed"]
    assert not svc.check(change_id)[0].verified

    g2["command"] = wrapped_gate_command(svc.root, "check.py", change_id, "g2")
    g2["report"] = {"format": "spechelix-json", "path": "evidence/reports/g2.json"}
    path.write_text(json.dumps(document), encoding="utf-8")
    assert svc.prove(change_id)["passed"]
    assert svc.check(change_id)[0].verified


def _mutation_script(change_id: str, kind: str) -> str:
    return "\n".join(
        [
            "from pathlib import Path",
            "import json",
            "root = Path('.').resolve()",
            f"cdir = root / '.spechelix' / 'changes' / {change_id!r}",
            f"kind = {kind!r}",
            "if kind == 'source':",
            "    (root / 'app.py').write_text('changed during the gate\\n', encoding='utf-8')",
            "elif kind == 'track':",
            "    p = cdir / 'change.json'",
            "    d = json.loads(p.read_text(encoding='utf-8'))",
            "    d['track'] = 'standard'",
            "    p.write_text(json.dumps(d), encoding='utf-8')",
            "elif kind == 'baseline':",
            "    p = cdir / 'change.json'",
            "    d = json.loads(p.read_text(encoding='utf-8'))",
            "    d['baseline']['auth'] = '0' * 64",
            "    p.write_text(json.dumps(d), encoding='utf-8')",
            "elif kind == 'spec':",
            "    p = cdir / 'specs' / 'auth' / 'spec.md'",
            "    p.write_text(p.read_text(encoding='utf-8') + '\\nChanged during gate.\\n', encoding='utf-8')",
            "elif kind == 'gate':",
            "    p = cdir / 'gates.json'",
            "    d = json.loads(p.read_text(encoding='utf-8'))",
            "    d['gates'][0]['command'] += ' --changed-during-gate'",
            "    p.write_text(json.dumps(d), encoding='utf-8')",
            "print('gate script finished')",
            "",
        ]
    )


@pytest.mark.parametrize("kind", ["source", "track", "baseline", "spec", "gate"])
def test_prove_detects_mid_gate_source_or_config_change(svc: SpecHelix, kind: str) -> None:
    change_id = "strict-mutate"
    svc.new_change(change_id, "Mutates during gate", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        change_id,
        track="light",
        capability="auth",
        req_id="FR-001",
        script="mutate.py",
        script_code=_mutation_script(change_id, kind),
        gate_id="g1",
    )
    set_tasks(svc, change_id, ("T001",))
    result, compute_calls = _run_prove(svc, change_id)

    assert compute_calls == 2
    assert result["passed"] is False
    item = result["results"][0]
    assert item["passed"] is False
    assert item["fingerprint_changed"] is True
    record = json.loads((svc.root / item["evidence_path"]).read_text(encoding="utf-8"))
    assert record["passed"] is False
    assert record["fingerprint_changed"] is True
    assert record["fingerprint_after"] != record["fingerprint"]
    # The v0.4 evidence key set stays append-only-compatible: config/plan
    # drift is surfaced via fingerprint_changed, not a new key.
    assert "config_changed" not in record


def test_prove_stops_after_between_gate_config_drift(svc: SpecHelix) -> None:
    change_id = "strict-between"
    svc.new_change(change_id, "Drift between gates", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        change_id,
        track="light",
        capability="auth",
        req_id="FR-001",
        script="mutate_track.py",
        script_code=_mutation_script(change_id, "track"),
        gate_id="g1",
    )
    (svc.root / "second_gate.py").write_text(
        "from pathlib import Path\nPath('second-gate-ran.txt').write_text('ran', encoding='utf-8')\nprint('ok')\n",
        encoding="utf-8",
    )
    gates_path = cdir(svc.root, change_id) / "gates.json"
    document = json.loads(gates_path.read_text(encoding="utf-8"))
    second = dict(document["gates"][0])
    second["id"] = "g2"
    second["command"] = wrapped_gate_command(svc.root, "second_gate.py", change_id, "g2")
    second["report"] = {"format": "spechelix-json", "path": "evidence/reports/g2.json"}
    document["gates"].append(second)
    gates_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    set_tasks(svc, change_id, ("T001",))

    result, compute_calls = _run_prove(svc, change_id)
    assert result["passed"] is False
    assert len(result["results"]) == 1
    assert compute_calls == 2
    assert not (svc.root / "second-gate-ran.txt").exists(), "the stale plan must not run remaining gates"


def test_archive_has_full_two_g_plus_two_verification_events(svc: SpecHelix) -> None:
    change_id = "strict-archive"
    _five_gate_light_change(svc, change_id)
    proven, prove_calls = _run_prove(svc, change_id)
    assert proven["passed"] is True and prove_calls == 10

    assert svc.check(change_id)[0].can_archive
    with fingerprint_diagnostics() as diag:
        result = svc.archive(change_id)

    assert result["reverified"] is True
    assert diag.compute_calls == 12, "archive = initial evaluation + 2*5 gate reads + final evaluation"
    assert len(result["reverification"]) == 5
    assert result["reverification"] == result["manifest"]["archive_reverification"]["results"]


def test_record_review_reports_inconsistent_gates_as_strict_error(svc: SpecHelix) -> None:
    change_id = "strict-review"
    svc.new_change(change_id, "Strict review", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="standard", capability="auth", req_id="FR-001")
    gates_path = cdir(svc.root, change_id) / "gates.json"
    gates_path.write_text("{not valid json", encoding="utf-8")

    with pytest.raises(HelixError, match=r"Cannot parse gates\.json"):
        svc.record_review(
            change_id,
            reviewer="Bob Reviewer",
            mode="independent",
            verdict="pass",
            notes="Checked the implementation and residual risks.",
        )


def test_prove_rejects_fingerprint_drift_between_two_gate_reads(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "strict-between-fp"
    _five_gate_light_change(svc, change_id)
    original_prove_one = svc._prove_one
    seen_gates: list[str] = []

    def spy_prove_one(*args, **kwargs):
        result = original_prove_one(*args, **kwargs)
        gate = args[2]
        seen_gates.append(gate.id)
        if gate.id == "g1":
            # Drift after gate 1's after-state and evidence write, before gate 2.
            (svc.root / "app.py").write_text("drifted between gates\n", encoding="utf-8")
        return result

    monkeypatch.setattr(svc, "_prove_one", spy_prove_one)
    executed: list[str] = []
    real_run_gate = service_module._run_gate_command

    def spy_run_gate(command: str, cwd: Path, timeout: int):
        executed.append(command)
        return real_run_gate(command, cwd, timeout)

    monkeypatch.setattr(service_module, "_run_gate_command", spy_run_gate)
    with pytest.raises(HelixError, match="Fingerprint changed between gates"):
        svc.prove(change_id, gate_ids=["g1", "g2"])
    assert seen_gates == ["g1"]
    assert len(executed) == 1, "the next gate must not start after a binding drift"


@pytest.mark.parametrize("change_report", ["replace", "delete"])
def test_prove_rejects_report_changed_after_validation(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch, change_report: str
) -> None:
    change_id = "strict-report-race"
    svc.new_change(change_id, "Report race", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        change_id,
        track="light",
        capability="auth",
        req_id="FR-001",
        script="check.py",
        script_code="print('ok')\n",
        gate_id="g1",
    )
    set_tasks(svc, change_id, ("T001",))
    report_path = cdir(svc.root, change_id) / "evidence" / "reports" / "g1.json"
    original_validate = service_module.validate_report_bytes
    changed = [False]
    validated_sha = [None]

    def validate_then_change(data, report_format):
        result = original_validate(data, report_format)
        if not changed[0]:
            changed[0] = True
            validated_sha[0] = hashlib.sha256(data).hexdigest()
            if change_report == "delete":
                report_path.unlink()
            else:
                report_path.write_text(
                    json.dumps(
                        {
                            "schema_version": 1,
                            "tests_run": 1,
                            "tests_passed": 0,
                            "tests_failed": 1,
                            "tests_errors": 0,
                            "tests_skipped": 0,
                        }
                    ),
                    encoding="utf-8",
                )
        return result

    monkeypatch.setattr(service_module, "validate_report_bytes", validate_then_change)
    result = svc.prove(change_id)
    assert result["passed"] is False
    item = result["results"][0]
    assert item["passed"] is False and item["fingerprint_changed"] is True
    record = json.loads((svc.root / item["evidence_path"]).read_text(encoding="utf-8"))
    assert record["passed"] is False
    if change_report == "replace":
        assert record["report"]["sha256"] == validated_sha[0]
        assert record["report"]["sha256"] != hashlib.sha256(report_path.read_bytes()).hexdigest()


def test_archive_rejects_final_evaluation_using_old_evidence(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "strict-archive-old"
    _five_gate_light_change(svc, change_id)
    assert svc.prove(change_id)["passed"] is True
    assert svc.check(change_id)[0].can_archive
    original_evaluate = service_module.evaluate_change
    calls = [0]
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"

    def evaluate_then_drop_archive_evidence(workspace, cid, *, scope=None):
        calls[0] += 1
        if calls[0] == 2:
            # Final evaluation: fresh archive evidence has disappeared, but old
            # prove evidence remains green for the same fingerprint.
            for path in gates_dir.rglob("*.json"):
                if json.loads(path.read_text(encoding="utf-8")).get("purpose") == "archive":
                    path.unlink()
        return original_evaluate(workspace, cid, scope=scope)

    monkeypatch.setattr(service_module, "evaluate_change", evaluate_then_drop_archive_evidence)
    with pytest.raises(HelixError, match="not using the evidence produced by this rerun"):
        svc.archive(change_id)
    assert calls[0] == 2
    assert not svc.ws.canonical_path("auth").exists(), "no canonical spec may be written on this refusal"
    assert cdir(svc.root, change_id).is_dir()


def test_archive_rejects_same_path_old_evidence_substitution(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "strict-archive-content"
    _five_gate_light_change(svc, change_id)
    assert svc.prove(change_id)["passed"] is True
    assert svc.check(change_id)[0].can_archive
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"
    original_dir_hashes = service_module._dir_hashes
    mutated = [False]

    def replace_with_old_prove_evidence(path: Path) -> dict[str, str]:
        if not mutated[0]:
            for gate_dir in gates_dir.iterdir():
                files = sorted(gate_dir.glob("*.json"))
                parsed = [
                    (file, json.loads(file.read_text(encoding="utf-8"))) for file in files
                ]
                old_proof = next(
                    (file for file, data in parsed if data.get("purpose") == "prove"), None
                )
                new_archive = next(
                    (file for file, data in parsed if data.get("purpose") == "archive"), None
                )
                if old_proof is not None and new_archive is not None:
                    new_archive.write_bytes(old_proof.read_bytes())
                    mutated[0] = True
                    break
        return original_dir_hashes(path)

    monkeypatch.setattr(service_module, "_dir_hashes", replace_with_old_prove_evidence)
    with pytest.raises(HelixError, match="archive-purpose record"):
        svc.archive(change_id)
    assert mutated[0] is True
    assert not svc.ws.canonical_path("auth").exists()


def test_archive_rejects_purpose_flip_before_final_evaluation(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "strict-archive-purpose"
    _five_gate_light_change(svc, change_id)
    assert svc.prove(change_id)["passed"] is True
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"
    original_evaluate = service_module.evaluate_change
    calls = [0]

    def flip_purpose(workspace, cid, *, scope=None):
        calls[0] += 1
        if calls[0] == 2:
            for path in gates_dir.rglob("*.json"):
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("purpose") == "archive":
                    data["purpose"] = "prove"
                    path.write_text(json.dumps(data), encoding="utf-8")
        return original_evaluate(workspace, cid, scope=scope)

    monkeypatch.setattr(service_module, "evaluate_change", flip_purpose)
    with pytest.raises(HelixError, match="archive-purpose record"):
        svc.archive(change_id)
    assert calls[0] == 2
    assert not svc.ws.canonical_path("auth").exists()


def test_archive_rejects_report_deleted_after_final_evaluation(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "strict-archive-report"
    _five_gate_light_change(svc, change_id)
    assert svc.prove(change_id)["passed"] is True
    gates_dir = cdir(svc.root, change_id) / "evidence" / "gates"
    original_dir_hashes = service_module._dir_hashes
    mutated = [False]

    def delete_report(path: Path) -> dict[str, str]:
        if not mutated[0]:
            for gate_dir in gates_dir.iterdir():
                files = sorted(gate_dir.glob("*.json"))
                archive_file = next(
                    (
                        file
                        for file in files
                        if json.loads(file.read_text(encoding="utf-8")).get("purpose") == "archive"
                    ),
                    None,
                )
                if archive_file is not None:
                    data = json.loads(archive_file.read_text(encoding="utf-8"))
                    report_rel = data["report"]["path"]
                    (cdir(svc.root, change_id) / report_rel).unlink()
                    mutated[0] = True
                    break
        return original_dir_hashes(path)

    monkeypatch.setattr(service_module, "_dir_hashes", delete_report)
    with pytest.raises(HelixError, match="missing from the artifact snapshot"):
        svc.archive(change_id)
    assert mutated[0] is True
    assert not svc.ws.canonical_path("auth").exists()


def test_prove_requires_a_regular_report_file(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "strict-report-file"
    svc.new_change(change_id, "Report file type", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        change_id,
        track="light",
        capability="auth",
        req_id="FR-001",
        script="check.py",
        script_code="print('ok')\n",
        gate_id="g1",
    )
    set_tasks(svc, change_id, ("T001",))
    report_path = (cdir(svc.root, change_id) / "evidence" / "reports" / "g1.json").resolve()
    original_is_file = Path.is_file

    def reject_report_path(path: Path) -> bool:
        if path.resolve() == report_path:
            return False
        return original_is_file(path)

    monkeypatch.setattr(Path, "is_file", reject_report_path)
    result = svc.prove(change_id)
    assert result["passed"] is False
    assert result["results"][0]["result_error"]
    assert result["results"][0]["report_sha256"] is None
