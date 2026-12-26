"""Executable Golden Digest contract (v0.4.0 / policy 2 oracle).

The expected values in ``tests/golden/golden_digest_oracle.json`` were produced
by the isolated v0.4.0 implementation (commit 45d2f26) using
``spechelix-baseline/scripts/generate_golden_digest.py``.  This module only
*reads* the oracle; nothing here can rewrite it.

The fixture roots live outside the product repository so an enclosing Git
checkout cannot silently change the collection rules under test.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import golden_fixtures as gf
import pytest
from conftest import cdir, make_verified

from spechelix.fingerprint import (
    compute_fingerprint,
    fingerprint_diagnostics,
)
from spechelix.models import ChangeManifest
from spechelix.service import SpecHelix

REPO_ROOT = Path(__file__).resolve().parents[1]
ORACLE_PATH = REPO_ROOT / "tests" / "golden" / "golden_digest_oracle.json"
ORACLE = json.loads(ORACLE_PATH.read_text(encoding="utf-8"))

SYMLINK_CASES = ("GD-04", "GD-04G")
NON_SYMLINK_CASES = tuple(c for c in gf.CASE_IDS if c not in SYMLINK_CASES)


@pytest.fixture
def golden_tmp() -> Iterator[Path]:
    """A fresh fixture root outside the product repository."""

    base = os.environ.get("SPECHELIX_GOLDEN_TMP")
    candidate = Path(base) if base else Path(tempfile.gettempdir())
    try:
        candidate.resolve().relative_to(REPO_ROOT.resolve())
    except ValueError:
        pass
    else:  # this environment's TMPDIR points inside the repo (DSH sets it so)
        candidate = REPO_ROOT.parent / ".spechelix-golden-tmp"
    candidate.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="golden-digest-", dir=candidate))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(autouse=True)
def _git_isolated_environment() -> Iterator[None]:
    """Keep every compute in this module hermetic, including post-run_case calls."""

    with gf.isolated_git_environment():
        yield


def _diff_values(actual: Any, expected: Any, path: str) -> list[str]:
    """Return differences with a field path (case/step/field) in every item."""

    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path}: expected mapping, got {type(actual).__name__}"]
        differences: list[str] = []
        for key in sorted(set(expected) | set(actual)):
            child = f"{path}.{key}"
            if key not in actual:
                differences.append(f"{child}: missing from actual")
            elif key not in expected:
                differences.append(f"{child}: unexpected in actual")
            else:
                differences.extend(_diff_values(actual[key], expected[key], child))
        return differences
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return [f"{path}: expected list, got {type(actual).__name__}"]
        if len(actual) != len(expected):
            return [f"{path}: expected length {len(expected)}, got {len(actual)}"]
        differences = []
        for index, (left, right) in enumerate(zip(actual, expected, strict=True)):
            differences.extend(_diff_values(left, right, f"{path}[{index}]"))
        return differences
    if actual != expected:
        return [f"{path}: actual={actual!r} expected={expected!r}"]
    return []


def _assert_case_matches(
    case_id: str, actual_steps: list[tuple[str, dict[str, Any]]], expected_case: dict[str, Any]
) -> None:
    expected_steps = expected_case["steps"]
    assert [sid for sid, _ in actual_steps] == [s["id"] for s in expected_steps], (
        f"{case_id}: step sequence differs: {[sid for sid, _ in actual_steps]!r}"
    )
    for (step_id, actual), expected in zip(actual_steps, expected_steps, strict=True):
        differences = _diff_values(actual, expected["expected"], f"{case_id}/{step_id}")
        assert not differences, "golden digest mismatch:\n" + "\n".join(differences[:30])


def test_oracle_is_sealed_v040_provenance() -> None:
    assert ORACLE["kind"] == "spechelix-golden-digest-oracle"
    oracle = ORACLE["oracle"]
    assert oracle["version"] == "0.4.0"
    assert oracle["commit"] == "45d2f26b3e6c37486e42870e4e7ac044b022d121"
    # The oracle must not have been generated from the candidate source tree.
    assert oracle["module_path"] != oracle["candidate_module_path"]
    assert "site-packages" in oracle["module_path"].replace("\\", "/")
    assert oracle["python"] and oracle["platform"] and oracle["git"]
    # The symlink cases could not be executed on this Windows host.  They must
    # be explicitly marked as contract-derived until a POSIX run confirms them.
    assert ORACLE["cases"]["GD-04"].get("spec_derived") is True
    assert "WinError 1314" in ORACLE["cases"]["GD-04"]["oracle_note"]
    assert ORACLE["cases"]["GD-04G"].get("spec_derived") is True


@pytest.mark.parametrize("case_id", NON_SYMLINK_CASES)
def test_golden_digest_matches_v040_oracle(case_id: str, golden_tmp: Path) -> None:
    steps = gf.run_case(case_id, golden_tmp / case_id)
    _assert_case_matches(case_id, steps, ORACLE["cases"][case_id])


def test_gd03_path_membership_is_asserted_directly(golden_tmp: Path) -> None:
    """Changing .gitignore must move the specific path, not just change bytes."""

    steps = dict(gf.run_case("GD-03", golden_tmp / "gd03-membership"))
    assert "note.tmp" in steps["before_ignore"]["paths"]
    assert "note.tmp" not in steps["after_ignore"]["paths"]
    assert "note.tmp" in steps["ignore_removed"]["paths"]
    assert "note.tmp" not in steps["tracked_ignore_rule"]["paths"]

    base_paths = dict(gf.run_case("GD-02", golden_tmp / "gd02-membership"))["base"]["paths"]
    # A tracked file that also matches *.log stays included (git --cached).
    assert "tracked_then_ignored.log" in base_paths
    # Ignored untracked files and the tracked-but-deleted path stay out.
    assert "debug.log" not in base_paths
    assert "deleted.txt" not in base_paths
    assert "nested/a.secret" not in base_paths


def test_git_fixture_config_is_isolated(
    golden_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The product's own git calls must see the pinned local config, not user config."""

    external_index = golden_tmp / "external.index"
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.autocrlf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    monkeypatch.setenv("GIT_INDEX_FILE", str(external_index))

    root = golden_tmp / "git-config"
    steps = gf.run_case("GD-02", root)
    _assert_case_matches("GD-02", steps, ORACLE["cases"]["GD-02"])
    assert not external_index.exists()
    config = (root / ".git" / "config").read_text(encoding="utf-8").casefold()
    assert "autocrlf = false" in config
    assert "filemode = false" in config
    assert "excludesfile" in config
    assert "attributesfile" in config
    assert "golden-empty-excludes" in config
    # The context manager restores the caller's environment afterwards.
    before = dict(os.environ)
    with gf.isolated_git_environment():
        assert os.environ["GIT_CONFIG_NOSYSTEM"] == "1"
        assert os.environ["GIT_CONFIG_GLOBAL"] == os.devnull
        assert "GIT_CONFIG_COUNT" not in os.environ
        assert "GIT_INDEX_FILE" not in os.environ
    assert dict(os.environ) == before


