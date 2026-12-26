from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from conftest import cdir, populate_single, set_tasks

from spechelix import __version__
from spechelix.errors import HelixError
from spechelix.fingerprint import POLICY_VERSION
from spechelix.service import SpecHelix


def _snapshot(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for top in (root / ".spechelix", root / "AGENTS.md"):
        if top.is_file():
            files[top.name] = hashlib.sha256(top.read_bytes()).hexdigest()
        elif top.is_dir():
            for path in sorted(top.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    files[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def _doctor_json(service: SpecHelix, capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    from spechelix.cli import main

    assert main(["-C", str(service.root), "doctor", "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_current_project_compatibility_is_current_and_doctor_is_read_only(svc: SpecHelix) -> None:
    before = _snapshot(svc.root)
    result = svc.doctor()
    assert result["ok"] is True
    compatibility = result["compatibility"]
    assert compatibility["status"] == "current"
    assert compatibility["cli_version"] == __version__
    assert compatibility["project_generator_version"] == __version__
    assert compatibility["generator_matches_cli"] is True
    assert compatibility["fingerprint_policy_version"] == POLICY_VERSION
    assert compatibility["active_changes"] == 0 and compatibility["archived_changes"] == 0
    assert compatibility["active_gates_schemas"] == {} and compatibility["archive_policy_versions"] == {}
    assert compatibility["legacy_reviews_without_findings"] == 0
    assert compatibility["legacy_archives_without_reverification"] == 0
    assert compatibility["unsupported_items"] == [] and compatibility["recommended_actions"] == []
    assert compatibility["notes"] == []
    assert _snapshot(svc.root) == before


def test_old_generator_is_update_available_without_writing_files(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    SpecHelix.init(root, project="old-gen", agent="generic")
    config_path = root / ".spechelix" / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["generator_version"] = "0.2.0"
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    svc = SpecHelix.load(root)
    before = _snapshot(root)
    result = svc.doctor()
    assert result["ok"] is True, result["errors"]
    compatibility = result["compatibility"]
    assert compatibility["status"] == "update-available"
    assert compatibility["generator_matches_cli"] is False
    assert compatibility["project_generator_version"] == "0.2.0"
    assert any("init --force" in action for action in compatibility["recommended_actions"])
    assert compatibility["unsupported_items"] == []
    assert _snapshot(root) == before
    # Doctor only advises; it never refreshes the project config on its own.
    assert json.loads(config_path.read_text(encoding="utf-8"))["generator_version"] == "0.2.0"


def test_active_gates_schema_one_and_future_schema_are_unsupported_with_manual_actions(svc: SpecHelix) -> None:
    svc.new_change("legacy-gates", "Legacy gates", track="light", capabilities=["auth"], author="Alice")
    gates_path = cdir(svc.root, "legacy-gates") / "gates.json"
    original_bytes = gates_path.read_bytes()
    before = _snapshot(svc.root)

    gates_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "gates": [
                    {
                        "id": "tests",
                        "command": "python -m unittest",
                        "acceptance": ["AC-001.1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    report = svc.check("legacy-gates")[0]
    assert "invalid-gates" in {issue.code for issue in report.errors}
    with pytest.raises(HelixError):
        svc.prove("legacy-gates")
    result = svc.doctor()
    assert result["ok"] is True  # compatibility is informational; check/prove still reject
    compatibility = result["compatibility"]
    assert compatibility["status"] == "unsupported"
    assert compatibility["active_gates_schemas"] == {"1": 1}
    assert any("gates schema 1" in item for item in compatibility["unsupported_items"])
    assert any("Upgrade 'legacy-gates' manually" in action for action in compatibility["recommended_actions"])
    assert any("no automatic migration" in action for action in compatibility["recommended_actions"])

    gates_path.write_text(json.dumps({"schema_version": 3, "gates": []}), encoding="utf-8")
    report = svc.check("legacy-gates")[0]
    assert "invalid-gates" in {issue.code for issue in report.errors}
    compatibility = svc.doctor()["compatibility"]
    assert compatibility["status"] == "unsupported"
    assert compatibility["active_gates_schemas"] == {"3": 1}
    assert any("gates schema 3" in item for item in compatibility["unsupported_items"])

    gates_path.write_text(json.dumps({"schema_version": 2, "gates": []}), encoding="utf-8")
    compatibility = svc.doctor()["compatibility"]
    assert compatibility["status"] == "current"
    assert compatibility["active_gates_schemas"] == {"2": 1}
    assert compatibility["unsupported_items"] == [] and compatibility["recommended_actions"] == []
    gates_path.write_bytes(original_bytes)
    assert _snapshot(svc.root) == before


def test_legacy_review_records_without_findings_still_count_as_compatible(svc: SpecHelix) -> None:
    svc.new_change("legacy-review", "Legacy review", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "legacy-review", track="standard")
    set_tasks(svc, "legacy-review")
    assert svc.prove("legacy-review")["passed"] is True
    svc.record_review(
        "legacy-review",
        reviewer="Reviewer Old",
        mode="independent",
        verdict="pass",
        notes="Review recorded before structured findings existed.",
    )
    review_files = sorted((cdir(svc.root, "legacy-review") / "evidence" / "reviews").glob("*.json"))
    assert len(review_files) == 1
    record = json.loads(review_files[0].read_text(encoding="utf-8"))
    record.pop("findings", None)
    record.pop("resolves", None)
    review_files[0].write_text(json.dumps(record), encoding="utf-8")
    report = svc.check("legacy-review")[0]
    assert report.verified is True
    result = svc.doctor()
    assert result["ok"] is True
    compatibility = result["compatibility"]
    assert compatibility["legacy_reviews_without_findings"] == 1
    assert compatibility["status"] == "current"
    assert compatibility["active_gates_schemas"] == {"2": 1}


def test_v01_example_archives_are_reported_legacy_and_supported(svc: SpecHelix) -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "ledgerlite"
    if not (example / ".spechelix" / "archive").is_dir():
        pytest.skip("example workspace is not present in this checkout")
    service = SpecHelix.load(example)
    result = service.doctor()
    assert result["ok"] is True, result["errors"]
    compatibility = result["compatibility"]
    assert compatibility["archived_changes"] == 4
    assert compatibility["archive_policy_versions"] == {"1": 4}
    assert compatibility["legacy_archives_without_reverification"] == 4
    assert compatibility["unsupported_items"] == []
    assert compatibility["generator_matches_cli"] is True
    assert compatibility["status"] == "current"
    assert any("legacy v0.1 read-only format" in note for note in compatibility["notes"])


def test_doctor_human_output_includes_compatibility_summary(
    svc: SpecHelix, capsys: pytest.CaptureFixture[str]
) -> None:
    from spechelix.cli import main

    svc.new_change("legacy-out", "Legacy output", track="light", capabilities=["auth"], author="Alice")
    (cdir(svc.root, "legacy-out") / "gates.json").write_text(
        json.dumps({"schema_version": 1, "gates": []}), encoding="utf-8"
    )
    assert main(["-C", str(svc.root), "doctor"]) == 0
    out = capsys.readouterr().out
    assert "compatibility: unsupported" in out
    assert "active gates: schema 1: 1" in out
    assert "[ACTION] Upgrade 'legacy-out' manually" in out
    data = _doctor_json(svc, capsys)
    assert data["compatibility"]["active_gates_schemas"] == {"1": 1}


def test_real_v02_archive_fixture_is_accepted_with_legacy_generator_and_paths() -> None:
    fixture = Path(__file__).resolve().parent / "fixtures" / "v02_archive"
    manifest = json.loads(
        next((fixture / ".spechelix" / "archive").glob("*/manifest.json")).read_text(encoding="utf-8")
    )
    assert manifest["generator_version"] == "0.2.0" and manifest["policy_version"] == 2
    assert manifest["archive_reverification"]["results"][0]["evidence_path"].startswith(
        ".spechelix/changes/v02-change/"
    )
    service = SpecHelix.load(fixture)
    result = service.doctor()
    assert result["ok"] is True, result["errors"]
    assert result["errors"] == []
    assert any("legacy v0.2 informational generator_version" in warning for warning in result["warnings"])
    compatibility = result["compatibility"]
    assert compatibility["archived_changes"] == 1
    assert compatibility["archive_policy_versions"] == {"2": 1}
    assert compatibility["legacy_archives_without_reverification"] == 0
    assert compatibility["unsupported_items"] == []
    assert compatibility["project_generator_version"] == "0.2.0"
    assert compatibility["generator_matches_cli"] is False
    assert compatibility["status"] == "update-available"


def test_doctor_binds_archive_timestamps_to_reverification_evidence(svc: SpecHelix) -> None:
    svc.new_change("time-bind", "Time binding", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "time-bind", track="light", script="time_bind_gate.py")
    set_tasks(svc, "time-bind")
    assert svc.prove("time-bind")["passed"] is True
    archived = svc.archive("time-bind")
    folder = svc.root / archived["archive_path"]
    manifest_path = folder / "manifest.json"
    original_text = manifest_path.read_text(encoding="utf-8")
    original = json.loads(original_text)
    archived_at = datetime.fromisoformat(original["archived_at"].replace("Z", "+00:00"))
    shifted = (archived_at + timedelta(seconds=600)).isoformat(timespec="microseconds").replace("+00:00", "Z")
    tampered = json.loads(json.dumps(original))
    tampered["archived_at"] = shifted
    tampered["archive_reverification"]["performed_at"] = shifted
    manifest_path.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("more than 300 seconds before archived_at" in error for error in result["errors"]), result["errors"]
    manifest_path.write_text(original_text, encoding="utf-8")
    assert svc.doctor()["ok"] is True
