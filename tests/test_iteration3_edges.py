from __future__ import annotations

import json
import shutil
from pathlib import Path

from conftest import cdir, populate_single, set_tasks

from spechelix.reporting import validate_report_file
from spechelix.service import SpecHelix

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v02_archive"


def _fixture_copy(tmp_path: Path) -> tuple[SpecHelix, Path]:
    target = tmp_path / "legacy"
    shutil.copytree(FIXTURE, target)
    manifest = next((target / ".spechelix" / "archive").glob("*/manifest.json"))
    return SpecHelix.load(target), manifest


def _fresh_archive(svc: SpecHelix, change_id: str = "edge-archive") -> Path:
    svc.new_change(change_id, "Archive edges", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="light", script=f"{change_id}_gate.py")
    set_tasks(svc, change_id)
    assert svc.prove(change_id)["passed"] is True
    archived = svc.archive(change_id)
    return svc.root / archived["archive_path"] / "manifest.json"


def test_doctor_rejects_malformed_v02_legacy_archive_edges(tmp_path: Path) -> None:
    service, manifest_path = _fixture_copy(tmp_path)
    original = manifest_path.read_text(encoding="utf-8")
    assert service.doctor()["ok"] is True
    mutations = (
        # A malformed/unknown generator marker is not a legacy v0.2 marker, so
        # the manifest is treated as current and the field is unexpected.
        ("invalid_generator_type", lambda d: d.update({"generator_version": 42}), "unexpected=generator_version"),
        ("empty_generator", lambda d: d.update({"generator_version": "  "}), "unexpected=generator_version"),
        (
            "foreign_root_relative_path",
            lambda d: (
                d.pop("generator_version", None),
                d["archive_reverification"]["results"][0].update(
                    {"evidence_path": ".spechelix/changes/another-change/evidence/gates/tests/x.json"}
                ),
            ),
            "only accepted for legacy v0.2 archives",
        ),
        (
            "dotdot_evidence_path",
            lambda d: d["archive_reverification"]["results"][0].update(
                {"evidence_path": ".spechelix/changes/v02-change/evidence/gates/../../manifest.json"}
            ),
            "missing from archived artifacts",
        ),
    )
    for label, mutate, needle in mutations:
        data = json.loads(original)
        mutate(data)
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        result = service.doctor()
        assert result["ok"] is False, label
        assert any(needle in error for error in result["errors"]), (label, result["errors"])
        manifest_path.write_text(original, encoding="utf-8")
        assert service.doctor()["ok"] is True, label


def test_doctor_rejects_fresh_archive_manifest_field_and_reverify_edges(svc: SpecHelix) -> None:
    manifest_path = _fresh_archive(svc)
    original_text = manifest_path.read_text(encoding="utf-8")
    original = json.loads(original_text)
    assert svc.doctor()["ok"] is True
    mutations: list[tuple[str, object, str]] = [
        ("unsupported_schema", lambda d: d.update({"schema_version": 99}), "unsupported manifest schema"),
        ("bool_policy", lambda d: d.update({"policy_version": True}), "no valid policy_version"),
        ("future_policy", lambda d: d.update({"policy_version": 99}), "policy_version 99 is not supported"),
        ("missing_title", lambda d: d.pop("title"), "missing=title"),
        ("bad_artifacts", lambda d: d.update({"artifacts": {"x": 1}}), "invalid artifacts"),
        ("bad_archived_at", lambda d: d.update({"archived_at": "not-a-timestamp"}), "not a valid ISO-8601 timestamp"),
        (
            "bad_reverify_shape",
            lambda d: d["archive_reverification"].pop("results"),
            "archive_reverification has an invalid shape",
        ),
        (
            "empty_reverify_results",
            lambda d: d["archive_reverification"].update({"results": []}),
            "must be a non-empty list",
        ),
        (
            "reverify_unknown_gate",
            lambda d: d["archive_reverification"]["results"][0].update({"gate": "ghost"}),
            "references unknown gate",
        ),
        (
            "reverify_failing_result",
            lambda d: d["archive_reverification"]["results"][0].update({"passed": False}),
            "not a passing re-verification result",
        ),
        (
            "reverify_duplicate_gate",
            lambda d: d["archive_reverification"]["results"].append(
                dict(d["archive_reverification"]["results"][0])
            ),
            "duplicates gate",
        ),
    ]
    for label, mutate, needle in mutations:
        data = json.loads(json.dumps(original))
        mutate(data)
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        result = svc.doctor()
        assert result["ok"] is False, label
        assert any(needle in error for error in result["errors"]), (label, result["errors"])
        manifest_path.write_text(original_text, encoding="utf-8")
        assert svc.doctor()["ok"] is True, label


