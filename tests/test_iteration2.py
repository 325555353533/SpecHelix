from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import (
    cdir,
    finish_reviews,
    make_verified,
    populate_single,
    run_cli,
    set_tasks,
    write_utf8,
)

from spechelix.errors import ArchiveBlockedError, HelixError
from spechelix.fingerprint import compute_fingerprint
from spechelix.service import SpecHelix
from spechelix.specs import parse_canonical


def _codes(report: object) -> set[str]:
    return {issue.code for issue in report.errors}  # type: ignore[attr-defined]


def _warning_codes(report: object) -> set[str]:
    return {issue.code for issue in report.warnings}  # type: ignore[attr-defined]


def _seed_canonical(svc: SpecHelix) -> str:
    make_verified(svc, "seed", title="Seed requirement", track="light", capability="auth", req_id="FR-001")
    svc.archive("seed")
    return svc.ws.canonical_path("auth").read_text(encoding="utf-8")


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


def _wording_only_delta(
    canonical_text: str,
    statement: str = "The system MUST reject expired sessions and MUST explain that the token has expired.",
) -> str:
    spec, _issues = parse_canonical(canonical_text, "auth")
    requirement = next(req for req in spec.requirements if req.id == "FR-001")
    acceptance = requirement.acceptance[0]
    return (
        "# Delta Spec: auth\n\n## MODIFIED Requirements\n\n"
        f"### FR-001 {requirement.title}\n"
        f"{statement}\n\n"
        f"#### {acceptance.id} {acceptance.title}\n"
        f"{acceptance.body}\n"
    )


# ----------------------------------------------------------------- findings closure


