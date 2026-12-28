"""Small in-process CLI tests for branches only exercised by subprocess tests."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import spechelix.cli as cli
from spechelix.errors import HelixError
from spechelix.models import Issue
from spechelix.service import SpecHelix

REPO_ROOT = Path(__file__).resolve().parents[1]


def _invoke(capsys: pytest.CaptureFixture[str], root: Path, *args: str) -> tuple[int, str, str]:
    try:
        code = cli.main(["-C", str(root), *args])
    except SystemExit as exc:
        code = int(exc.code) if isinstance(exc.code, int) else 2
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_print_report_issues_with_limit_and_hint(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = SimpleNamespace(
        errors=[Issue("e1", "first message", "error", "do the thing")],
        warnings=[Issue("w1", "second message", "warning")],
        id="demo",
    )
    cli._print_report_issues(report, max_issues=1)
    out = capsys.readouterr().out
    assert "e1: first message" in out
    assert "hint: do the thing" in out
    assert "more issue(s)" in out and "check demo" in out


def test_resolve_root_for_init_uses_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert cli._resolve_root(argparse.Namespace(root=None), for_init=True) == tmp_path.resolve()


def test_print_evidence_tail_early_return_branches(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "bad.json").write_text("{not-json", encoding="utf-8")
    (tmp_path / "list.json").write_text("[]", encoding="utf-8")
    (tmp_path / "empty-output.json").write_text('{"output": {}}', encoding="utf-8")
    for name in ("missing.json", "bad.json", "list.json", "empty-output.json"):
        cli._print_evidence_tail(tmp_path, name)
    assert capsys.readouterr().out == ""


def test_print_evidence_tail_reads_old_and_marks_incomplete_capture(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "legacy.json").write_text(
        json.dumps({"output": {"stderr_tail": "legacy line 1\nlegacy line 2\n"}}),
        encoding="utf-8",
    )
    (tmp_path / "incomplete.json").write_text(
        json.dumps(
            {
                "output": {
                    "stdout_tail": "partial stdout\n",
                    "capture_complete": False,
                    "capture_error": "reader cancelled",
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "incomplete-empty.json").write_text(
        json.dumps(
            {
                "output": {
                    "capture_complete": False,
                    "capture_error": "two streams lost",
                }
            }
        ),
        encoding="utf-8",
    )
    cli._print_evidence_tail(tmp_path, "legacy.json")
    legacy = capsys.readouterr().out
    assert "legacy line 2" in legacy
    assert "output capture: incomplete" not in legacy
    cli._print_evidence_tail(tmp_path, "incomplete.json")
    incomplete = capsys.readouterr().out
    assert "| partial stdout" in incomplete
    assert "output capture: incomplete" in incomplete
    assert "capture error: reader cancelled" in incomplete
    cli._print_evidence_tail(tmp_path, "incomplete-empty.json")
    empty = capsys.readouterr().out
    assert "output capture: incomplete" in empty
    assert "capture error: two streams lost" in empty


def test_parse_finding_specs_valid_and_invalid() -> None:
    assert cli._parse_finding_specs(["F1:minor:summary text", "F2:blocker:a:b"]) == [
        {"id": "F1", "severity": "minor", "summary": "summary text"},
        {"id": "F2", "severity": "blocker", "summary": "a:b"},
    ]
    with pytest.raises(HelixError, match="--finding must be"):
        cli._parse_finding_specs(["bad-format"])


def test_run_command_keyboard_interrupt_returns_130(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def interrupted(args):
        raise KeyboardInterrupt

    assert cli._run_command(argparse.Namespace(func=interrupted)) == 130
    assert "interrupted" in capsys.readouterr().err


def test_new_json_and_check_multiple_human_reports(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    code, out, err = _invoke(
        capsys,
        svc.root,
        "new",
        "cli-json",
        "--title",
        "JSON output",
        "--track",
        "light",
        "--author",
        "Alice",
        "--json",
    )
    assert code == 0 and json.loads(out)["ok"] is True and err == ""
    svc.new_change("cli-two", "Second", track="light", capabilities=["auth"], author="Alice")
    code, out, _ = _invoke(capsys, svc.root, "check")
    assert code == 1
    assert "\n\n" in out  # blank line between two human report blocks


def test_retrack_cli_json_and_human_paths(
    capsys: pytest.CaptureFixture[str], svc: SpecHelix
) -> None:
    svc.new_change("cli-track", "CLI retrack", track="light", capabilities=["auth"], author="Alice")
    code, out, _ = _invoke(
        capsys,
        svc.root,
        "retrack",
        "cli-track",
        "--track",
        "standard",
        "--reason",
        "Needs a review.",
        "--json",
    )
    assert code == 0 and json.loads(out)["track"] == "standard"
    code, out, _ = _invoke(
        capsys,
        svc.root,
        "retrack",
        "cli-track",
        "--track",
        "deep",
        "--reason",
        "Needs adversarial review.",
    )
    assert code == 0 and "Retracked cli-track to [deep]" in out


def test_doctor_human_output_prints_legacy_notes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    example = REPO_ROOT / "examples" / "ledgerlite"
    code, out, err = _invoke(capsys, example, "doctor")
    assert code == 0 and err == ""
    assert "[INFO]" in out and "legacy v0.1 read-only format" in out
