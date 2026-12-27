from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import (
    cdir,
    command_for,
    make_verified,
    populate_single,
    set_tasks,
    write_utf8,
)

import spechelix.service as service_module
from spechelix.errors import ArchiveBlockedError, HelixError
from spechelix.service import SpecHelix


def _codes(report: object) -> set[str]:
    return {issue.code for issue in report.errors}  # type: ignore[attr-defined]


def _archive_lock_path(root: Path) -> Path:
    return root / ".spechelix" / "locks" / "archive.lock"


# ----------------------------------------------------------------- B4: cross-change archive serialization + CAS


def test_different_changes_archiving_same_capability_concurrently_lose_no_requirement(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("alpha", "Add first requirement", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "alpha", track="light", script="alpha_gate.py")
    svc.new_change("beta", "Add second requirement", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "beta", track="light", req_id="FR-002", script="beta_gate.py")
    for change_id in ("alpha", "beta"):
        set_tasks(svc, change_id)
        assert svc.prove(change_id)["passed"] is True
        assert svc.check(change_id)[0].verified

    barrier = threading.Barrier(2)

    def attempt(change_id: str) -> tuple[str, str, object]:
        worker = SpecHelix.load(root)
        barrier.wait(timeout=10)
        try:
            return change_id, "ok", worker.archive(change_id)
        except HelixError as exc:
            return change_id, "error", exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt, "alpha"), pool.submit(attempt, "beta")]
        outcomes = [future.result(timeout=60) for future in futures]

    successes = [item for item in outcomes if item[1] == "ok"]
    failures = [item for item in outcomes if item[1] == "error"]
    assert len(successes) == 1, [(cid, status, str(detail)) for cid, status, detail in outcomes]
    assert len(failures) == 1
    loser_id, _status, loser_error = failures[0]
    assert isinstance(loser_error, HelixError)
    assert (
        "Another archive is already in progress" in loser_error.message
        or isinstance(loser_error, ArchiveBlockedError)
    ), loser_error.message
    assert not _archive_lock_path(root).exists()

    # The serialized winner changed canonical state; the losing change is now
    # stale and must go through the explicit rebase/re-proof path.
    loser_report = svc.check(loser_id)[0]
    assert "baseline-stale" in _codes(loser_report), _codes(loser_report)
    rebased = svc.rebase(loser_id, reason="Independent added requirement; accept serialized baseline.")
    assert rebased.baseline_stale is False and not rebased.verified
    assert "evidence-stale" in _codes(rebased)
    assert svc.prove(loser_id)["passed"] is True
    assert svc.check(loser_id)[0].verified
    svc.archive(loser_id)

    canonical = svc.ws.canonical_path("auth").read_text(encoding="utf-8")
    assert canonical.count("### FR-001") == 1 and canonical.count("### FR-002") == 1
    assert "FR-001 Session expiry" in canonical and "FR-002 Session expiry" in canonical
    archived_manifests = list(svc.ws.archive_dir.glob("*/manifest.json"))
    assert len(archived_manifests) == 2
    doctor = svc.doctor()
    assert doctor["ok"] is True, doctor["errors"]
    assert doctor["archived_changes"] == 2 and doctor["active_changes"] == 0
    assert not _archive_lock_path(root).exists()


def test_change_named_archive_can_be_archived(svc: SpecHelix) -> None:
    make_verified(svc, "archive", track="light")
    result = svc.archive("archive")
    assert result["reverified"] is True
    assert svc.ws.archived_change_ids() == ["archive"]
    assert not list((svc.ws.helix_dir / "locks").glob("*.lock"))
    assert svc.doctor()["ok"] is True


@pytest.mark.parametrize("holder", [
    {"change_id": "archive", "operation": "prove"},
    {"change_id": "other", "operation": "archive", "scope": "workspace"},
])
def test_change_named_archive_respects_existing_lock(svc: SpecHelix, holder: dict[str, str]) -> None:
    make_verified(svc, "archive", track="light")
    lock = _archive_lock_path(svc.root)
    lock.write_text(json.dumps(holder), encoding="utf-8")
    with pytest.raises(HelixError, match=r"archive\.lock") as excinfo:
        svc.archive("archive")
    assert excinfo.value.exit_code == 2
    assert json.loads(lock.read_text(encoding="utf-8")) == holder
    assert not svc.ws.canonical_path("auth").exists()
    assert svc.ws.active_change_ids() == ["archive"]