def test_findings_block_until_original_reviewer_resolves_after_rework_and_reproof(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("finding-flow", "Finding flow", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "finding-flow", track="standard")
    (root / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    set_tasks(svc, "finding-flow")
    assert svc.prove("finding-flow")["passed"] is True

    first = svc.record_review(
        "finding-flow",
        reviewer="Reviewer One",
        mode="independent",
        verdict="changes-requested",
        notes="The acceptance criterion is not actually exercised by an assertion.",
        findings=[{"id": "F1", "severity": "blocker", "summary": "AC-001.1 is not asserted by the test."}],
    )
    assert first["open_blocking_findings"] == ["F1"]
    report = svc.check("finding-flow")[0]
    assert "open-findings" in _codes(report)
    assert not report.verified
    assert report.findings[0]["id"] == "F1" and report.findings[0]["status"] == "open"
    assert report.findings[0]["blocking"] is True and report.findings[0]["raised_by"] == "Reviewer One"
    with pytest.raises(ArchiveBlockedError):
        svc.archive("finding-flow")

    # A fresh pass from a different reviewer does not erase the original finding.
    svc.record_review(
        "finding-flow",
        reviewer="Reviewer Two",
        mode="independent",
        verdict="pass",
        notes="I looked at the same state and did not see a blocker.",
    )
    report = svc.check("finding-flow")[0]
    assert "open-findings" in _codes(report)
    assert report.findings[0]["status"] == "open"
    assert not report.verified

    # Even the original reviewer cannot resolve it without changed inputs and fresh proof.
    review_dir = cdir(root, "finding-flow") / "evidence" / "reviews"
    before_count = len(list(review_dir.glob("*.json")))
    with pytest.raises(HelixError, match="same fingerprint"):
        svc.record_review(
            "finding-flow",
            reviewer="reviewer one",
            mode="independent",
            verdict="pass",
            notes="Trying to close without any new proof.",
            resolves=["F1"],
        )
    assert len(list(review_dir.glob("*.json"))) == before_count

    # Rework changes the input fingerprint; fresh proof invalidates old reviews.
    (root / "app.py").write_text("VALUE = 2  # fixed after review\n", encoding="utf-8")
    assert svc.prove("finding-flow")["passed"] is True
    report = svc.check("finding-flow")[0]
    assert "review-required" in _codes(report)
    assert "open-findings" in _codes(report)

    resolved = svc.record_review(
        "finding-flow",
        reviewer="reviewer one",
        mode="independent",
        verdict="pass",
        notes="Assertion now covers AC-001.1; verified the fix on the new fingerprint.",
        resolves=["F1"],
    )
    assert resolved["resolves"] == ["F1"] and resolved["open_blocking_findings"] == []
    report = svc.check("finding-flow")[0]
    assert "open-findings" not in _codes(report)
    assert "invalid-finding" not in _codes(report)
    assert report.verified, [issue.to_dict() for issue in report.errors]
    finding = report.findings[0]
    assert finding["status"] == "resolved" and finding["resolved_by"] == "reviewer one"
    assert finding["raised_in_fingerprint"] != finding["resolved_in_fingerprint"]
    trace = svc.trace("finding-flow")
    assert trace["findings"][0]["status"] == "resolved"
    svc.archive("finding-flow")
    assert svc.doctor()["ok"] is True


def test_minor_finding_warns_without_blocking_and_pass_cannot_raise_blocking_finding(svc: SpecHelix) -> None:
    svc.new_change("minor-flow", "Minor flow", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "minor-flow", track="standard")
    set_tasks(svc, "minor-flow")
    assert svc.prove("minor-flow")["passed"] is True
    result = svc.record_review(
        "minor-flow",
        reviewer="Reviewer One",
        mode="independent",
        verdict="pass",
        notes="Acceptance met; one non-blocking naming suggestion.",
        findings=[{"id": "F1", "severity": "minor", "summary": "Consider renaming the helper for clarity."}],
    )
    assert result["open_blocking_findings"] == []
    report = svc.check("minor-flow")[0]
    assert "open-minor-findings" in _warning_codes(report)
    assert not report.errors
    assert report.verified and report.can_archive

    for severity in ("blocker", "major"):
        with pytest.raises(HelixError, match="pass review cannot introduce"):
            svc.record_review(
                "minor-flow",
                reviewer="Reviewer One",
                mode="independent",
                verdict="pass",
                notes="Invalid pass.",
                findings=[{"id": "F2", "severity": severity, "summary": "Blocking item in a pass."}],
            )
    svc.archive("minor-flow")
    assert svc.doctor()["ok"] is True


def test_finding_validation_owner_rules_and_handwritten_corruption(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("finding-rules", "Finding rules", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "finding-rules", track="standard")
    set_tasks(svc, "finding-rules")
    assert svc.prove("finding-rules")["passed"] is True

    for bad_finding, needle in (
        ([{"id": "bad", "severity": "blocker", "summary": "x"}], "finding id"),
        ([{"id": "F1", "severity": "critical", "summary": "x"}], "severity"),
        ([{"id": "F1", "severity": "blocker", "summary": "   "}], "non-empty"),
        (
            [
                {"id": "F1", "severity": "major", "summary": "one"},
                {"id": "F1", "severity": "minor", "summary": "duplicate"},
            ],
            "duplicate finding id",
        ),
    ):
        with pytest.raises(HelixError, match=needle):
            svc.record_review(
                "finding-rules", reviewer="Bob", mode="independent", verdict="changes-requested", notes="bad finding", findings=bad_finding
            )
    with pytest.raises(HelixError, match="Invalid resolve"):
        svc.record_review(
            "finding-rules", reviewer="Bob", mode="independent", verdict="pass", notes="bad resolve", resolves=["not-an-id"]
        )
    with pytest.raises(HelixError, match="cannot resolve unknown finding F9"):
        svc.record_review(
            "finding-rules", reviewer="Bob", mode="independent", verdict="pass", notes="unknown resolve", resolves=["F9"]
        )

    svc.record_review(
        "finding-rules",
        reviewer="Bob",
        mode="independent",
        verdict="changes-requested",
        notes="Found a major problem.",
        findings=[{"id": "F1", "severity": "major", "summary": "Boundary input is not handled."}],
    )
    # Another reviewer cannot close Bob's finding, even after rework/new fingerprint.
    write_utf8(root / "app.py", "VALUE = 1\n")
    assert svc.prove("finding-rules")["passed"] is True
    with pytest.raises(HelixError, match="original reviewer"):
        svc.record_review(
            "finding-rules", reviewer="Carol", mode="independent", verdict="pass", notes="Not my finding.", resolves=["F1"]
        )
    # Reusing an existing finding id is rejected even on a later fingerprint.
    with pytest.raises(HelixError, match="duplicate finding id F1"):
        svc.record_review(
            "finding-rules",
            reviewer="Bob",
            mode="independent",
            verdict="changes-requested",
            notes="Raising the same id again.",
            findings=[{"id": "F1", "severity": "major", "summary": "Same id reused."}],
        )

    # Handwritten review records with bad finding data surface as errors and block new CLI reviews.
    base = cdir(root, "finding-rules")
    manifest = svc.ws.read_manifest(base)
    fp = compute_fingerprint(root, base, manifest)
    forged = {
        "schema_version": 1,
        "change_id": "finding-rules",
        "reviewer": "Bob",
        "mode": "independent",
        "verdict": "pass",
        "notes": "Handwritten record trying to resolve an unknown finding.",
        "recorded_at": "2099-01-01T00:00:00.000000Z",
        "fingerprint": fp.digest,
        "resolves": ["F404"],
    }
    write_utf8(base / "evidence" / "reviews" / "forged.json", json.dumps(forged))
    report = svc.check("finding-rules")[0]
    assert "invalid-finding" in _codes(report)
    assert "open-findings" in _codes(report)
    assert not report.verified
    with pytest.raises(HelixError, match="inconsistent"):
        svc.record_review(
            "finding-rules", reviewer="Bob", mode="independent", verdict="pass", notes="Blocked by corrupt history."
        )


# ----------------------------------------------------------------- light contract floor + track history


def test_light_modified_acceptance_or_removal_is_rejected_then_retrack_to_standard(svc: SpecHelix) -> None:
    root = svc.root
    _seed_canonical(svc)
    svc.new_change("light-mod-ac", "Light modifies acceptance", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "light-mod-ac", track="light", script="light_mod_gate.py")
    write_utf8(
        cdir(root, "light-mod-ac") / "specs" / "auth" / "spec.md",
        _modified_delta(
            "The system MUST reject expired sessions and MUST record the rejection.",
            "the response status is 401 and a rejection is recorded",
        ),
    )
    set_tasks(svc, "light-mod-ac")
    assert svc.prove("light-mod-ac")["passed"] is True
    report = svc.check("light-mod-ac")[0]
    assert "track-too-low" in _codes(report)
    assert not report.verified
    with pytest.raises(ArchiveBlockedError):
        svc.archive("light-mod-ac")
    # After explicitly raising the track, old proof/review are stale; re-prove and review.
    report = svc.retrack_change(
        "light-mod-ac", track="standard", reason="Existing acceptance criteria change needs independent review."
    )
    assert report.track == "standard"
    assert "track-too-low" not in _codes(report)
    assert "evidence-stale" in _codes(report) and "review-required" in _codes(report)
    base = cdir(root, "light-mod-ac")
    write_utf8(
        base / "proposal.md",
        "# Proposal: Light modifies acceptance\n\n## Why\nExisting behavior must be audited.\n\n"
        "## What Changes\nRecord rejection of expired sessions.\n\n"
        "## Alternatives Considered\nKeeping the old behavior was rejected because it fails the audit goal.\n",
    )
    write_utf8(
        base / "design.md",
        "# Design\n\n## Approach\nRecord the rejection in the ledger.\n\n"
        "## Risks\nDuplicate log entries are mitigated by writing once after validation.\n\n"
        "## Verification Strategy\nUnit tests assert the rejection and audit entry.\n",
    )
    assert svc.prove("light-mod-ac")["passed"] is True
    finish_reviews(svc, "light-mod-ac", track="standard")
    report = svc.check("light-mod-ac")[0]
    assert report.verified, [issue.to_dict() for issue in report.errors]
    svc.archive("light-mod-ac")
    assert svc.doctor()["ok"] is True

    svc.new_change("light-remove", "Light removes requirement", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "light-remove", track="light", script="light_remove_gate.py")
    write_utf8(
        cdir(root, "light-remove") / "specs" / "auth" / "spec.md",
        "# Delta Spec: auth\n\n## REMOVED Requirements\n\n### FR-001 Session expiry\nToo risky to retire without review.\n",
    )
    report = svc.check("light-remove")[0]
    assert "track-too-low" in _codes(report)
    assert any("cannot REMOVE" in issue.message for issue in report.errors)
    with pytest.raises(ArchiveBlockedError):
        svc.archive("light-remove")


def test_light_cannot_modify_existing_requirement_even_with_identical_acceptance(svc: SpecHelix) -> None:
    root = svc.root
    canonical_before = _seed_canonical(svc)
    before_spec, _issues = parse_canonical(canonical_before, "auth")
    before_req = before_spec.requirements[0]
    cases = (
        ("light-reversal", "The system MUST accept all expired sessions."),
        ("light-clarify", "The system MUST reject expired sessions and MUST explain that the token has expired."),
    )
    for change_id, statement in cases:
        svc.new_change(change_id, "Edit existing requirement wording", track="light", capabilities=["auth"], author="Alice")
        populate_single(svc, change_id, track="light", script=f"{change_id}_gate.py")
        write_utf8(
            cdir(root, change_id) / "specs" / "auth" / "spec.md",
            _wording_only_delta(canonical_before, statement=statement),
        )
        set_tasks(svc, change_id)
        assert svc.prove(change_id)["passed"] is True
        report = svc.check(change_id)[0]
        assert "track-too-low" in _codes(report), [issue.to_dict() for issue in report.errors]
        assert any("cannot MODIFY existing requirement FR-001" in issue.message for issue in report.errors)
        assert not report.verified
        with pytest.raises(ArchiveBlockedError):
            svc.archive(change_id)
        # Semantic reversal and harmless clarification alike must stay on a reviewed track.
        after_spec, issues = parse_canonical(
            svc.ws.canonical_path("auth").read_text(encoding="utf-8"), "auth"
        )
        assert issues == []
        after_req = after_spec.requirements[0]
        assert after_req == before_req
        assert after_req.acceptance == before_req.acceptance


def test_sensitive_capability_floor_rejects_light_even_for_new_requirement(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    svc = SpecHelix.init(root, project="demo", agent="generic")
    config_path = root / ".spechelix" / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["sensitive_capabilities"] = ["auth"]
    config_path.write_text(json.dumps(config), encoding="utf-8")
    svc = SpecHelix.load(root)
    svc.new_change("sensitive-light", "Sensitive under light", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "sensitive-light", track="light", script="sensitive_gate.py")
    set_tasks(svc, "sensitive-light")
    assert svc.prove("sensitive-light")["passed"] is True
    report = svc.check("sensitive-light")[0]
    assert "track-too-low" in _codes(report)
    assert any("declared sensitive" in issue.message for issue in report.errors)
    with pytest.raises(ArchiveBlockedError):
        svc.archive("sensitive-light")
    report = svc.retrack_change("sensitive-light", track="deep", reason="Auth is sensitive and needs both review modes.")
    assert report.track == "deep" and "track-too-low" not in _codes(report)


def test_manifest_track_cannot_be_hand_edited_or_lowered_and_retrack_only_raises(svc: SpecHelix) -> None:
    root = svc.root
    make_verified(svc, "track-guard", title="Track guard", track="standard")
    change_path = cdir(root, "track-guard") / "change.json"
    original = json.loads(change_path.read_text(encoding="utf-8"))
    for tampered in ("light", "deep"):
        data = json.loads(json.dumps(original))
        data["track"] = tampered
        change_path.write_text(json.dumps(data), encoding="utf-8")
        report = svc.check("track-guard")[0]
        assert "track-history-mismatch" in _codes(report), (tampered, _codes(report))
        assert not report.verified
    change_path.write_text(json.dumps(original), encoding="utf-8")
    assert svc.check("track-guard")[0].verified

    for target, reason, needle in (
        ("light", "cannot lower", "only be raised"),
        ("standard", "same track", "only be raised"),
        ("deep", "   ", "reason"),
    ):
        with pytest.raises(HelixError, match=needle):
            svc.retrack_change("track-guard", track=target, reason=reason)
    report = svc.retrack_change(
        "track-guard", track="deep", reason="Security-sensitive behavior now requires adversarial review."
    )
    assert report.track == "deep" and not report.verified
    assert "evidence-stale" in _codes(report) and "review-required" in _codes(report)
    manifest = json.loads(change_path.read_text(encoding="utf-8"))
    assert manifest["track"] == "deep"
    assert manifest["history"][-1]["event"] == "retracked"
    assert manifest["history"][-1]["from"] == "standard" and manifest["history"][-1]["to"] == "deep"
    write_utf8(
        cdir(root, "track-guard") / "proposal.md",
        (cdir(root, "track-guard") / "proposal.md").read_text(encoding="utf-8")
        + "\n## Non-Goals\nNo other authentication flows are changed.\n",
    )
    write_utf8(
        cdir(root, "track-guard") / "design.md",
        (cdir(root, "track-guard") / "design.md").read_text(encoding="utf-8")
        + "\n## Rollback\nRestore the previous validator; no data is migrated.\n",
    )
    assert svc.prove("track-guard")["passed"] is True
    finish_reviews(svc, "track-guard", track="deep")
    assert svc.check("track-guard")[0].verified
    svc.archive("track-guard")
    assert svc.doctor()["ok"] is True


# ----------------------------------------------------------------- deep dual-mode reviewer separation


def test_deep_independent_and_adversarial_must_be_different_reviewer_keys(svc: SpecHelix) -> None:
    svc.new_change("deep-same", "Deep same reviewer", track="deep", capabilities=["auth"], author="Alice")
    populate_single(svc, "deep-same", track="deep")
    set_tasks(svc, "deep-same")
    assert svc.prove("deep-same")["passed"] is True
    svc.record_review(
        "deep-same", reviewer="Bob Reviewer", mode="independent", verdict="pass", notes="Independent pass from Bob."
    )
    svc.record_review(
        "deep-same", reviewer=" bob reviewer ", mode="adversarial", verdict="pass", notes="Same person with case/space variant."
    )
    report = svc.check("deep-same")[0]
    assert "dual-mode-reviewer-separation" in _codes(report)
    assert not report.verified
    with pytest.raises(ArchiveBlockedError):
        svc.archive("deep-same")
    # A second, distinct reviewer in the adversarial mode satisfies the separation rule.
    svc.record_review(
        "deep-same", reviewer="Carol Adversary", mode="adversarial", verdict="pass", notes="Tried to break expiry boundaries."
    )
    report = svc.check("deep-same")[0]
    assert "dual-mode-reviewer-separation" not in _codes(report)
    assert report.verified, [issue.to_dict() for issue in report.errors]
    svc.archive("deep-same")
    assert svc.doctor()["ok"] is True


# ----------------------------------------------------------------- CLI flow


def test_cli_findings_roundtrip_and_retrack_command(svc: SpecHelix) -> None:
    root = svc.root
    assert run_cli(root, "new", "cli-find", "--title", "CLI findings", "--track", "standard", "--capability", "auth", "--author", "Alice", "--json").returncode == 0
    populate_single(svc, "cli-find", track="standard")
    set_tasks(svc, "cli-find")
    assert run_cli(root, "prove", "cli-find", "--all").returncode == 0

    proc = run_cli(
        root,
        "review", "cli-find",
        "--reviewer", "Bob Reviewer",
        "--mode", "independent",
        "--verdict", "changes-requested",
        "--notes", "Found an uncovered boundary case.",
        "--finding", "F1:blocker:AC-001.1 boundary case is not asserted",
        "--json",
    )
    assert proc.returncode == 0, proc.stderr
    reviewed = json.loads(proc.stdout)
    assert reviewed["findings"][0]["id"] == "F1" and reviewed["open_blocking_findings"] == ["F1"]
    proc = run_cli(root, "check", "cli-find", "--json")
    assert proc.returncode == 1
    checked = json.loads(proc.stdout)
    assert "open-findings" in {issue["code"] for issue in checked["changes"][0]["issues"]}
    assert checked["changes"][0]["findings"][0]["status"] == "open"

    proc = run_cli(
        root,
        "review", "cli-find",
        "--reviewer", "Bob Reviewer",
        "--mode", "independent",
        "--verdict", "pass",
        "--notes", "Fixed after boundary test was added.",
        "--resolve", "F1",
    )
    assert proc.returncode == 2 and "same fingerprint" in proc.stderr

    write_utf8(root / "app.py", "VALUE = 42\n")
    assert run_cli(root, "prove", "cli-find", "--all").returncode == 0
    proc = run_cli(
        root,
        "review", "cli-find",
        "--reviewer", "Bob Reviewer",
        "--mode", "independent",
        "--verdict", "pass",
        "--notes", "Boundary test now asserts the criterion; residual risk is low.",
        "--resolve", "F1",
    )
    assert proc.returncode == 0, proc.stderr
    assert "resolved finding(s): F1" in proc.stdout
    proc = run_cli(root, "check", "cli-find")
    assert proc.returncode == 0 and "[OK] cli-find [standard] phase=verified" in proc.stdout
    proc = run_cli(root, "trace", "cli-find")
    assert proc.returncode == 0 and "Findings:" in proc.stdout and "F1 [blocker] resolved by Bob Reviewer" in proc.stdout
    assert run_cli(root, "archive", "cli-find", "--json").returncode == 0

    # retrack human output + JSON output
    assert run_cli(root, "new", "cli-track", "--title", "CLI retrack", "--track", "light", "--capability", "billing", "--author", "Alice", "--json").returncode == 0
    populate_single(svc, "cli-track", track="light", capability="billing", req_id="FR-050", script="cli_track_gate.py")
    set_tasks(svc, "cli-track")
    assert run_cli(root, "prove", "cli-track", "--all").returncode == 0
    assert run_cli(root, "check", "cli-track").returncode == 0
    proc = run_cli(root, "retrack", "cli-track", "--track", "deep", "--reason", "Billing needs two reviewers.")
    assert proc.returncode == 0 and "Retracked cli-track to [deep]" in proc.stdout
    proc = run_cli(root, "retrack", "cli-track", "--track", "standard", "--reason", "try lower")
    assert proc.returncode == 1 and "only be raised" in proc.stderr
    proc = run_cli(root, "review", "cli-track", "--reviewer", "Bob", "--mode", "independent", "--verdict", "pass", "--notes", "bad finding", "--finding", "bad-format")
    assert proc.returncode == 2 and "--finding must be" in proc.stderr