@pytest.mark.parametrize("case_id", SYMLINK_CASES)
def test_golden_digest_symlink_cases_match_oracle(case_id: str, golden_tmp: Path) -> None:
    unavailable = gf.symlink_unavailability(golden_tmp)
    if unavailable is not None:
        pytest.skip(unavailable + "; POSIX runner must provide the real GD-04 run")
    steps = gf.run_case(case_id, golden_tmp / case_id)
    _assert_case_matches(case_id, steps, ORACLE["cases"][case_id])


def test_golden_comparison_failure_names_case_step_and_field(golden_tmp: Path) -> None:
    """Copy the oracle, corrupt one value: the failure must be pinpointed."""

    steps = gf.run_case("GD-07", golden_tmp / "corrupt-check")
    corrupted = copy.deepcopy(ORACLE["cases"]["GD-07"])
    target_step = next(
        s for s in corrupted["steps"] if s["id"] == "same_size_rewrite_restore_mtime"
    )
    target_step["expected"]["code_digest"] = "0" * 64

    with pytest.raises(AssertionError) as excinfo:
        _assert_case_matches("GD-07", steps, corrupted)
    message = str(excinfo.value)
    assert "GD-07" in message
    assert "same_size_rewrite_restore_mtime" in message
    assert "code_digest" in message

    # The original, untouched oracle still passes with the same observations.
    _assert_case_matches("GD-07", steps, ORACLE["cases"]["GD-07"])


# ---------------------------------------------------------------------------
# GD-08: three generations of real archives and corrupted copies


