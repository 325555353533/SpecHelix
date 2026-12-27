from __future__ import annotations

import hashlib
import json
import shlex
from pathlib import Path

import pytest
from conftest import cdir, command_for, make_verified, populate_single, set_tasks

from spechelix import __version__
from spechelix.cli import main
from spechelix.service import SpecHelix


def invoke(capsys: pytest.CaptureFixture[str], root: Path, *args: str) -> tuple[int, str, str]:
    try:
        code = main(["-C", str(root), *args])
    except SystemExit as exc:  # argparse --version / --help
        code = int(exc.code) if isinstance(exc.code, int) else 2
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_version_and_init_modes_in_process(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    root = tmp_path / "inproc-init"
    root.mkdir()
    code, out, err = invoke(capsys, root, "--version")
    assert code == 0 and f"SpecHelix {__version__}" in out and err == ""
    code, out, err = invoke(capsys, root, "init", "--project", "In Proc", "--track", "light", "--agent", "codex")
    assert code == 0 and "SpecHelix initialized" in out and "adapters: codex, generic" in out
    code, out, err = invoke(capsys, root, "init")
    assert code == 2 and "already initialized" in err
    code, out, err = invoke(capsys, root, "init", "--force", "--agent", "cursor", "--json")
    data = json.loads(out)
    assert code == 0 and data["ok"] is True and "cursor" in data["adapters"]
    code, out, err = invoke(capsys, root, "init", "--agent", "nonsense")
    assert code == 2


@pytest.mark.parametrize("track", ["light", "standard", "deep"])
def test_init_and_empty_next_suggestions_follow_the_default_track(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, track: str
) -> None:
    root = tmp_path / "onboarding"
    code, out, err = invoke(capsys, root, "init", "--track", track, "--json")
    assert code == 0, err
    suggested = json.loads(out)["next"]
    code, out, err = invoke(capsys, root, "next")
    assert code == 0, err
    empty_hint = out.split("Start one: ")[1].replace("<id>", "second-change")

    for command in (suggested, empty_hint):
        executable, *args = shlex.split(command)
        assert executable == "spechelix" and args[0] == "new"
        code, out, err = invoke(capsys, root, *args, "--json")
        assert code == 0, err
        assert json.loads(out)["change"]["track"] == track


def test_init_force_distinguishes_a_fresh_project_from_a_refresh(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, out, err = invoke(capsys, tmp_path, "init", "--force", "--track", "deep")
    assert code == 0, err
    command = shlex.split(out.split("Next:")[1])
    assert command[:3] == ["spechelix", "new", "first-change"]
    code, out, err = invoke(capsys, tmp_path, *command[1:], "--json")
    assert code == 0 and json.loads(out)["change"]["track"] == "deep", err

    code, out, err = invoke(capsys, tmp_path, "init", "--force", "--json")
    assert code == 0 and json.loads(out)["next"] == "spechelix status", err
    code, out, err = invoke(capsys, tmp_path, "init", "--force")
    assert code == 0 and out.rstrip().endswith("spechelix status"), err


def test_status_next_new_human_and_json_paths(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    root = svc.root
    code, out, _ = invoke(capsys, root, "status")
    assert code == 0 and "(none yet)" in out and "Active changes (0):" in out and "(none)" in out
    code, out, _ = invoke(capsys, root, "status", "--json")
    assert code == 0 and json.loads(out)["active_changes"] == []
    code, out, _ = invoke(capsys, root, "next")
    assert code == 0 and "No active changes" in out
    code, out, _ = invoke(capsys, root, "next", "--json")
    assert code == 0 and json.loads(out)["changes"] == []
    code, out, _ = invoke(capsys, root, "check")
    assert code == 0 and "No active changes." in out

    code, out, _ = invoke(capsys, root, "new", "inproc", "--title", "In process", "--track", "standard", "--author", "Alice")
    assert code == 0 and "Created change inproc [standard]" in out
    assert "... and " in out and "spechelix next <change>" in out
    code, out, _ = invoke(capsys, root, "next", "inproc")
    assert code == 0 and "inproc [standard] - draft" in out and "Fill in 'Approach'" in out
    code, out, _ = invoke(capsys, root, "next")
    assert code == 0 and "inproc [standard]" in out
    code, out, _ = invoke(capsys, root, "next", "inproc", "--json")
    data = json.loads(out)
    assert code == 0 and data["changes"][0]["id"] == "inproc" and len(data["changes"][0]["next_steps"]) > 3
    code, out, err = invoke(capsys, root, "next", "ghost")
    assert code == 2 and "Unknown active change" in err

    code, out, _ = invoke(capsys, root, "status")
    assert "Active changes (1):" in out and "inproc" in out and "standard" in out and "draft" in out
    code, out, _ = invoke(capsys, root, "status", "--json")
    assert json.loads(out)["active_changes"][0]["id"] == "inproc"

    code, out, err = invoke(capsys, root, "new", "inproc", "--title", "Again", "--track", "light")
    assert code == 2 and "already exists" in err
    code, out, err = invoke(capsys, root, "new", "Bad_Id", "--title", "Bad")
    assert code == 2 and "kebab-case" in err


def test_full_human_lifecycle_and_archive_json(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    root = svc.root
    svc.new_change("inproc-flow", "In process flow", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "inproc-flow", track="standard")

    code, out, _ = invoke(capsys, root, "task", "inproc-flow", "T001")
    assert code == 0 and "marked done" in out and "Next:" in out
    code, out, _ = invoke(capsys, root, "task", "inproc-flow", "T001", "--undone", "--json")
    assert code == 0 and json.loads(out)["tasks"]["done"] == 0
    code, out, err = invoke(capsys, root, "task", "inproc-flow", "T999")
    assert code == 2 and "exactly once" in err
    code, out, _ = invoke(capsys, root, "task", "inproc-flow", "T001", "--json")
    assert code == 0 and json.loads(out)["tasks"]["done"] == 1

    code, out, _ = invoke(capsys, root, "prove", "inproc-flow", "--all")
    assert code == 0 and "[PASS] tests" in out and "fingerprint=" in out and "Proof passed" in out
    code, out, err = invoke(capsys, root, "prove", "inproc-flow", "--gate", "tests", "--all")
    assert code == 2 and "not both" in err
    code, out, _ = invoke(capsys, root, "prove", "inproc-flow", "--all", "--json")
    assert code == 0 and json.loads(out)["passed"] is True

    code, out, err = invoke(capsys, root, "review", "inproc-flow", "--reviewer", "alice", "--mode", "independent", "--verdict", "pass", "--notes", "nope")
    assert code == 2 and "cannot be the change author" in err
    code, out, _ = invoke(capsys, root, "review", "inproc-flow", "--reviewer", "Bob Reviewer", "--mode", "independent", "--verdict", "pass", "--notes", "Checked all acceptance criteria and diff.")
    assert code == 0 and "PASS by Bob Reviewer" in out and "fingerprint:" in out
    code, out, _ = invoke(capsys, root, "review", "inproc-flow", "--reviewer", "Bob Reviewer", "--mode", "independent", "--verdict", "pass", "--notes", "Re-checked after no changes.", "--json")
    assert code == 0 and json.loads(out)["verdict"] == "pass"

    code, out, _ = invoke(capsys, root, "check", "inproc-flow")
    assert code == 0 and "[OK] inproc-flow [standard] phase=verified" in out and "every gate" in out
    code, out, _ = invoke(capsys, root, "trace", "inproc-flow")
    assert "phase=verified  verified=true" in out and "gate tests: passed" in out and "Reviews:" in out
    assert "evidence: .spechelix/changes/inproc-flow/evidence/gates/tests/" in out
    code, out, _ = invoke(capsys, root, "trace", "inproc-flow", "--json")
    assert code == 0 and json.loads(out)["change"]["verified"] is True

    code, out, _ = invoke(capsys, root, "archive", "inproc-flow")
    assert code == 0 and "Archived inproc-flow -> .spechelix/archive/" in out and "manifest:" in out
    code, out, _ = invoke(capsys, root, "doctor")
    assert code == 0 and "SpecHelix doctor: OK" in out and "No integrity problems" in out
    code, out, _ = invoke(capsys, root, "status")
    assert "Archived changes: 1" in out and "(none)" in out

    # Archive --json success on a light change (no review needed).
    svc.new_change("inproc-light", "Light JSON archive", track="light", capabilities=["messages"], author="Alice")
    populate_single(svc, "inproc-light", track="light", capability="messages", req_id="FR-020", script="light2.py", script_code="print('ok')\n")
    set_tasks(svc, "inproc-light")
    assert invoke(capsys, root, "prove", "inproc-light", "--json")[0] == 0
    code, out, _ = invoke(capsys, root, "archive", "inproc-light", "--json")
    data = json.loads(out)
    assert code == 0, out
    assert data["ok"] is True and data["merged_capabilities"] == ["messages"]
    code, out, _ = invoke(capsys, root, "doctor", "--json")
    assert code == 0 and json.loads(out)["ok"] is True and json.loads(out)["archived_changes"] == 2


def test_trace_on_fresh_change_and_stale_note(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    root = svc.root
    svc.new_change("fresh", "Fresh", track="light", capabilities=["auth"], author="Alice")
    code, out, _ = invoke(capsys, root, "trace", "fresh")
    assert code == 0 and "No requirements parsed yet." in out and "Issues:" in out
    # A stale baseline surfaces in trace and next.
    svc.new_change("stale-trace", "Stale trace", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "stale-trace", track="light", script="light3.py", script_code="print('ok')\n")
    canonical = svc.ws.canonical_path("auth")
    canonical.parent.mkdir(parents=True, exist_ok=True)
    canonical.write_text("# Capability: auth\n## Requirements\nNo active requirements.\n", encoding="utf-8")
    code, out, _ = invoke(capsys, root, "trace", "stale-trace")
    assert code == 0 and "canonical baseline is stale" in out
    code, out, _ = invoke(capsys, root, "next", "stale-trace")
    assert "rebase stale-trace" in out
    code, out, _ = invoke(capsys, root, "rebase", "stale-trace", "--reason", "Reviewed current canonical.")
    assert code == 0 and "Rebased stale-trace" in out


def test_failure_human_paths_cover_tail_archive_refusal_and_doctor_errors(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    root = svc.root
    svc.new_change("broken", "Broken flow", track="standard", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "broken",
        script="fail_once.py",
        script_code="import sys\nprint('expected assertion detail', file=sys.stderr)\nsys.exit(7)\n",
    )
    code, out, _ = invoke(capsys, root, "prove", "broken")
    assert code == 1 and "[FAIL] tests" in out and "expected assertion detail" in out
    assert "Proof failed for broken" in out and "| " in out
    code, out, _ = invoke(capsys, root, "prove", "broken", "--gate", "tests", "--json")
    assert code == 1 and json.loads(out)["results"][0]["exit_code"] == 7

    code, out, _ = invoke(capsys, root, "check", "broken")
    assert code == 1 and "[FAIL] broken [standard]" in out and "hint:" in out and "Next:" in out
    code, out, _ = invoke(capsys, root, "check", "broken", "--json", "--strict")
    assert code == 1 and json.loads(out)["strict"] is True

    code, out, err = invoke(capsys, root, "archive", "broken")
    assert code == 1 and "Archive refused" in err and "Blocking issues:" in err
    code, out, _ = invoke(capsys, root, "archive", "broken", "--json")
    data = json.loads(out)
    assert code == 1 and data["ok"] is False and data["change"]["verified"] is False

    # A large number of errors hits the "... and N more" branch in human archive output.
    gates_path = cdir(root, "broken") / "gates.json"
    gates_path.write_text("{broken json", encoding="utf-8")
    code, out, err = invoke(capsys, root, "archive", "broken")
    assert code == 1 and "Blocking issues:" in err

    # Doctor warnings + errors in both human and JSON modes.
    code, out, _ = invoke(capsys, root, "doctor")
    assert code == 0 and "SpecHelix doctor: OK" in out and "[WARN]" in out
    (root / "AGENTS.md").unlink()
    code, out, _ = invoke(capsys, root, "doctor")
    assert code == 0 and "[WARN] AGENTS.md" in out
    code, out, _ = invoke(capsys, root, "doctor", "--json")
    assert code == 0 and json.loads(out)["warnings"]
    (root / ".spechelix" / "skills" / "spechelix" / "SKILL.md").unlink()
    code, out, _ = invoke(capsys, root, "doctor")
    assert code == 1 and "FAILED" in out and "[ERROR]" in out
    code, out, _ = invoke(capsys, root, "doctor", "--json")
    assert code == 1 and json.loads(out)["ok"] is False


def test_archive_json_refusal_with_many_errors_and_prove_io_error(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    root = svc.root
    svc.new_change("noisy", "Noisy", track="standard", capabilities=["auth"], author="Alice")
    # Fresh template yields many errors; archive refusal should list first 12 and "... more".
    tasks_path = cdir(root, "noisy") / "tasks.md"
    tasks_path.write_text(
        tasks_path.read_text(encoding="utf-8")
        + "".join(f"- [ ] malformed-line-{i}\n" for i in range(6)),
        encoding="utf-8",
    )
    code, out, err = invoke(capsys, root, "archive", "noisy")
    assert code == 1 and "Blocking issues:" in err and "more" in err
    code, out, _ = invoke(capsys, root, "archive", "noisy", "--json")
    assert code == 1 and len(json.loads(out)["change"]["issues"]) > 10


def test_inprocess_root_discovery_without_root_flag(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    nested = svc.root / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    code = main(["status", "--json"])
    captured = capsys.readouterr()
    assert code == 0 and json.loads(captured.out)["project"] == "demo"
    monkeypatch.chdir(svc.root.parent)  # not initialized above temp root
    code = main(["doctor"])
    captured = capsys.readouterr()
    assert code == 2 and "not initialized" in captured.err


def test_trace_removed_requirement_and_taskless_requirement_branches(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    root = svc.root
    # Need a canonical requirement to remove, plus an added requirement that is covered.
    canonical = svc.ws.canonical_path("auth")
    canonical.parent.mkdir(parents=True, exist_ok=True)
    canonical.write_text(
        "# Capability: auth\n\n## Requirements\n\n### FR-009 Old behavior\n"
        "The system MUST keep old behavior.\n\n#### AC-009.1 Old criterion\n"
        "- **Given** old\n- **When** old\n- **Then** old\n",
        encoding="utf-8",
    )
    svc.new_change("replace-old", "Replace old behavior", track="light", capabilities=["auth"], author="Alice")
    base = cdir(root, "replace-old")
    (base / "proposal.md").write_text("# Proposal\n\n## Why\nOld is unsafe.\n\n## What Changes\nReplace old with new.\n", encoding="utf-8")
    (base / "specs" / "auth" / "spec.md").write_text(
        "# Delta Spec: auth\n\n## ADDED Requirements\n\n### FR-010 New behavior\n"
        "The system MUST use new behavior.\n\n#### AC-010.1 New criterion\n"
        "- **Given** new\n- **When** new\n- **Then** new\n\n"
        "## REMOVED Requirements\n\n### FR-009 Old behavior\nRemoved because the old path is unsafe.\n",
        encoding="utf-8",
    )
    (base / "tasks.md").write_text("- [ ] T001 [FR-010] Implement new behavior\n", encoding="utf-8")
    cmd = command_for("checks_remove.py")
    (root / "checks_remove.py").write_text("print('ok')\n", encoding="utf-8")
    (base / "gates.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "gates": [
                    {
                        "id": "tests",
                        "command": cmd,
                        "acceptance": ["AC-010.1"],
                        "report": {"format": "spechelix-json", "path": "evidence/reports/tests.json"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    # Trace shows a REMOVED requirement with no acceptance and no tasks.
    code, out, _ = invoke(capsys, root, "trace", "replace-old")
    assert code == 0 and "FR-009 - Old behavior" in out and "REMOVED | capability auth" in out
    assert "(none)" in out
    # prepare command for helper import; this is only for trace, not proof.
    assert canonical.is_file()


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(path.relative_to(root).as_posix().encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def test_global_diagnostics_flag_keeps_stdout_and_reports_fingerprint_stats(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    make_verified(
        svc,
        "diag-change",
        track="standard",
        title="Diagnostics flag",
        capability="auth",
        req_id="FR-001",
        author="Alice",
    )
    before = _tree_digest(svc.root)
    code0, out0, err0 = invoke(capsys, svc.root, "check", "diag-change", "--json")
    code1, out1, err1 = invoke(
        capsys, svc.root, "--diagnostics", "check", "diag-change", "--json"
    )
    after = _tree_digest(svc.root)

    assert code0 == code1 == 0
    assert json.loads(out0) == json.loads(out1), "diagnostics must not alter stdout JSON"
    assert err0 == ""
    assert before == after, "read-only check with diagnostics must not change the worktree"

    lines = err1.splitlines()
    assert len(lines) == 1, "normal path stderr is exactly one diagnostics JSON line"
    diagnostics = json.loads(lines[0])["fingerprint_diagnostics"]
    assert diagnostics["compute_calls"] >= 1
    assert diagnostics["git_subprocess_count"] >= 0
    assert set(diagnostics["timings_ms"]) == {
        "enumerate",
        "content_hash",
        "binding",
        "git_audit",
        "total",
    }
    assert diagnostics["timings_note"] == "stage timings overlap and must not be added"


def test_global_diagnostics_flag_keeps_error_exit_and_prints_last_line(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    code0, out0, err0 = invoke(capsys, svc.root, "check", "ghost", "--json")
    code1, out1, err1 = invoke(
        capsys, svc.root, "--diagnostics", "check", "ghost", "--json"
    )
    assert code0 == code1
    assert out0 == out1
    assert err1.startswith(err0), "the existing error text must be preserved"
    last = err1.splitlines()[-1]
    diagnostics = json.loads(last)["fingerprint_diagnostics"]
    assert diagnostics["compute_calls"] == 0
    assert diagnostics["git_subprocess_count"] == 0
    assert diagnostics["timings_ms"] == {}


def test_global_diagnostics_flag_on_argparse_error_keeps_error_and_exit_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for argv in (["--diagnostics", "no-such-command"], ["--diagnostics", "new", "missing-title"]):
        with pytest.raises(SystemExit) as exc:
            main(argv)
        captured = capsys.readouterr()
        assert exc.value.code == 2
        lines = captured.err.splitlines()
        assert "error:" in captured.err
        payload = json.loads(lines[-1])["fingerprint_diagnostics"]
        assert payload["compute_calls"] == 0
        assert payload["git_subprocess_count"] == 0
        assert payload["timings_ms"] == {}

        with pytest.raises(SystemExit) as plain_exc:
            main(argv[1:])
        plain = capsys.readouterr()
        assert plain_exc.value.code == exc.value.code == 2
        assert captured.err.splitlines()[:-1] == plain.err.splitlines()
        assert captured.out == plain.out == ""


def test_diagnostics_flag_detection_follows_argparse_result(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    # argparse accepts unambiguous abbreviations: --diag is --diagnostics.
    code, out, err = invoke(capsys, svc.root, "--diag", "status", "--json")
    assert code == 0
    assert json.loads(out)["project"] == "demo"
    payload = json.loads(err.splitlines()[-1])["fingerprint_diagnostics"]
    assert payload["compute_calls"] == 0
    assert payload["timings_ms"] == {}

    # After "--" the token is a positional value, not the diagnostics switch.
    code, out, err = invoke(capsys, svc.root, "check", "--", "--diagnostics")
    assert "fingerprint_diagnostics" not in err


def test_diagnostics_hint_does_not_misfire_on_positionals_or_help(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    # After "--" these tokens are positional values, and a help exit is not an error.
    for args in (
        ("check", "--", "--diagnostics", "extra"),
        ("new", "--", "--diag"),
        ("--help", "--diag"),
    ):
        code, out, err = invoke(capsys, svc.root, *args)
        assert "fingerprint_diagnostics" not in err, (args, err)
        assert "fingerprint_diagnostics" not in out
    # A malformed command that did ask for --diag in the global position still gets it.
    code, out, err = invoke(capsys, svc.root, "--diag", "badcmd")
    assert code == 2
    assert json.loads(err.splitlines()[-1])["fingerprint_diagnostics"]["compute_calls"] == 0


def test_diagnostics_hint_matches_argparse_for_root_value_and_abbreviations(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def run(args: list[str]) -> tuple[int, str, str]:
        try:
            code = main(args)
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 2
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    # A separator can never supply the value of a global option: argparse
    # reports "expected one argument" before it would see --diag.
    for args in (["-C", "--", "--diag"], ["--root", "--", "--diagnostics"]):
        code, _out, err = run(args)
        assert code == 2 and "fingerprint_diagnostics" not in err, (args, err)

    # Unambiguous --root abbreviations are valid global options for argparse.
    for args in (
        ["--ro", ".", "--diag", "badcmd"],
        ["--r", ".", "--diagnostics", "prove"],
        ["--root", ".", "--diagnostics", "prove"],
    ):
        code, _out, err = run(args)
        assert code == 2, (args, err)
        assert json.loads(err.splitlines()[-1])["fingerprint_diagnostics"]["compute_calls"] == 0


def test_diagnostics_hint_handles_single_dash_and_unknown_options(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def run(args: list[str]) -> tuple[int, str, str]:
        try:
            code = main(args)
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 2
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    # argparse allows a lone '-' or a negative number as an option value, and
    # keeps parsing after an unknown option; diagnostics was still accepted.
    for args in (
        ["-C", "-", "--diag", "badcmd"],
        ["--root", "-1", "--diagnostics", "prove"],
        ["--unknown", "--diagnostics", "prove"],
    ):
        code, _out, err = run(args)
        assert code == 2, (args, err)
        assert "fingerprint_diagnostics" in err, (args, err)
        assert json.loads(err.splitlines()[-1])["fingerprint_diagnostics"]["compute_calls"] == 0

    # A lone '-' is consumed as a positional (subcommand) token, so a later
    # --diag is not a global option in that parse.
    code, _out, err = run(["-", "--diag", "badcmd"])
    assert code == 2 and "fingerprint_diagnostics" not in err


def test_diagnostics_uses_the_real_argparse_namespace_on_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The parser's partial Namespace, not an argv re-scan, decides the hint."""

    def run(args: list[str]) -> tuple[int, str, str]:
        try:
            code = main(args)
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 2
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    for args in (
        ["-1", "--diag", "badcmd"],
        ["-.5", "--diag", "badcmd"],
        ["-h=bad", "--diag", "badcmd"],
    ):
        code, _out, err = run(args)
        assert code == 2, (args, err)
        assert "fingerprint_diagnostics" not in err, (args, err)

    for args in (
        ["--root", "-.5", "--diag", "prove"],
        ["-C", "-.5", "--diag", "badcmd"],
    ):
        code, _out, err = run(args)
        assert code == 2, (args, err)
        assert "fingerprint_diagnostics" in err, (args, err)
        assert json.loads(err.splitlines()[-1])["fingerprint_diagnostics"]["compute_calls"] == 0
