from __future__ import annotations

import json
from pathlib import Path

from conftest import (
    cdir,
    populate_single,
    run_cli,
    run_cli_unrooted,
    set_tasks,
)

from spechelix import __version__
from spechelix.service import SpecHelix


def _json_output(proc: object) -> dict[str, object]:
    return json.loads(proc.stdout)  # type: ignore[attr-defined]


def test_version_and_help_are_available(svc: SpecHelix) -> None:
    proc = run_cli(svc.root, "--version")
    assert proc.returncode == 0
    assert f"SpecHelix {__version__}" in proc.stdout
    proc = run_cli(svc.root, "--help")
    assert proc.returncode == 0
    for command in ("init", "new", "status", "next", "check", "prove", "review", "task", "trace", "archive", "rebase", "doctor"):
        assert command in proc.stdout


def test_init_via_cli_json_and_duplicate_guard(tmp_path: Path) -> None:
    root = tmp_path / "cli-init"
    root.mkdir()
    proc = run_cli(root, "init", "--project", "CLI Demo", "--track", "light", "--agent", "claude", "--json")
    assert proc.returncode == 0, proc.stderr
    data = _json_output(proc)
    assert data["ok"] is True and data["project"] == "CLI Demo" and data["default_track"] == "light"
    assert "claude" in data["adapters"]
    assert (root / ".claude" / "skills" / "spechelix" / "SKILL.md").is_file()
    proc = run_cli(root, "init")
    assert proc.returncode == 2
    assert "already initialized" in proc.stderr
    proc = run_cli(root, "init", "--force", "--agent", "codex", "--json")
    assert proc.returncode == 0
    assert "codex" in _json_output(proc)["adapters"]
    assert (root / ".agents" / "skills" / "spechelix" / "SKILL.md").is_file()


def test_full_standard_lifecycle_through_cli(svc: SpecHelix) -> None:
    root = svc.root
    proc = run_cli(root, "new", "add-login", "--title", "Session login", "--track", "standard", "--capability", "auth", "--author", "Alice", "--json")
    assert proc.returncode == 0, proc.stderr
    data = _json_output(proc)["change"]
    assert data["id"] == "add-login" and data["phase"] == "draft"

    populate_single(svc, "add-login", track="standard")

    proc = run_cli(root, "task", "add-login", "T001", "--json")
    assert proc.returncode == 0, proc.stderr
    assert _json_output(proc)["tasks"]["done"] == 1

    proc = run_cli(root, "prove", "add-login", "--all", "--json")
    assert proc.returncode == 0, proc.stderr
    result = _json_output(proc)
    assert result["passed"] is True and result["results"][0]["exit_code"] == 0
    assert Path(root / result["results"][0]["evidence_path"]).is_file()

    # Author cannot record their own independent review.
    proc = run_cli(root, "review", "add-login", "--reviewer", "alice", "--mode", "independent", "--verdict", "pass", "--notes", "self", "--json")
    assert proc.returncode == 2
    assert "cannot be the change author" in proc.stderr

    proc = run_cli(root, "review", "add-login", "--reviewer", "Bob Reviewer", "--mode", "independent", "--verdict", "pass", "--notes", "Checked spec, diff, and fresh evidence.", "--json")
    assert proc.returncode == 0, proc.stderr
    assert _json_output(proc)["verdict"] == "pass"

    proc = run_cli(root, "check", "add-login", "--json")
    assert proc.returncode == 0, proc.stderr
    checked = _json_output(proc)
    assert checked["ok"] is True and checked["changes"][0]["phase"] == "verified"

    proc = run_cli(root, "trace", "add-login", "--json")
    assert proc.returncode == 0, proc.stderr
    trace = _json_output(proc)
    assert trace["change"]["verified"] is True
    assert trace["requirements"][0]["acceptance"][0]["coverage"] == "passed"

    proc = run_cli(root, "archive", "add-login", "--json")
    assert proc.returncode == 0, proc.stderr
    archived = _json_output(proc)
    assert archived["ok"] is True and archived["merged_capabilities"] == ["auth"]
    assert (root / archived["archive_path"] / "manifest.json").is_file()

    proc = run_cli(root, "doctor", "--json")
    assert proc.returncode == 0, proc.stderr
    assert _json_output(proc)["ok"] is True

    proc = run_cli(root, "status", "--json")
    status = _json_output(proc)
    assert status["archived_count"] == 1 and status["active_changes"] == []
    assert status["capabilities"] == ["auth"]


