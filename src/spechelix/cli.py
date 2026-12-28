"""Command-line interface for SpecHelix.

Exit codes: 0 success, 1 a check/proof/archive/doctor gate failed, 2 usage or
configuration error. Human output is plain text; every read/write command has a
machine-readable ``--json`` mode.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__
from .errors import ArchiveBlockedError, HelixError
from .fingerprint import fingerprint_diagnostics
from .models import TRACKS
from .service import SpecHelix
from .util import find_project_root


def _emit_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def _print_steps(steps: list[str], *, limit: int | None = None) -> None:
    shown = steps if limit is None else steps[:limit]
    for index, step in enumerate(shown, start=1):
        print(f"  {index}. {step}")
    if limit is not None and len(steps) > limit:
        print(f"  ... and {len(steps) - limit} more (run: spechelix next <change>)")


def _short_hash(value: str | None) -> str:
    if value is None:
        return "new"
    return value[:12]


def _print_report_issues(report: Any, *, max_issues: int | None = None) -> None:
    issues = list(report.errors) + list(report.warnings)
    if max_issues is not None:
        for issue in issues[:max_issues]:
            print(f"  [{issue.severity.upper()}] {issue.code}: {issue.message}")
            if issue.hint:
                print(f"    hint: {issue.hint}")
        if len(issues) > max_issues:
            print(f"  ... and {len(issues) - max_issues} more issue(s); run: spechelix check {report.id}")
        return
    if not issues:
        print("  No issues.")
        return
    for issue in issues:
        print(f"  [{issue.severity.upper()}] {issue.code}: {issue.message}")
        if issue.hint:
            print(f"    hint: {issue.hint}")


def _resolve_root(args: argparse.Namespace, *, for_init: bool = False) -> Path:
    if args.root:
        return Path(args.root).resolve()
    start = Path.cwd()
    if for_init:
        return start
    return find_project_root(start) or start.resolve()


def _load(args: argparse.Namespace) -> SpecHelix:
    return SpecHelix.load(_resolve_root(args))


def _cmd_init(args: argparse.Namespace) -> int:
    root = _resolve_root(args, for_init=True)
    service = SpecHelix.init(
        root,
        project=args.project,
        default_track=args.track,
        agent=args.agent,
        force=args.force,
    )
    ws = service.ws
    if args.json:
        _emit_json(
            {
                "ok": True,
                "root": str(ws.root),
                "project": ws.project,
                "default_track": ws.default_track,
                "adapters": ws.adapters,
                "next": 'spechelix new first-change --title "First change" --track light',
            }
        )
        return 0
    print(f"SpecHelix initialized at {ws.root}")
    print(f"  project: {ws.project}")
    print(f"  default track: {ws.default_track}")
    print(f"  adapters: {', '.join(ws.adapters)}")
    print("  constitution: .spechelix/constitution.md")
    print("  agent guide: AGENTS.md + .spechelix/skills/spechelix/SKILL.md")
    print("Next:")
    print('  spechelix new first-change --title "First change" --track light')
    return 0


def _cmd_new(args: argparse.Namespace) -> int:
    service = _load(args)
    report = service.new_change(
        args.change_id,
        args.title,
        track=args.track,
        capabilities=args.capability or ["core"],
        author=args.author,
    )
    if args.json:
        _emit_json({"ok": True, "change": report.to_dict()})
        return 0
    print(f"Created change {report.id} [{report.track}] author={report.author}")
    print(f"  title: {report.title}")
    print(f"  directory: .spechelix/changes/{report.id}")
    print(f"  phase: {report.phase}")
    print("Next:")
    _print_steps(report.next_steps, limit=6)
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    service = _load(args)
    status = service.status()
    if args.json:
        _emit_json(status)
        return 0
    ws = service.ws
    print(f"Project: {ws.project}  ({ws.root})")
    caps = status["capabilities"]
    print(f"Canonical capabilities ({len(caps)}): {', '.join(caps) if caps else '(none yet)'}")
    active = status["active_changes"]
    print(f"Active changes ({len(active)}):")
    if not active:
        print("  (none)")
    else:
        id_width = max(8, max(len(item["id"]) for item in active))
        for item in active:
            tasks = item["tasks"]
            gates = item["gates"]
            acceptance = item["acceptance"]
            print(
                f"  {item['id']:<{id_width}}  {item['track']:<8}  {item['phase']:<11}  "
                f"tasks {tasks['done']}/{tasks['total']}  gates {gates['passed']}/{gates['total']}  "
                f"AC {acceptance['covered']}/{acceptance['total']}"
            )
    print(f"Archived changes: {status['archived_count']}")
    if active:
        print("Next: spechelix next [change]")
    return 0


def _cmd_next(args: argparse.Namespace) -> int:
    service = _load(args)
    reports = service.check(args.change_id)
    payload = {
        "ok": True,
        "changes": [
            {
                "id": report.id,
                "title": report.title,
                "track": report.track,
                "phase": report.phase,
                "next_steps": report.next_steps,
            }
            for report in reports
        ],
    }
    if args.json:
        _emit_json(payload)
        return 0
    if not reports:
        print('No active changes. Start one: spechelix new <id> --title "Outcome" --track light')
        return 0
    for report in reports:
        print(f"{report.id} [{report.track}] - {report.phase}")
        _print_steps(report.next_steps)
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    requested_mode = getattr(args, "fingerprint_mode", None)
    if args.strict and requested_mode == "fast":
        raise HelixError(
            "--strict cannot be combined with --fingerprint-mode fast.",
            exit_code=2,
        )
    service = _load(args)
    fingerprint_mode = requested_mode or "strict"
    reports = service.check(args.change_id, fingerprint_mode=fingerprint_mode)
    ok = all(not report.errors and not (args.strict and report.warnings) for report in reports)
    # Strict mode can fail an otherwise verified change. Keep its archive eligibility
    # intact, but replace the normal success advice for this invocation.
    strict_steps = {
        report.id: [f"Resolve the warnings, then rerun: spechelix check {report.id} --strict"]
        for report in reports
        if args.strict and report.verified and report.warnings
    }
    payload = {
        "ok": ok,
        "strict": bool(args.strict),
        "changes": [report.to_dict() for report in reports],
    }
    if fingerprint_mode == "fast":
        payload["fingerprint_mode"] = "fast"
    if args.json:
        for change in payload["changes"]:
            if change["id"] in strict_steps:
                change["next_steps"] = strict_steps[change["id"]]
        _emit_json(payload)
        return 0 if ok else 1
    if not reports:
        print("No active changes.")
        return 0
    for index, report in enumerate(reports):
        if index:
            print()
        if report.id in strict_steps:
            print(
                f"[FAIL] {report.id} [{report.track}] phase={report.phase} - "
                "warnings fail the --strict check"
            )
        elif report.verified:
            print(
                f"[OK] {report.id} [{report.track}] phase={report.phase} - "
                "every gate and required review is satisfied"
            )
        else:
            print(f"[FAIL] {report.id} [{report.track}] phase={report.phase}")
        if report.fingerprint is not None:
            fingerprint = report.fingerprint
            print(
                "  fingerprint: "
                f"requested={fingerprint.get('requested_mode')} "
                f"effective={fingerprint.get('effective_mode')} "
                f"hit={fingerprint.get('hit_source')} "
                f"fallback={fingerprint.get('fallback_reason')} "
                f"full_read_files={fingerprint.get('full_read_files', 0)}"
            )
        _print_report_issues(report)
        steps = strict_steps.get(report.id) if report.verified else report.next_steps
        if steps:
            print("  Next:")
            _print_steps(steps, limit=8)
    return 0 if ok else 1


def _cmd_prove(args: argparse.Namespace) -> int:
    service = _load(args)
    if args.all and args.gate:
        raise HelixError("Use either --all or --gate, not both.")
    result = service.prove(
        args.change_id,
        gate_ids=None if not args.gate else args.gate,
        timeout=args.timeout,
    )
    if args.json:
        _emit_json(result)
        return 0 if result["passed"] else 1
    for item in result["results"]:
        label = "PASS" if item["passed"] else "FAIL"
        print(
            f"[{label}] {item['gate']}  exit={item['exit_code']}  {item['duration_ms']}ms  "
            f"fingerprint={item['fingerprint'][:12]}"
        )
        result_counts = item.get("result")
        if isinstance(result_counts, dict):
            print(
                "  checks: "
                f"run={result_counts['tests_run']} passed={result_counts['tests_passed']} "
                f"failed={result_counts['tests_failed']} errors={result_counts['tests_errors']} "
                f"skipped={result_counts['tests_skipped']}"
            )
        print(f"  evidence: {item['evidence_path']}")
        if not item["passed"]:
            print(f"  detail: {item['detail']}")
            _print_evidence_tail(service.root, item["evidence_path"])
    if result["passed"]:
        print(f"Proof passed for {args.change_id}. Run: spechelix check {args.change_id}")
        return 0
    failed = sum(1 for item in result["results"] if not item["passed"])
    print(
        f"Proof failed for {args.change_id}: {failed} of {len(result['results'])} gate(s) did not pass."
    )
    return 1


def _print_evidence_tail(root: Path, evidence_path: str, *, max_lines: int = 10) -> None:
    try:
        data = json.loads((root / evidence_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return
    output = data.get("output") if isinstance(data, dict) else None
    if not isinstance(output, dict):
        return
    incomplete = output.get("capture_complete") is False
    capture_error = output.get("capture_error")
    stderr = str(output.get("stderr_tail") or "").strip()
    stdout = str(output.get("stdout_tail") or "").strip()
    text = stderr or stdout
    if not text:
        if incomplete:
            print("  output capture: incomplete")
            if isinstance(capture_error, str) and capture_error:
                print(f"  capture error: {capture_error}")
        return
    lines = text.splitlines()[-max_lines:]
    print("  output (tail):")
    for line in lines:
        print(f"    | {line}")
    if incomplete:
        print("  output capture: incomplete")
        if isinstance(capture_error, str) and capture_error:
            print(f"  capture error: {capture_error}")


def _parse_finding_specs(raw_specs: list[str] | None) -> list[dict[str, str]]:
    parsed: list[dict[str, str]] = []
    for raw in raw_specs or []:
        parts = raw.split(":", 2)
        if len(parts) != 3:
            raise HelixError(
                "--finding must be ID:SEVERITY:SUMMARY, for example F1:blocker:AC-001.1 is not verified."
            )
        parsed.append({"id": parts[0], "severity": parts[1], "summary": parts[2]})
    return parsed


def _cmd_review(args: argparse.Namespace) -> int:
    service = _load(args)
    result = service.record_review(
        args.change_id,
        reviewer=args.reviewer,
        mode=args.mode,
        verdict=args.verdict,
        notes=args.notes,
        findings=_parse_finding_specs(args.finding),
        resolves=args.resolve,
    )
    if args.json:
        _emit_json(result)
        return 0
    verdict = result["verdict"].upper()
    print(
        f"Recorded {result['mode']} review for {result['change']}: {verdict} by {result['reviewer']}"
    )
    print(f"  fingerprint: {result['fingerprint'][:16]}")
    print(f"  evidence: {result['evidence_path']}")
    for finding in result.get("findings") or []:
        print(
            f"  raised {finding['id']} [{finding['severity']}]: {finding['summary']}"
        )
    if result.get("resolves"):
        print("  resolved finding(s): " + ", ".join(result["resolves"]))
    if result.get("open_blocking_findings"):
        print(
            "  open blocking finding(s) remain: "
            + ", ".join(result["open_blocking_findings"])
            + " (only the original reviewer can resolve them after rework and fresh proof)"
        )
    print(f"Next: spechelix check {args.change_id}")
    return 0


def _cmd_task(args: argparse.Namespace) -> int:
    service = _load(args)
    report = service.set_task(args.change_id, args.task_id, done=not args.undone)
    if args.json:
        _emit_json(report.to_dict())
        return 0
    mark = "open" if args.undone else "done"
    print(
        f"Task {args.task_id} marked {mark} - {report.id} is {report.phase} "
        f"(tasks {report.tasks_done()}/{len(report.tasks)})."
    )
    if report.next_steps:
        print("Next:")
        _print_steps(report.next_steps, limit=5)
    return 0


def _cmd_trace(args: argparse.Namespace) -> int:
    service = _load(args)
    trace = service.trace(args.change_id)
    if args.json:
        _emit_json(trace)
        return 0
    change = trace["change"]
    print(
        f"{change['id']} [{change['track']}] - {change['title']}\n"
        f"phase={change['phase']}  verified={str(change['verified']).lower()}  "
        f"author={change['author']}"
    )
    if change["baseline_stale"]:
        print("  NOTE: canonical baseline is stale; review overlap and rebase before archiving.")
    if not trace["requirements"]:
        print("  No requirements parsed yet.")
    for requirement in trace["requirements"]:
        print(f"\n{requirement['id']} - {requirement['title']}")
        print(f"  {requirement['operation']} | capability {requirement['capability']}")
        for task in requirement["tasks"]:
            mark = "x" if task["done"] else " "
            print(f"  task {task['id']} [{mark}] {task['description']}")
        if not requirement["tasks"]:
            print("  tasks: (none)")
        for acceptance in requirement["acceptance"]:
            print(f"  {acceptance['id']} - {acceptance['title']}  [{acceptance['coverage'].upper()}]")
            if not acceptance["gates"]:
                print("    gates: (none mapped)")
            for gate in acceptance["gates"]:
                extra = (
                    f", exit={gate['exit_code']}, recorded={gate['recorded_at']}"
                    if gate["recorded_at"]
                    else ""
                )
                print(f"    gate {gate['gate']}: {gate['state']}{extra}")
                if gate["evidence_path"]:
                    print(f"      evidence: .spechelix/changes/{change['id']}/{gate['evidence_path']}")
    if trace["reviews"]:
        print("\nReviews:")
        for review in trace["reviews"]:
            state = "fresh" if review["fresh"] else "stale"
            print(
                f"  {review['mode']}: {review['verdict']} by {review['reviewer']} "
                f"({state}, {review['recorded_at']})"
            )
    if trace.get("findings"):
        print("\nFindings:")
        for finding in trace["findings"]:
            resolution = (
                f"resolved by {finding['resolved_by']} at {finding['resolved_at']}"
                if finding["status"] == "resolved"
                else "OPEN" + (" (blocking)" if finding.get("blocking") else " (non-blocking)")
            )
            print(
                f"  {finding['id']} [{finding['severity']}] {resolution} - "
                f"{finding['summary']} (raised by {finding['raised_by']})"
            )
    print(f"\nIssues: {len(trace['issues'])}")
    return 0


def _cmd_archive(args: argparse.Namespace) -> int:
    service = _load(args)
    try:
        result = service.archive(args.change_id)
    except ArchiveBlockedError as exc:
        report = exc.report
        if args.json:
            _emit_json(
                {
                    "ok": False,
                    "error": exc.message,
                    "change": report.to_dict() if hasattr(report, "to_dict") else None,
                }
            )
        else:
            print(
                f"Archive refused for {args.change_id}: change is not verified or archive re-verification failed.",
                file=sys.stderr,
            )
            if hasattr(report, "errors"):
                print("Blocking issues:", file=sys.stderr)
                for issue in report.errors[:12]:
                    print(f"  [ERROR] {issue.code}: {issue.message}", file=sys.stderr)
                if len(report.errors) > 12:
                    print(f"  ... and {len(report.errors) - 12} more", file=sys.stderr)
            print(f"Next: spechelix next {args.change_id}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json({"ok": True, **result})
        return 0
    print(f"Archived {result['change_id']} -> {result['archive_path']}")
    print("  merged capabilities: " + ", ".join(result["merged_capabilities"]))
    for cap in result["merged_capabilities"]:
        print(
            f"  {cap}: {_short_hash(result['specs_before'].get(cap))} -> "
            f"{_short_hash(result['specs_after'].get(cap))}"
        )
    reverification = result.get("reverification") or []
    if reverification:
        summary = ", ".join(
            f"{item['gate']}={'passed' if item['passed'] else 'failed'} (exit {item['exit_code']})"
            for item in reverification
        )
        print(f"  re-verified on current tree: {summary}")
    print(f"  manifest: {result['archive_path']}/manifest.json")
    print("Next: spechelix doctor")
    return 0


def _cmd_rebase(args: argparse.Namespace) -> int:
    service = _load(args)
    report = service.rebase(
        args.change_id, reason=args.reason, accept_overlap=args.accept_overlap
    )
    if args.json:
        _emit_json(report.to_dict())
        return 0
    print(f"Rebased {report.id}: baseline accepted; phase={report.phase}")
    error_codes = {issue.code for issue in report.errors}
    if {"evidence-stale", "review-required"} & error_codes:
        print("  Note: inputs may have changed; old evidence/reviews are stale until refreshed.")
    if report.next_steps:
        print("Next:")
        _print_steps(report.next_steps, limit=6)
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    service = _load(args)
    result = service.doctor()
    if args.json:
        _emit_json(result)
        return 0 if result["ok"] else 1
    state = "OK" if result["ok"] else "FAILED"
    print(f"SpecHelix doctor: {state}")
    print(f"  project: {result['project']}  generator: {result['generator_version']}")
    print(
        f"  canonical capabilities: {len(result['canonical_capabilities'])}  "
        f"active changes: {result['active_changes']}  archived changes: {result['archived_changes']}"
    )
    compatibility = result.get("compatibility")
    if isinstance(compatibility, dict):
        print(
            f"  compatibility: {compatibility['status']} "
            f"(project generator {compatibility.get('project_generator_version') or 'unknown'}, "
            f"CLI {compatibility.get('cli_version')}; fingerprint policy "
            f"{compatibility.get('fingerprint_policy_version')})"
        )
        if compatibility.get("active_gates_schemas"):
            schemas = ", ".join(
                f"schema {key}: {value}"
                for key, value in compatibility["active_gates_schemas"].items()
            )
            print(f"    active gates: {schemas}")
        if compatibility.get("archive_policy_versions"):
            policies = ", ".join(
                f"policy {key}: {value}"
                for key, value in compatibility["archive_policy_versions"].items()
            )
            print(f"    archived manifests: {policies}")
        if compatibility.get("legacy_reviews_without_findings"):
            print(
                "    legacy review records without findings fields: "
                f"{compatibility['legacy_reviews_without_findings']} (still readable; no migration needed)"
            )
        for action in compatibility.get("recommended_actions") or []:
            print(f"    [ACTION] {action}")
        for note in compatibility.get("notes") or []:
            print(f"    [INFO] {note}")
    for error in result["errors"]:
        print(f"  [ERROR] {error}")
    for warning in result["warnings"]:
        print(f"  [WARN] {warning}")
    if not result["errors"] and not result["warnings"]:
        print("  No integrity problems found.")
    return 0 if result["ok"] else 1


def _cmd_retrack(args: argparse.Namespace) -> int:
    service = _load(args)
    report = service.retrack_change(args.change_id, track=args.track, reason=args.reason)
    if args.json:
        _emit_json(report.to_dict())
        return 0
    print(f"Retracked {report.id} to [{report.track}]; phase={report.phase}")
    if report.next_steps:
        print("Next:")
        _print_steps(report.next_steps, limit=6)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spechelix",
        description="SpecHelix - repo-native, evidence-gated Spec-Driven Development.",
    )
    parser.add_argument("--version", action="version", version=f"SpecHelix {__version__}")
    parser.add_argument(
        "-C",
        "--root",
        help="Repository root (default: current directory, or nearest initialized parent for project commands).",
    )
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="Emit fingerprint diagnostics as one JSON line on stderr (off by default).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Initialize SpecHelix in a repository (or refresh generated adapters with --force).")
    p.add_argument("--project", help="Project name (default: directory name).")
    p.add_argument("--track", choices=TRACKS, help="Default track for new changes (default: standard).")
    p.add_argument("--agent", choices=("generic", "claude", "codex", "cursor", "all"), default="generic", help="Thin agent skill adapter(s) to install.")
    p.add_argument("--force", action="store_true", help="Refresh generated skill/AGENTS block without touching specs, changes, or the constitution.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_init)

    p = sub.add_parser("new", help="Create a new change with track-appropriate templates.")
    p.add_argument("change_id", help="Lowercase kebab-case change id, e.g. add-login.")
    p.add_argument("--title", required=True, help="Human-readable outcome title.")
    p.add_argument("--track", choices=TRACKS, help="light, standard, or deep (default: project default).")
    p.add_argument("--capability", action="append", help="Capability affected; repeat for multiple (default: core).")
    p.add_argument("--author", help="Author label (default: git user.name or OS user).")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_new)

    p = sub.add_parser("status", help="Show project capabilities, active changes, and archive count.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_status)

    p = sub.add_parser("next", help="Show deterministic next steps for one or all active changes.")
    p.add_argument("change_id", nargs="?", help="Active change id (default: all active changes).")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_next)

    p = sub.add_parser("check", help="Validate specs, traceability, gates, evidence freshness, and reviews.")
    p.add_argument("change_id", nargs="?", help="Active change id (default: all active changes).")
    p.add_argument("--strict", action="store_true", help="Treat warnings as failures too.")
    p.add_argument(
        "--fingerprint-mode",
        choices=("strict", "fast"),
        default=None,
        help="Full content verification. The fast request reports a strict fallback (USN can miss mapped writes).",
    )
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_check)

    p = sub.add_parser("prove", help="Run configured verification commands and record fingerprinted evidence.")
    p.add_argument("change_id", help="Active change id.")
    p.add_argument("--gate", action="append", metavar="ID", help="Gate id to run; repeat for multiple. Omit --gate (or pass --all) to run every gate.")
    p.add_argument("--all", action="store_true", help="Run every configured gate (the default when --gate is omitted).")
    p.add_argument("--timeout", type=int, metavar="SECONDS", help="Override timeout for this invocation (1-3600).")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_prove)

    p = sub.add_parser("review", help="Record a fresh independent review by someone other than the author.")
    p.add_argument("change_id", help="Active change id.")
    p.add_argument("--reviewer", required=True, help="Reviewer name (must differ from the change author).")
    p.add_argument("--mode", choices=("independent", "adversarial"), required=True, help="Review strength required by the track.")
    p.add_argument("--verdict", choices=("pass", "changes-requested"), required=True, help="Reviewer verdict.")
    p.add_argument("--notes", required=True, help="What was checked, findings, and residual risks.")
    p.add_argument("--finding", action="append", metavar="ID:SEVERITY:SUMMARY", help="Raise a structured finding, e.g. F1:blocker:AC-001.1 is not verified. Repeatable; severity is blocker, major, or minor.")
    p.add_argument("--resolve", action="append", metavar="ID", help="Resolve an existing finding by its original reviewer, after rework and fresh proof. Repeatable.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_review)

    p = sub.add_parser("task", help="Mark a task done (default) or reopen it with --undone.")
    p.add_argument("change_id", help="Active change id.")
    p.add_argument("task_id", help="Task id such as T001.")
    p.add_argument("--undone", action="store_true", help="Reopen the task instead of marking it done.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_task)

    p = sub.add_parser("trace", help="Show requirement -> acceptance -> tasks -> gates -> evidence.")
    p.add_argument("change_id", help="Active change id.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_trace)

    p = sub.add_parser("archive", help="Re-check, merge deltas atomically, and archive a verified change.")
    p.add_argument("change_id", help="Active change id.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_archive)

    p = sub.add_parser("rebase", help="Explicitly accept the current canonical baseline after concurrent spec changes.")
    p.add_argument("change_id", help="Active change id.")
    p.add_argument("--reason", required=True, help="Why the delta is still valid against the new canonical spec.")
    p.add_argument("--accept-overlap", action="append", metavar="REQ_ID", help="Explicitly accept a reviewed requirement overlap (repeat for each reported id). Required when another change modified a requirement this delta also edits/removes.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_rebase)

    p = sub.add_parser("retrack", help="Raise a change's track (light -> standard -> deep); tracks can never be lowered.")
    p.add_argument("change_id", help="Active change id.")
    p.add_argument("--track", choices=TRACKS, required=True, help="Target track; must be higher than the current track.")
    p.add_argument("--reason", required=True, help="Why the stronger track is required (at most 500 characters).")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_retrack)

    p = sub.add_parser("doctor", help="Check workspace, canonical specs, archive integrity, and adapters.")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    p.set_defaults(func=_cmd_doctor)

    return parser


def _run_command(args: argparse.Namespace) -> int:
    try:
        return int(args.func(args))
    except HelixError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


def _emit_diagnostics(diagnostics: Any) -> None:
    payload = {"fingerprint_diagnostics": diagnostics.to_dict()}
    print(json.dumps(payload, ensure_ascii=True, sort_keys=True), file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(ValueError, OSError):
                reconfigure(errors="replace")
    parser = build_parser()
    raw = list(argv) if argv is not None else sys.argv[1:]
    # argparse mutates this namespace while parsing. On a parse error it
    # contains exactly the global options argparse had accepted before the
    # error (e.g. diagnostics=True), so no second argv parser is needed.
    parsed_namespace = argparse.Namespace()
    try:
        args = parser.parse_args(raw, namespace=parsed_namespace)
    except SystemExit as exc:
        # Only a real error exit (not --help/--version) can precede a
        # diagnostics line, and only when argparse had accepted the option.
        if getattr(exc, "code", None) not in (0, None) and getattr(
            parsed_namespace, "diagnostics", False
        ):
            with fingerprint_diagnostics() as diagnostics:
                _emit_diagnostics(diagnostics)
        raise
    if not getattr(args, "diagnostics", False):
        return _run_command(args)
    with fingerprint_diagnostics() as diagnostics:
        code = _run_command(args)
    _emit_diagnostics(diagnostics)
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
