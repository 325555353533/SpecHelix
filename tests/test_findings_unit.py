from __future__ import annotations

import json
from pathlib import Path

from spechelix.findings import (
    BLOCKING_SEVERITIES,
    FINDING_ID_RE,
    SEVERITIES,
    Finding,
    fold_finding_records,
    load_review_records,
    normalize_new_findings,
    normalize_resolves,
    review_record_shape_valid,
    validate_finding_input,
)
from spechelix.policy import validate_track_history


def _review(
    *,
    reviewer: str = "Bob",
    mode: str = "independent",
    verdict: str = "changes-requested",
    recorded_at: str = "2026-12-26T00:00:00.000000Z",
    fingerprint: str = "fp1",
    findings: object = None,
    resolves: object = None,
) -> dict[str, object]:
    record: dict[str, object] = {
        "schema_version": 1,
        "change_id": "chg",
        "reviewer": reviewer,
        "mode": mode,
        "verdict": verdict,
        "notes": "notes",
        "recorded_at": recorded_at,
        "fingerprint": fingerprint,
    }
    if findings is not None:
        record["findings"] = findings
    if resolves is not None:
        record["resolves"] = resolves
    return record


def _finding(fid: str = "F1", severity: str = "blocker", summary: str = "Broken AC") -> dict[str, str]:
    return {"id": fid, "severity": severity, "summary": summary}


def test_finding_constants_and_validation_normalization() -> None:
    assert SEVERITIES == ("blocker", "major", "minor")
    assert BLOCKING_SEVERITIES == ("blocker", "major")
    assert FINDING_ID_RE.match("F123")
    assert validate_finding_input(_finding("f2", " MAJOR ", "  needs   fixing\n now ")) == (
        {"id": "F2", "severity": "major", "summary": "needs fixing now"}, None
    )
    for bad, needle in (
        ("not a dict", "must be an object"),
        ({}, "missing field"),
        ({"id": "F1", "severity": "blocker", "summary": "x", "extra": 1}, "unexpected field"),
        (_finding("bad"), "finding id"),
        (_finding("F1", "critical"), "severity"),
        ({"id": "F1", "severity": "blocker", "summary": 3}, "must be a string"),
        (_finding("F1", summary=" \n "), "non-empty"),
        (_finding("F1", summary="x" * 1001), "too long"),
    ):
        normalized, error = validate_finding_input(bad)
        assert normalized is None and needle in (error or ""), (bad, error)


def test_normalize_lists_and_duplicates() -> None:
    assert normalize_new_findings(None) == ([], None)
    assert normalize_new_findings("no") == ([], "findings must be a list")
    assert normalize_new_findings([_finding()])[0] == [_finding()]
    assert "duplicate finding id" in (normalize_new_findings([_finding(), _finding()])[1] or "")
    assert normalize_resolves(None) == ([], None)
    assert normalize_resolves("F1") == ([], "findings/resolves must be a list")
    assert normalize_resolves(["f1", "F2"]) == (["F1", "F2"], None)
    assert "finding id must match" in (normalize_resolves(["bad"])[1] or "")
    assert "duplicate finding id" in (normalize_resolves(["F1", "f1"])[1] or "")


def test_review_record_shape_validation() -> None:
    good = _review()
    assert review_record_shape_valid(good, "chg") == (True, "")
    assert review_record_shape_valid(good, "other") == (False, "change_id mismatch")
    assert review_record_shape_valid("x", "chg") == (False, "not an object")
    for field, needle in (
        ("reviewer", "reviewer"),
        ("mode", "mode"),
        ("verdict", "verdict"),
        ("recorded_at", "recorded_at"),
        ("fingerprint", "fingerprint"),
    ):
        bad = dict(good)
        bad[field] = " "
        valid, problem = review_record_shape_valid(bad, "chg")
        assert valid is False and needle in problem, (field, problem)
    bad_schema = {**good, "schema_version": 2}
    assert review_record_shape_valid(bad_schema, "chg")[0] is False
    bad_notes = {**good, "notes": 4}
    assert review_record_shape_valid(bad_notes, "chg") == (False, "notes must be a string")


def test_load_review_records_handles_valid_invalid_and_sorting(tmp_path: Path) -> None:
    directory = tmp_path / "reviews"
    directory.mkdir()
    later = _review(reviewer="Carol", recorded_at="2026-12-26T00:00:02.000000Z")
    earlier = _review(reviewer="Bob", recorded_at="2026-12-26T00:00:01.000000Z")
    (directory / "b.json").write_text(json.dumps(later), encoding="utf-8")
    (directory / "a.json").write_text(json.dumps(earlier), encoding="utf-8")
    (directory / "bad.json").write_text("{not json", encoding="utf-8")
    (directory / "shape.json").write_text(json.dumps({"schema_version": 1, "change_id": "wrong"}), encoding="utf-8")
    records, issues = load_review_records(directory, "chg")
    assert [item["reviewer"] for item in records] == ["Bob", "Carol"]
    assert len(issues) == 2 and any("cannot be parsed" in item for item in issues) and any("is invalid" in item for item in issues)
    assert load_review_records(tmp_path / "missing", "chg") == ([], [])