def test_human_output_flow_is_ascii_safe_and_actionable(svc: SpecHelix) -> None:
    root = svc.root
    proc = run_cli(root, "new", "human-flow", "--title", "Human flow", "--track", "light", "--author", "Alice")
    assert proc.returncode == 0
    assert "Created change human-flow [light]" in proc.stdout
    assert "\ufffd" not in proc.stdout
    proc = run_cli(root, "next", "human-flow")
    assert proc.returncode == 0
    assert "human-flow [light] - draft" in proc.stdout
    assert "Why" in proc.stdout
    proc = run_cli(root, "status")
    assert proc.returncode == 0
    assert "Project: demo" in proc.stdout and "Active changes (1)" in proc.stdout and "human-flow" in proc.stdout
    proc = run_cli(root, "next")
    assert proc.returncode == 0 and "human-flow" in proc.stdout
    proc = run_cli(root, "check")
    assert proc.returncode == 1
    assert "[FAIL] human-flow [light] phase=draft" in proc.stdout
    assert "[ERROR]" in proc.stdout and "hint:" in proc.stdout


def test_check_exit_codes_and_no_active_changes(svc: SpecHelix) -> None:
    proc = run_cli(svc.root, "check", "--json")
    assert proc.returncode == 0
    assert _json_output(proc) == {"ok": True, "strict": False, "changes": []}
    proc = run_cli(svc.root, "check")
    assert proc.returncode == 0 and "No active changes." in proc.stdout
    proc = run_cli(svc.root, "check", "ghost")
    assert proc.returncode == 2
    assert "Unknown active change" in proc.stderr
    proc = run_cli(svc.root, "archive", "ghost")
    assert proc.returncode == 2