def test_manual_archive_lock_file_blocks_other_changes_and_doctor_reports_it(svc: SpecHelix) -> None:
    root = svc.root
    make_verified(svc, "victim", title="Archive victim", track="light")
    lock_path = _archive_lock_path(root)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    holder = {
        "schema_version": 1,
        "change_id": "another-change",
        "operation": "archive",
        "scope": "workspace",
        "pid": 123456,
        "host": "elsewhere",
        "acquired_at": "2026-12-26T00:00:00Z",
        "nonce": "held-by-test",
    }
    lock_path.write_text(json.dumps(holder), encoding="utf-8")
    before = svc.ws.canonical_path("auth")
    assert not before.exists()
    with pytest.raises(HelixError, match="Another archive is already in progress") as excinfo:
        svc.archive("victim")
    assert excinfo.value.exit_code == 2
    assert "another-change" in excinfo.value.message
    assert not before.exists()
    assert cdir(root, "victim").is_dir()
    assert lock_path.is_file()
    doctor = svc.doctor()
    assert doctor["ok"] is True
    assert any("archive.lock" in warning for warning in doctor["warnings"])

    lock_path.write_text("not json", encoding="utf-8")
    with pytest.raises(HelixError, match="unreadable lock metadata"):
        svc.archive("victim")
    lock_path.unlink()
    result = svc.archive("victim")
    assert result["reverified"] is True
    assert before.is_file()
    assert svc.doctor()["ok"] is True


