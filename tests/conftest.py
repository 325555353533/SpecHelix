from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from spechelix import workspace_identity as wi
from spechelix.policy import TRACK_POLICY
from spechelix.service import SpecHelix

GATE_RUNNER_FILENAME = "_run_test_gate.py"
GATE_RUNNER_CODE = (
    "from __future__ import annotations\n"
    "import json, subprocess, sys\n"
    "from pathlib import Path\n"
    "\n"
    "def main() -> int:\n"
    "    script, report = sys.argv[1], Path(sys.argv[2])\n"
    "    proc = subprocess.run([sys.executable, script], check=False)\n"
    "    report.parent.mkdir(parents=True, exist_ok=True)\n"
    "    payload = {\n"
    "        'schema_version': 1,\n"
    "        'tests_run': 1,\n"
    "        'tests_passed': 1 if proc.returncode == 0 else 0,\n"
    "        'tests_failed': 0 if proc.returncode == 0 else 1,\n"
    "        'tests_errors': 0,\n"
    "        'tests_skipped': 0,\n"
    "    }\n"
    "    report.write_text(json.dumps(payload), encoding='utf-8')\n"
    "    return proc.returncode\n"
    "\n"
    "if __name__ == '__main__':\n"
    "    raise SystemExit(main())\n"
)