def test_prove_failure_output_and_exit_codes(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("bad-gate", "Bad gate", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "bad-gate",
        track="light",
        script="bad.py",
        script_code="import sys\nprint('assertion exploded', file=sys.stderr)\nsys.exit(4)\n",
    )
    proc = run_cli(root, "prove", "bad-gate")
    assert proc.returncode == 1
    assert "[FAIL] tests" in proc.stdout and "exit=4" in proc.stdout
    assert "assertion exploded" in proc.stdout
    assert "Proof failed for bad-gate" in proc.stdout

    proc = run_cli(root, "prove", "bad-gate", "--json")
    assert proc.returncode == 1
    data = _json_output(proc)
    assert data["passed"] is False and data["results"][0]["exit_code"] == 4

    for extra in (["--gate", "tests", "--all"], ["--gate", "missing"]):
        proc = run_cli(root, "prove", "bad-gate", *extra)
        assert proc.returncode == 2, (extra, proc.returncode, proc.stderr)
    proc = run_cli(root, "prove", "bad-gate", "--gate", "tests", "--timeout", "0")
    assert proc.returncode == 2 and "timeout" in proc.stderr


def test_archive_refusal_is_clear_in_human_and_json_modes(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("not-ready", "Not ready", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "not-ready", track="standard")
    proc = run_cli(root, "archive", "not-ready")
    assert proc.returncode == 1
    assert "Archive refused" in proc.stderr and "Blocking issues" in proc.stderr
    assert "open-tasks" in proc.stderr and "review-required" in proc.stderr
    proc = run_cli(root, "archive", "not-ready", "--json")
    assert proc.returncode == 1
    data = _json_output(proc)
    assert data["ok"] is False and data["change"]["id"] == "not-ready" and data["change"]["verified"] is False
    assert not svc.ws.canonical_path("auth").exists()
    assert cdir(root, "not-ready").is_dir()


def test_task_reopen_unknown_and_next_json(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("tasks-cli", "Tasks CLI", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "tasks-cli", track="light", script="checks.py")
    proc = run_cli(root, "task", "tasks-cli", "T001", "--json")
    assert proc.returncode == 0 and _json_output(proc)["tasks"]["done"] == 1
    proc = run_cli(root, "task", "tasks-cli", "T001", "--undone", "--json")
    assert proc.returncode == 0 and _json_output(proc)["tasks"]["done"] == 0
    assert _json_output(proc)["phase"] == "planned"
    proc = run_cli(root, "task", "tasks-cli", "T999")
    assert proc.returncode == 2 and "exactly once" in proc.stderr
    proc = run_cli(root, "next", "tasks-cli", "--json")
    data = _json_output(proc)
    assert data["changes"][0]["id"] == "tasks-cli" and data["changes"][0]["next_steps"]
    proc = run_cli(root, "trace", "tasks-cli")
    assert proc.returncode == 0
    assert "tasks-cli [light] - Tasks CLI" in proc.stdout
    assert "FR-001 - Session expiry" in proc.stdout


def test_rebase_through_cli_and_missing_reason(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("cli-rebase", "Rebase CLI", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "cli-rebase", track="light", script="checks.py")
    set_tasks(svc, "cli-rebase")
    proc = run_cli(root, "prove", "cli-rebase", "--all")
    assert proc.returncode == 0
    proc = run_cli(root, "rebase", "cli-rebase", "--reason", "Reviewed overlap, still valid.", "--json")
    assert proc.returncode == 0
    report = _json_output(proc)
    assert report["id"] == "cli-rebase" and report["baseline_stale"] is False
    assert report["verified"] is True
    proc = run_cli(root, "rebase", "cli-rebase")
    assert proc.returncode == 2


def test_status_and_doctor_exit_on_integrity_failure(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("doomed", "Doomed archive", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, "doomed", track="light", script="checks.py")
    set_tasks(svc, "doomed")
    assert run_cli(root, "prove", "doomed", "--all").returncode == 0
    proc = run_cli(root, "archive", "doomed", "--json")
    assert proc.returncode == 0
    archive_dir = root / _json_output(proc)["archive_path"]
    (archive_dir / "proposal.md").write_text("tampered", encoding="utf-8")
    proc = run_cli(root, "doctor", "--json")
    assert proc.returncode == 1
    data = _json_output(proc)
    assert data["ok"] is False and any("integrity" in error for error in data["errors"])
    proc = run_cli(root, "doctor")
    assert proc.returncode == 1 and "FAILED" in proc.stdout and "[ERROR]" in proc.stdout


def test_cli_can_init_from_cwd_and_discover_parent_workspace(tmp_path: Path) -> None:
    project_dir = tmp_path / "from-cwd"
    project_dir.mkdir()
    proc = run_cli_unrooted(project_dir, "init", "--project", "CWD Project", "--json")
    assert proc.returncode == 0, proc.stderr
    assert _json_output(proc)["project"] == "CWD Project"
    nested = project_dir / "src" / "deep"
    nested.mkdir(parents=True)
    proc = run_cli_unrooted(nested, "status", "--json")
    assert proc.returncode == 0, proc.stderr
    assert _json_output(proc)["project"] == "CWD Project"
    proc = run_cli_unrooted(nested, "doctor", "--json")
    assert proc.returncode == 0, proc.stderr
    plain = tmp_path / "plain-not-initialized"
    plain.mkdir()
    proc = run_cli_unrooted(plain, "status")
    assert proc.returncode == 2 and "not initialized" in proc.stderr


def test_empty_explicit_root_never_writes_to_the_discovered_project(svc: SpecHelix) -> None:
    nested = svc.root / "src"
    nested.mkdir()
    proc = run_cli_unrooted(nested, "-C", "", "new", "misplaced", "--title", "Wrong project")
    assert not cdir(svc.root, "misplaced").exists()
    assert proc.returncode == 2 and "--root" in proc.stderr

    proc = run_cli_unrooted(nested, "--diagnostics", "--root=", "init", "--json")
    assert not (nested / ".spechelix").exists()
    assert proc.returncode == 2 and not proc.stdout
    assert "--root" in proc.stderr
    assert json.loads(proc.stderr.splitlines()[-1])["fingerprint_diagnostics"]["compute_calls"] == 0

    proc = run_cli_unrooted(nested, "status", "--json")
    assert proc.returncode == 0 and json.loads(proc.stdout)["project"] == svc.ws.project


def test_explicit_root_rejects_a_file_but_allows_a_new_directory(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("keep", encoding="utf-8")
    proc = run_cli_unrooted(tmp_path, "--root", str(path), "init")
    assert proc.returncode == 2 and "--root" in proc.stderr and "Traceback" not in proc.stderr
    assert path.read_text(encoding="utf-8") == "keep"

    root = tmp_path / "new project" / "nested"
    proc = run_cli_unrooted(tmp_path, "-C", str(root), "init", "--json")
    assert proc.returncode == 0 and Path(json.loads(proc.stdout)["root"]) == root.resolve()


def test_failure_tail_is_shown_for_human_prove(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("tail", "Tail", track="light", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "tail",
        track="light",
        script="tail.py",
        script_code="import sys\nfor i in range(3): print(f'line {i}', file=sys.stderr)\nsys.exit(1)\n",
    )
    proc = run_cli(root, "prove", "tail", "--gate", "tests")
    assert proc.returncode == 1
    assert "output (tail):" in proc.stdout and "| line 2" in proc.stdout