def test_compatibility_summary_handles_broken_active_gates_reviews_and_archive_manifest(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("broken-compat", "Broken compatibility", track="light", capabilities=["auth"], author="Alice")
    base = cdir(root, "broken-compat")
    gates_path = base / "gates.json"
    gates_path.write_text("{broken json", encoding="utf-8")
    review_dir = base / "evidence" / "reviews"
    review_dir.mkdir(parents=True, exist_ok=True)
    (review_dir / "invalid.json").write_text("{not json", encoding="utf-8")
    legacy_review = {
        "schema_version": 1,
        "change_id": "broken-compat",
        "reviewer": "Old Reviewer",
        "mode": "independent",
        "verdict": "pass",
        "notes": "recorded before findings existed",
        "recorded_at": "2026-12-26T00:00:00.000000Z",
        "fingerprint": "0" * 64,
    }
    (review_dir / "legacy.json").write_text(json.dumps(legacy_review), encoding="utf-8")
    result = svc.doctor()
    compatibility = result["compatibility"]
    assert compatibility["status"] == "unsupported"
    assert compatibility["active_gates_schemas"] == {"unknown": 1}
    assert any("gates schema unknown" in item for item in compatibility["unsupported_items"])
    assert compatibility["legacy_reviews_without_findings"] == 1
    assert compatibility["archive_policy_versions"] == {}

    broken_archive = svc.ws.archive_dir / "broken-archive"
    broken_archive.mkdir(parents=True, exist_ok=True)
    (broken_archive / "manifest.json").write_text("{not json", encoding="utf-8")
    result = svc.doctor()
    assert result["ok"] is False
    assert any("manifest.json is invalid JSON" in error for error in result["errors"])
    assert result["compatibility"]["archive_policy_versions"] == {}
    # Cleanup the deliberately broken archive; removal is only in test temp data.
    shutil.rmtree(broken_archive)
    assert svc.doctor()["ok"] is True


def test_junit_testsuites_root_summary_edge_cases(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    suite = '<testsuite tests="1" failures="0" errors="0"><testcase name="a"/></testsuite>'
    attacks = (
        (f'<testsuites tests="oops">{suite}</testsuites>', "<testsuites> attribute 'tests' must be a non-negative integer"),
        (f'<testsuites tests="-1">{suite}</testsuites>', "<testsuites> attribute 'tests' must be a non-negative integer"),
        (f'<testsuites failures="1">{suite}</testsuites>', "<testsuites> summary 'failures' declares 1"),
    )
    for xml, needle in attacks:
        report.write_text(xml, encoding="utf-8")
        counts, error = validate_report_file(report, "junit-xml")
        assert counts is None and needle in (error or ""), (xml, error)
    report.write_text(f"<testsuites>{suite}</testsuites>", encoding="utf-8")
    counts, error = validate_report_file(report, "junit-xml")
    assert error is None and counts is not None and counts.tests_run == 1 and counts.tests_passed == 1


def test_current_archive_cannot_self_declare_itself_legacy_v02(svc: SpecHelix) -> None:
    manifest_path = _fresh_archive(svc, change_id="self-legacy")
    original_text = manifest_path.read_text(encoding="utf-8")
    original = json.loads(original_text)
    assert "generator_version" not in original
    results = original["archive_reverification"]["results"]
    assert all(item["evidence_path"].startswith("evidence/gates/") for item in results)
    root_relative = {
        "evidence_path": f".spechelix/changes/self-legacy/{results[0]['evidence_path']}"
    }
    assert svc.doctor()["ok"] is True
    cases = (
        ("generator_only", lambda d: d.update({"generator_version": "9.9.9"}), "unexpected=generator_version"),
        ("root_relative_only", lambda d: d["archive_reverification"]["results"][0].update(root_relative), "only accepted for legacy v0.2 archives"),
        (
            "root_relative_with_arbitrary_generator",
            lambda d: (
                d.update({"generator_version": "9.9.9"}),
                d["archive_reverification"]["results"][0].update(root_relative),
            ),
            "unexpected=generator_version",
        ),
        (
            "root_relative_with_newer_generator",
            lambda d: (
                d.update({"generator_version": "0.3.0"}),
                d["archive_reverification"]["results"][0].update(root_relative),
            ),
            "unexpected=generator_version",
        ),
        ("future_02_patch_without_paths", lambda d: d.update({"generator_version": "0.2.5"}), "unexpected=generator_version"),
    )
    for label, mutate, needle in cases:
        data = json.loads(json.dumps(original))
        mutate(data)
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        result = svc.doctor()
        assert result["ok"] is False, label
        assert any(needle in error for error in result["errors"]), (label, result["errors"])
        manifest_path.write_text(original_text, encoding="utf-8")
        assert svc.doctor()["ok"] is True, label