def _file_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            hashes[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


@pytest.mark.parametrize("name", sorted(ORACLE["archives"]["clean"]))
def test_gd08_three_generations_are_read_only_and_match_v040_doctor(name: str) -> None:
    entry = ORACLE["archives"]["clean"][name]
    fixture = REPO_ROOT / entry["fixture"]
    before = _file_hashes(fixture)
    result = SpecHelix.load(fixture).doctor()
    after = _file_hashes(fixture)

    assert before == after, f"GD-08/{name}: doctor modified the archive fixture"
    differences = _diff_values(result, entry["doctor"], f"GD-08/{name}.doctor")
    assert not differences, "GD-08 doctor mismatch:\n" + "\n".join(differences[:30])


@pytest.mark.parametrize("name", sorted(ORACLE["archives"]["corrupt"]))
def test_gd08_corrupted_archive_copy_matches_v040_doctor(name: str, golden_tmp: Path) -> None:
    entry = ORACLE["archives"]["corrupt"][name]
    destination = golden_tmp / name
    shutil.copytree(REPO_ROOT / entry["source"], destination)
    tasks = sorted((destination / ".spechelix" / "archive").glob("*/tasks.md"))[0]
    tasks.write_bytes(tasks.read_bytes() + b"tamper\n")

    result = SpecHelix.load(destination).doctor()
    assert result["ok"] is False
    differences = _diff_values(result, entry["doctor"], f"GD-08/{name}.doctor")
    assert not differences, "GD-08 corrupted doctor mismatch:\n" + "\n".join(differences[:30])


# ---------------------------------------------------------------------------
# GD-06: evaluation state (not just the digest) follows its real inputs


def test_gd06_assessment_state_follows_real_inputs(tmp_path: Path) -> None:
    root = tmp_path / "gd06-eval"
    root.mkdir()
    svc = SpecHelix.init(root, project="gd06 evaluation", agent="generic")
    report = make_verified(
        svc,
        "gd06-change",
        track="standard",
        title="GD-06 evaluation state",
        capability="auth",
        req_id="FR-001",
        author="Alice",
    )
    assert report["verified"] is True

    before = svc.check("gd06-change")[0]
    assert before.tasks_done() == 1
    assert len(before.reviews) >= 1
    assert len(before.gate_statuses) == 1 and before.gate_statuses[0].state == "passed"

    # Toggling a task changes the task count but not evidence validity.
    svc.set_task("gd06-change", "T001", done=False)
    reopened = svc.check("gd06-change")[0]
    assert reopened.tasks_done() == 0
    # Reopening a task blocks archival (open-tasks) but does not invalidate the
    # evidence digest or turn the passed gate stale.
    assert "open-tasks" in {issue.code for issue in reopened.issues}
    assert "evidence-stale" not in {issue.code for issue in reopened.issues}
    assert reopened.gate_statuses[0].state == "passed"

    svc.set_task("gd06-change", "T001", done=True)
    restored = svc.check("gd06-change")[0]
    assert restored.tasks_done() == 1 and restored.verified is True

    # A tampered structured report is re-read and rejected (it is not cached
    # just because the gate was green before).
    report_file = cdir(root, "gd06-change") / "evidence" / "reports" / "tests.json"
    original_report = report_file.read_bytes()
    report_file.write_bytes(b'{"schema_version": 1, "tests_run": 0}\n')
    broken = svc.check("gd06-change")[0]
    assert broken.verified is False
    assert "invalid-evidence" in {issue.code for issue in broken.issues}
    report_file.write_bytes(original_report)
    assert svc.check("gd06-change")[0].verified is True

    # Findings live inside review records.  Adding one must not change the
    # binding digest, but the assessment must surface it.
    change_dir = cdir(root, "gd06-change")
    manifest = svc.ws.read_manifest(change_dir)
    digest_before = compute_fingerprint(root, change_dir, manifest).digest
    review_dir = change_dir / "evidence" / "reviews"
    review_file = sorted(review_dir.glob("*.json"))[0]
    original_review = review_file.read_text(encoding="utf-8")
    review_payload = json.loads(original_review)
    review_payload["findings"] = [
        {
            "id": "F1",
            "severity": "minor",
            "summary": "Minor finding added in the GD-06 evaluation test.",
        }
    ]
    review_file.write_text(json.dumps(review_payload), encoding="utf-8")
    assert compute_fingerprint(root, change_dir, manifest).digest == digest_before
    with_finding = svc.check("gd06-change")[0]
    assert with_finding.verified is True  # a minor finding is a warning, not a blocker
    assert "open-minor-findings" in {issue.code for issue in with_finding.issues}
    assert any(
        finding["id"] == "F1" and finding["severity"] == "minor"
        for finding in with_finding.findings
    )
    review_file.write_text(original_review, encoding="utf-8")
    assert svc.check("gd06-change")[0].verified is True

    # Review state comes from the review records on disk.
    review_files = sorted(review_dir.glob("*.json"))
    assert review_files
    saved_review = review_files[0].read_bytes()
    review_files[0].unlink()
    without_review = svc.check("gd06-change")[0]
    assert without_review.reviews == () or len(without_review.reviews) < len(before.reviews)
    assert without_review.verified is False
    review_files[0].write_bytes(saved_review)
    assert svc.check("gd06-change")[0].verified is True


# ---------------------------------------------------------------------------
# Fingerprint diagnostics API (default off; explicit context only)


def _gd05_change(golden_tmp: Path) -> tuple[Path, ChangeManifest, Path]:
    steps = gf.run_case("GD-05", golden_tmp / "gd05-diag")
    assert steps  # builder ran
    root = golden_tmp / "gd05-diag"
    change_dir = root / ".spechelix" / "changes" / gf.GOLDEN_CHANGE_ID
    return root, ChangeManifest(**gf.golden_manifest()), change_dir


def test_fingerprint_diagnostics_default_off_changes_nothing(golden_tmp: Path) -> None:
    root, manifest, change_dir = _gd05_change(golden_tmp)
    plain = compute_fingerprint(root, change_dir, manifest)
    with fingerprint_diagnostics() as diag:
        observed = compute_fingerprint(root, change_dir, manifest)
    assert observed == plain
    assert observed.to_dict() == plain.to_dict()
    assert diag.compute_calls == 1
    # A context is the only way observations exist; after exit the next call is clean.
    after = compute_fingerprint(root, change_dir, manifest)
    assert after == plain


def test_fingerprint_diagnostics_counts_git_categories_and_stages(golden_tmp: Path) -> None:
    root = golden_tmp / "diag-git"
    gf.run_case("GD-02", root)
    change = gf.ChangeFixture(
        change_dir=root / ".spechelix" / "changes" / gf.GOLDEN_CHANGE_ID,
        manifest=gf.golden_manifest(),
    )
    with fingerprint_diagnostics() as diag:
        fp = compute_fingerprint(root, change.change_dir, ChangeManifest(**change.manifest))

    data = diag.to_dict()
    assert data["compute_calls"] == 1
    assert data["git_subprocess_count"] == 5
    assert data["git_subcommands"] == {
        "branch": 1,
        "head": 1,
        "ls_files": 1,
        "status": 1,
        "top_level_probe": 1,
    }
    assert sum(data["git_subcommands"].values()) == data["git_subprocess_count"]
    assert set(data["timings_ms"]) == {
        "enumerate",
        "content_hash",
        "binding",
        "git_audit",
        "total",
    }
    assert all(value >= 0 for value in data["timings_ms"].values())
    assert data["timings_ms"]["total"] >= data["timings_ms"]["binding"]
    assert data["timings_note"] == "stage timings overlap and must not be added"
    assert fp.digest and fp.code_digest and fp.file_count > 0


def test_fingerprint_diagnostics_non_git_and_nested_context(golden_tmp: Path) -> None:
    root, manifest, change_dir = _gd05_change(golden_tmp)
    # A non-Git root still probes for a top-level twice (list + git_snapshot).
    with fingerprint_diagnostics() as outer:
        first = compute_fingerprint(root, change_dir, manifest)
        assert outer.git_subprocess_count == 1
        assert outer.git_subcommands == {"top_level_probe": 1}
        with fingerprint_diagnostics() as inner:
            compute_fingerprint(root, change_dir, manifest)
            assert inner.git_subprocess_count == 1
            assert inner.compute_calls == 1
        # The inner context is isolated and does not leak into the outer one.
        assert outer.git_subprocess_count == 1
        assert outer.compute_calls == 1
        compute_fingerprint(root, change_dir, manifest)
        assert outer.git_subprocess_count == 2
        assert outer.compute_calls == 2
    assert first.file_count > 0


def test_fingerprint_diagnostics_isolated_after_exception(golden_tmp: Path) -> None:
    root, manifest, change_dir = _gd05_change(golden_tmp)
    with pytest.raises(RuntimeError, match="boom"):
        with fingerprint_diagnostics() as broken:
            compute_fingerprint(root, change_dir, manifest)
            raise RuntimeError("boom")
    assert broken.compute_calls == 1

    # After the exception, a new context starts from zero and records only its own work.
    with fingerprint_diagnostics() as fresh:
        assert fresh.compute_calls == 0
        assert fresh.git_subprocess_count == 0
        compute_fingerprint(root, change_dir, manifest)
        assert fresh.compute_calls == 1
        assert fresh.git_subprocess_count == 1