@pytest.fixture
def index_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate Git discovery and prevent optional status refreshes changing the index."""
    # Do not delete inherited empty GIT_CONFIG_VALUE_* entries: restoring an
    # empty string on Windows removes it from subsequent child environments.
    for name in wi._GIT_DISCOVERY_ENV:
        if os.environ.get(name):
            monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")


@pytest.fixture
def svc(tmp_path: Path) -> SpecHelix:
    root = tmp_path / "repo"
    root.mkdir()
    return SpecHelix.init(root, project="demo", agent="generic")


def command_for(script: str) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline([sys.executable, script])
    return f"{shlex.quote(sys.executable)} {shlex.quote(script)}"


def ensure_gate_runner(root: Path) -> None:
    runner = root / GATE_RUNNER_FILENAME
    if not runner.exists():
        write_script(root, GATE_RUNNER_FILENAME, GATE_RUNNER_CODE)


def wrapped_gate_command(root: Path, script: str, change_id: str, gate_id: str = "tests") -> str:
    """Return a command that runs a test script and writes a structured count report."""

    ensure_gate_runner(root)
    report_rel = f".spechelix/changes/{change_id}/evidence/reports/{gate_id}.json"
    args = [sys.executable, GATE_RUNNER_FILENAME, script, report_rel]
    if os.name == "nt":
        return subprocess.list2cmdline(args)
    return " ".join(shlex.quote(arg) for arg in args)


def write_script(root: Path, name: str, code: str) -> None:
    (root / name).write_text(code, encoding="utf-8")


def write_utf8(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def cdir(root: Path, change_id: str) -> Path:
    return root / ".spechelix" / "changes" / change_id


def populate_single(
    svc: SpecHelix,
    change_id: str,
    *,
    track: str = "standard",
    capability: str = "auth",
    req_id: str = "FR-001",
    ac_id: str | None = None,
    script: str = "check.py",
    script_code: str = "print('all checks passed')\n",
    gate_id: str = "tests",
    gate_command: str | None = None,
    gate_acceptance: list[str] | None = None,
    omit_proposal: tuple[str, ...] = (),
    omit_design: tuple[str, ...] = (),
    tasks_text: str | None = None,
    req_title: str = "Session expiry",
) -> tuple[str, str]:
    """Fill a newly-created change with valid single-requirement artifacts.

    Returns (acceptance_id, command). Tests override individual files afterwards
    when they need multi-requirement, failing, or malformed inputs.
    """

    root = svc.root
    base = cdir(root, change_id)
    suffix = req_id.split("-")[-1]
    ac = ac_id or f"AC-{suffix}.1"
    acceptance = gate_acceptance or [ac]
    report_rel = f"evidence/reports/{gate_id}.json"
    cmd = gate_command or wrapped_gate_command(root, script, change_id, gate_id)

    proposal_parts = {
        "Why": "Users need expiring sessions to reduce account takeover risk.",
        "What Changes": "Reject expired session tokens at the protected endpoint.",
        "Alternatives Considered": "Long-lived tokens were simpler but fail the security goal; refresh tokens are deferred.",
        "Non-Goals": "Refresh-token rotation and OAuth provider integration are out of scope.",
    }
    order = ["Why", "What Changes", "Alternatives Considered", "Non-Goals"]
    proposal = f"# Proposal: {change_id}\n"
    for heading in order:
        if heading in omit_proposal:
            continue
        if heading == "Why" or heading == "What Changes" or (
            heading == "Alternatives Considered" and track in {"standard", "deep"}
        ) or (heading == "Non-Goals" and track == "deep"):
            proposal += f"\n## {heading}\n\n{proposal_parts[heading]}\n"
    write_utf8(base / "proposal.md", proposal)

    if track != "light":
        design_parts = {
            "Approach": "Add an expiry check to session validation and return 401 for expired tokens.",
            "Risks": "Clock skew may reject tokens slightly early; use the existing UTC clock abstraction.",
            "Verification Strategy": "Unit and integration tests exercise valid, expired, and boundary tokens, then independent review checks spec compliance.",
            "Rollback": "Restore the previous validator and revert the migration; no destructive data rewrite is needed.",
        }
        design = f"# Design: {change_id}\n"
        for heading in ("Approach", "Risks", "Verification Strategy", "Rollback"):
            if heading == "Rollback" and track != "deep":
                continue
            if heading in omit_design:
                continue
            design += f"\n## {heading}\n\n{design_parts[heading]}\n"
        write_utf8(base / "design.md", design)
    elif not omit_design:
        design_path = base / "design.md"
        if design_path.exists():
            design_path.unlink()

    delta = (
        f"# Delta Spec: {capability}\n\n## ADDED Requirements\n\n"
        f"### {req_id} {req_title}\n"
        "The system MUST reject session tokens once they are expired.\n\n"
        f"#### {ac} Expired token is rejected\n"
        "- **Given** a session token expired one minute ago\n"
        "- **When** the client calls a protected endpoint\n"
        "- **Then** the response status is 401 and no protected data is returned\n"
    )
    write_utf8(base / "specs" / capability / "spec.md", delta)

    write_utf8(
        base / "tasks.md",
        tasks_text
        if tasks_text is not None
        else f"# Tasks: {change_id}\n\n- [ ] T001 [{req_id}] Implement expiry check with a failing-first test\n",
    )
    if script and "*" not in script and "\\" not in script and "/" not in script:
        write_script(root, script, script_code)
    gates = {
        "schema_version": 2,
        "gates": [
            {
                "id": gate_id,
                "command": cmd,
                "acceptance": acceptance,
                "description": "Automated acceptance verification",
                "report": {"format": "spechelix-json", "path": report_rel},
            }
        ],
    }
    write_utf8(base / "gates.json", json.dumps(gates, indent=2) + "\n")
    return ac, cmd


def set_tasks(svc: SpecHelix, change_id: str, task_ids: tuple[str, ...] = ("T001",)) -> None:
    for task_id in task_ids:
        svc.set_task(change_id, task_id, done=True)


def finish_reviews(
    svc: SpecHelix,
    change_id: str,
    *,
    track: str = "standard",
    reviewer: str = "Independent Reviewer",
    verdict: str = "pass",
) -> None:
    for mode in TRACK_POLICY[track].review_modes:
        reviewer_for_mode = reviewer
        if track == "deep" and mode == "adversarial":
            # Deep requires independent and adversarial passes from distinct reviewer keys.
            reviewer_for_mode = (
                "Adversarial Reviewer"
                if reviewer.strip().casefold() == "independent reviewer"
                else f"{reviewer} (Adversarial)"
            )
        svc.record_review(
            change_id,
            reviewer=reviewer_for_mode,
            mode=mode,
            verdict=verdict,
            notes="Checked every acceptance criterion, reviewed the diff, and inspected fresh evidence. Residual risk: test oracle is limited to the stated scenarios.",
        )


def make_verified(
    svc: SpecHelix,
    change_id: str,
    *,
    track: str = "standard",
    title: str = "Session expiry",
    capability: str = "auth",
    req_id: str = "FR-001",
    author: str = "Author One",
    gate_id: str = "tests",
) -> dict[str, Any]:
    svc.new_change(change_id, title, track=track, capabilities=[capability], author=author)
    populate_single(svc, change_id, track=track, capability=capability, req_id=req_id, gate_id=gate_id)
    set_tasks(svc, change_id, ("T001",))
    result = svc.prove(change_id, gate_ids=[gate_id])
    assert result["passed"], result
    finish_reviews(svc, change_id, track=track)
    report = svc.check(change_id)[0]
    assert report.verified, [issue.to_dict() for issue in report.errors]
    return report.to_dict()


def run_cli(root: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    src = str(Path(__file__).resolve().parents[1] / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = src + (os.pathsep + existing if existing else "")
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "spechelix", "-C", str(root), *args],
        cwd=str(cwd or root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )


def run_cli_unrooted(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the CLI without -C so root discovery / cwd initialization is exercised."""

    env = os.environ.copy()
    src = str(Path(__file__).resolve().parents[1] / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = src + (os.pathsep + existing if existing else "")
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "spechelix", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