def test_archive_cas_refuses_when_canonical_changes_after_merge_snapshot(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = svc.root
    svc.new_change("cas-race", "CAS race", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "cas-race", track="light", script="cas_gate.py")
    set_tasks(svc, "cas-race")
    assert svc.prove("cas-race")["passed"] is True
    assert svc.check("cas-race")[0].verified
    original_merge = service_module.merge_delta

    def racing_merge(canonical: object, delta: object) -> object:
        merged = original_merge(canonical, delta)  # type: ignore[arg-type]
        canonical_path = svc.ws.canonical_path("auth")
        canonical_path.parent.mkdir(parents=True, exist_ok=True)
        canonical_path.write_text(
            "# Capability: auth\n\n## Requirements\n\nNo active requirements.\n", encoding="utf-8"
        )
        return merged

    monkeypatch.setattr(service_module, "merge_delta", racing_merge)
    with pytest.raises(HelixError, match="CAS mismatch"):
        svc.archive("cas-race")
    assert cdir(root, "cas-race").is_dir()
    assert not list(svc.ws.archive_dir.glob("*-cas-race"))
    assert not _archive_lock_path(root).exists()
    monkeypatch.setattr(service_module, "merge_delta", original_merge)
    svc.ws.canonical_path("auth").unlink()
    assert svc.check("cas-race")[0].verified
    svc.archive("cas-race")
    assert "FR-001" in svc.ws.canonical_path("auth").read_text(encoding="utf-8")


# ----------------------------------------------------------------- I5/I7: strict reports + re-parse evidence counts


def test_tampering_only_evidence_result_and_passed_flags_is_detected(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("ev-tamper", "Evidence tamper", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "ev-tamper", track="light", script="ev_skip_gate.py")
    base = cdir(root, "ev-tamper")
    report_rel = ".spechelix/changes/ev-tamper/evidence/reports/tests.json"
    write_utf8(
        root / "ev_skip_gate.py",
        "import json\nfrom pathlib import Path\n"
        f"Path({report_rel!r}).write_text(json.dumps({{'schema_version': 1, 'tests_run': 1, 'tests_passed': 0, 'tests_failed': 0, 'tests_errors': 0, 'tests_skipped': 1}}), encoding='utf-8')\n",
    )
    write_utf8(
        base / "gates.json",
        json.dumps(
            {
                "schema_version": 2,
                "gates": [
                    {
                        "id": "tests",
                        "command": command_for("ev_skip_gate.py"),
                        "acceptance": ["AC-001.1"],
                        "report": {"format": "spechelix-json", "path": "evidence/reports/tests.json"},
                    }
                ],
            }
        ),
    )
    set_tasks(svc, "ev-tamper")
    result = svc.prove("ev-tamper")
    assert result["passed"] is False
    evidence_file = sorted((base / "evidence" / "gates" / "tests").glob("*.json"))[-1]
    forged = json.loads(evidence_file.read_text(encoding="utf-8"))
    assert forged["result"]["tests_skipped"] == 1 and forged["passed"] is False
    # Rewrite only the evidence flags/counts. The report file is untouched and
    # its hash still matches what the evidence recorded.
    forged["passed"] = True
    forged["exit_code"] = 0
    forged["result"] = {"tests_run": 1, "tests_passed": 1, "tests_failed": 0, "tests_errors": 0, "tests_skipped": 0}
    forged["result_ok"] = True
    forged["result_error"] = None
    evidence_file.write_text(json.dumps(forged), encoding="utf-8")
    report = svc.check("ev-tamper")[0]
    assert "invalid-evidence" in _codes(report)
    assert report.gate_statuses[0].state == "invalid"
    assert any("do not match the parsed structured report" in issue.message for issue in report.errors)
    assert not report.verified
    with pytest.raises(ArchiveBlockedError):
        svc.archive("ev-tamper")


def test_prove_rejects_junit_summary_mismatch_even_with_zero_exit(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("junit-lie", "JUnit lie", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "junit-lie", track="light", script="junit_lie.py")
    base = cdir(root, "junit-lie")
    xml = '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="1"><testcase name="a"/></testsuite></testsuites>'
    write_utf8(
        root / "junit_lie.py",
        "from pathlib import Path\nPath('.spechelix/changes/junit-lie/evidence/reports/tests.xml').write_text(" + repr(xml) + ", encoding='utf-8')\n",
    )
    write_utf8(
        base / "gates.json",
        json.dumps(
            {
                "schema_version": 2,
                "gates": [
                    {
                        "id": "tests",
                        "command": command_for("junit_lie.py"),
                        "acceptance": ["AC-001.1"],
                        "report": {"format": "junit-xml", "path": "evidence/reports/tests.xml"},
                    }
                ],
            }
        ),
    )
    set_tasks(svc, "junit-lie")
    result = svc.prove("junit-lie")
    item = result["results"][0]
    assert item["exit_code"] == 0 and result["passed"] is False
    assert "summary 'skipped' declares 1" in (item["detail"] or "")
    assert "gate-failed" in _codes(svc.check("junit-lie")[0])


# ----------------------------------------------------------------- I6: doctor validates all archive manifest fields


def test_doctor_detects_tampering_in_every_archive_integrity_field(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("doc-fields", "Doctor fields", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "doc-fields", track="light", script="doc_gate.py")
    set_tasks(svc, "doc-fields")
    assert svc.prove("doc-fields")["passed"] is True
    archived = svc.archive("doc-fields")
    folder = root / archived["archive_path"]
    manifest_path = folder / "manifest.json"
    original_text = manifest_path.read_text(encoding="utf-8")
    original = json.loads(original_text)
    assert svc.doctor()["ok"] is True

    mutations: list[tuple[str, object, str]] = [
        ("archived_at", lambda d: d.update({"archived_at": "2026-01-01T00:00:00.000000Z"}), "archived_at"),
        ("acceptance_covered", lambda d: d.update({"acceptance_covered": ["AC-999.1"]}), "acceptance_covered"),
        ("evidence_digest", lambda d: d.update({"evidence_digest": "0" * 64}), "evidence_digest"),
        ("missing_reverify", lambda d: d.pop("archive_reverification"), "archive_reverification"),
        ("reverify_passed", lambda d: d["archive_reverification"]["results"][0].update({"passed": False}), "passing re-verification"),
        ("reverify_performed_at", lambda d: d["archive_reverification"].update({"performed_at": "2026-01-01T00:00:00.000000Z"}), "performed_at"),
        ("reverify_evidence_path", lambda d: d["archive_reverification"]["results"][0].update({"evidence_path": "evidence/gates/tests/none.json"}), "missing from archived artifacts"),
        ("reverify_fingerprint", lambda d: d["archive_reverification"].update({"fingerprint": "0" * 64}), "archive-purpose evidence"),
        ("unknown_generator_version", lambda d: d.update({"generator_version": "9.9.9"}), "unexpected=generator_version"),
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


def test_fresh_v02_archive_and_doctor_pass_legacy_example_archives() -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "ledgerlite"
    if not (example / ".spechelix" / "archive").is_dir():
        pytest.skip("example workspace is not present in this checkout")
    service = SpecHelix.load(example)
    result = service.doctor()
    assert result["ok"] is True, result["errors"]
    assert result["archived_changes"] == 4 and result["active_changes"] == 0