def test_fold_finding_records_empty_valid_and_issue_branches() -> None:
    assert fold_finding_records([]) == ({}, [])
    raised = _review(findings=[_finding()])
    resolved = _review(verdict="pass", recorded_at="2026-12-26T00:01:00.000000Z", fingerprint="fp2", resolves=["F1"])
    state, issues = fold_finding_records([raised, resolved])
    assert issues == []
    finding = state["F1"]
    assert isinstance(finding, Finding)
    assert finding.status == "resolved" and finding.blocking is False and finding.resolved_by == "Bob"
    assert finding.to_dict()["resolved_in_fingerprint"] == "fp2"

    minor = _review(reviewer="Alice", verdict="pass", findings=[_finding("F2", "minor", "style")])
    state, issues = fold_finding_records([minor])
    assert issues == [] and state["F2"].status == "open" and state["F2"].blocking is False

    # malformed container fields and entries produce issues, not exceptions
    for record, needles in (
        (_review(findings="not-list"), ["findings must be a list"]),
        (_review(resolves="not-list"), ["resolves must be a list"]),
        (_review(findings=[_finding("bad")]), ["invalid finding"]),
        (_review(resolves=["bad"]), ["invalid resolves entry"]),
        (_review(resolves=["F9"]), ["cannot resolve unknown finding F9"]),
        (_review(findings=[_finding()]), []),
    ):
        _, problems = fold_finding_records([record])
        for needle in needles:
            assert any(needle in issue for issue in problems), (needle, problems)

    _, duplicate = fold_finding_records([raised, _review(recorded_at="2026-12-26T00:00:02.000000Z", findings=[_finding()])])
    assert any("duplicate finding id F1" in issue for issue in duplicate)
    _, non_owner = fold_finding_records([raised, {**resolved, "reviewer": "Carol"}])
    assert any("original reviewer" in issue for issue in non_owner)
    _, same_fp = fold_finding_records([raised, {**resolved, "fingerprint": "fp1"}])
    assert any("same fingerprint" in issue for issue in same_fp)
    _, already = fold_finding_records([raised, resolved, {**resolved, "recorded_at": "2026-12-26T00:02:00.000000Z"}])
    assert any("already resolved" in issue for issue in already)


def test_validate_track_history_accepts_monotonic_and_rejects_corrupt_histories() -> None:
    valid = (
        {"event": "created", "track": "light"},
        {"event": "rebased", "reason": "unrelated"},
        {"event": "retracked", "from": "light", "to": "standard", "reason": "needs review", "at": "2026-12-26T00:00:00Z", "by": "Alice"},
        {"event": "retracked", "from": "standard", "to": "deep", "reason": "needs adversarial review", "at": "2026-12-26T00:01:00Z", "by": "Alice"},
    )
    effective, issues = validate_track_history(valid)
    assert effective == "deep" and issues == []
    assert validate_track_history("not-list") == (None, ["history must be a list"])
    cases = [
        ([], "no creation track"),
        (["not-dict"], "not an object"),
        ([{"event": "created", "track": "turbo"}], "no valid track"),
        ([{"event": "retracked", "from": "light", "to": "standard"}], "before the created event"),
        ([{"event": "created", "track": "light"}, {"event": "created", "track": "light"}], "more than one created"),
        ([{"event": "created", "track": "light"}, {"event": "retracked", "from": "light", "to": "light"}], "not strictly increasing"),
        ([{"event": "created", "track": "light"}, {"event": "retracked", "from": "deep", "to": "standard"}], "'from'"),
        ([{"event": "created", "track": "deep"}, {"event": "retracked", "from": "deep", "to": "standard"}], "not strictly increasing"),
        ([{"event": "created", "track": "light"}, {"event": "retracked", "from": "light", "to": "turbo"}], "invalid target"),
        ([{"event": "retracked", "from": "light", "to": "standard"}, {"event": "created", "track": "light"}], "must be the first"),
    ]
    for history, needle in cases:
        _, problems = validate_track_history(history)
        assert any(needle in issue for issue in problems), (history, needle, problems)
    for retracked_event, needle in (
        ({"event": "retracked", "from": "light", "to": "standard", "reason": "no timestamp"}, "requires a non-empty 'at'"),
        ({"event": "retracked", "from": "light", "to": "standard", "at": "2026-12-26T00:00:00Z"}, "requires a non-empty 'reason'"),
        ({"event": "retracked", "from": "light", "to": "standard", "at": "2026-12-26T00:00:00Z", "reason": "x", "by": "  "}, "'by' must be"),
        ({"event": "retracked", "from": "light", "to": "standard", "at": "not-a-time", "reason": "x"}, "must be a valid ISO-8601 timestamp"),
        ({"event": "retracked", "from": "light", "to": "standard", "at": "x", "reason": "x"}, "must be a valid ISO-8601 timestamp"),
    ):
        _, problems = validate_track_history([{"event": "created", "track": "light"}, retracked_event])
        assert any(needle in issue for issue in problems), (retracked_event, needle, problems)
