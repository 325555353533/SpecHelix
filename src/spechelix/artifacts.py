"""Parsers for human-authored Markdown sections, tasks, and gate definitions."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from .errors import HelixError
from .models import (
    DEFAULT_TIMEOUT_SECONDS,
    GATES_SCHEMA_VERSION,
    MAX_ACTIVE_TASKS,
    MAX_GATES,
    REPORT_FORMATS,
    Gate,
    Task,
)
from .util import GATE_ID_RE, TASK_ID_RE, iter_visible_line_parts, strip_html_comments

_TASK_LINE = re.compile(
    r"^- \[(?P<mark>[ xX])\]\s+(?P<id>T\d{2,})\s+"
    r"\[(?P<refs>[A-Z][A-Z0-9]*-\d+(?:\s*,\s*[A-Z][A-Z0-9]*-\d+)*)\]\s+"
    r"(?P<desc>.+?)\s*$"
)
_H2 = re.compile(r"^##\s+(.+?)\s*$")
_REQ_ID = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")


def normalize_heading(value: str) -> str:
    return " ".join(value.strip().lower().split())


def extract_h2_sections(text: str) -> dict[str, str]:
    """Return lowercase level-2 headings mapped to their bodies.

    Headings inside fenced code blocks are ignored. If a heading appears more
    than once, bodies are concatenated so validation never silently drops one.
    """

    sections: dict[str, list[str]] = {}
    current: str | None = None
    fence: str | None = None
    for raw in strip_html_comments(text):
        stripped = raw.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            marker = stripped[:3]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
        if fence is None:
            match = _H2.match(raw)
            if match:
                current = normalize_heading(match.group(1))
                sections.setdefault(current, [])
                continue
        if current is not None:
            sections[current].append(raw)
    return {key: "\n".join(lines).strip() for key, lines in sections.items()}


def parse_tasks(text: str) -> tuple[list[Task], list[str]]:
    """Parse checkbox tasks of the form ``- [ ] T001 [FR-001] Description``."""

    tasks: list[Task] = []
    issues: list[str] = []
    seen: set[str] = set()

    for line_no, raw in enumerate(strip_html_comments(text), start=1):
        stripped = raw.strip()
        if not stripped.startswith("- ["):
            continue
        match = _TASK_LINE.match(stripped)
        if not match:
            issues.append(
                f"line {line_no}: malformed task; expected '- [ ] T001 [FR-001] Description': {stripped}"
            )
            continue
        task_id = match.group("id")
        if task_id in seen:
            issues.append(f"line {line_no}: duplicate task id {task_id}")
            continue
        if len(tasks) >= MAX_ACTIVE_TASKS:
            issues.append(f"line {line_no}: too many tasks (limit {MAX_ACTIVE_TASKS})")
            break
        seen.add(task_id)
        refs: list[str] = []
        for ref in match.group("refs").split(","):
            ref = ref.strip()
            if ref and ref not in refs:
                refs.append(ref)
        tasks.append(
            Task(
                id=task_id,
                description=match.group("desc").strip(),
                requirements=tuple(refs),
                done=match.group("mark").lower() == "x",
            )
        )
    return tasks, issues


def set_task_checkbox(text: str, task_id: str, done: bool) -> str:
    """Update exactly one task checkbox while preserving the rest of the file."""

    if not TASK_ID_RE.match(task_id):
        raise HelixError(f"Invalid task id: {task_id}")
    matches: list[tuple[int, int]] = []
    for index, parts in enumerate(iter_visible_line_parts(text)):
        visible = "".join(part for _, part in parts)
        match = _TASK_LINE.match(visible.strip())
        if not match or match.group("id") != task_id:
            continue
        # Map the parsed mark back to the source, skipping brackets in comments.
        column = len(visible) - len(visible.lstrip()) + match.start("mark")
        for start, part in parts:
            if column < len(part):
                matches.append((index, start + column))
                break
            column -= len(part)
    if len(matches) != 1:
        raise HelixError(
            f"Task {task_id} must appear exactly once in tasks.md (found {len(matches)})."
        )
    lines = text.splitlines(keepends=True)
    index, column = matches[0]
    raw = lines[index]
    mark = "x" if done else " "
    lines[index] = raw[:column] + mark + raw[column + 1:]
    return "".join(lines)


def parse_gates_document(data: Any) -> tuple[list[Gate], list[str]]:
    """Validate and parse ``gates.json`` content."""

    issues: list[str] = []
    if not isinstance(data, dict):
        return [], ["gates.json must be a JSON object."]
    allowed_top = {"schema_version", "gates"}
    for key in data:
        if key not in allowed_top:
            issues.append(f"gates.json: unknown top-level field '{key}'.")
    if data.get("schema_version") != GATES_SCHEMA_VERSION:
        issues.append(
            f"gates.json: schema_version must be {GATES_SCHEMA_VERSION}. "
            "Schema 1 exit-code-only gates are not accepted: every gate needs a structured report."
        )
    raw_gates = data.get("gates")
    if not isinstance(raw_gates, list):
        issues.append("gates.json: 'gates' must be a list.")
        return [], issues
    if len(raw_gates) > MAX_GATES:
        issues.append(f"gates.json: too many gates (limit {MAX_GATES}).")
        return [], issues

    gates: list[Gate] = []
    seen: set[str] = set()
    allowed_gate = {"id", "command", "acceptance", "description", "timeout", "report"}
    for index, raw in enumerate(raw_gates):
        label = f"gates.json: gates[{index}]"
        issue_count_before = len(issues)
        if not isinstance(raw, dict):
            issues.append(f"{label} must be an object.")
            continue
        for key in raw:
            if key not in allowed_gate:
                issues.append(f"{label}: unknown field '{key}'.")
        gate_id = raw.get("id")
        if not isinstance(gate_id, str) or not GATE_ID_RE.match(gate_id) or ".." in gate_id:
            issues.append(f"{label}: id must match [A-Za-z][A-Za-z0-9_.-]{{0,63}}.")
            continue
        label = f"gates.json: gate '{gate_id}'"
        if gate_id in seen:
            issues.append(f"{label}: duplicate gate id.")
            continue
        seen.add(gate_id)

        command = raw.get("command")
        if not isinstance(command, str) or not command.strip():
            issues.append(f"{label}: command must be a non-empty string.")
            continue
        command = command.strip()

        raw_acceptance = raw.get("acceptance")
        if not isinstance(raw_acceptance, list) or not raw_acceptance:
            issues.append(f"{label}: acceptance must be a non-empty list of acceptance ids.")
            continue
        acceptance: list[str] = []
        for item in raw_acceptance:
            if not isinstance(item, str) or not item.strip():
                issues.append(f"{label}: acceptance entries must be non-empty strings.")
                continue
            item = item.strip()
            if item in acceptance:
                issues.append(f"{label}: duplicate acceptance id '{item}'.")
                continue
            acceptance.append(item)
        if not acceptance:
            continue

        description = raw.get("description", "")
        if not isinstance(description, str):
            issues.append(f"{label}: description must be a string.")
            description = ""
        timeout = raw.get("timeout", DEFAULT_TIMEOUT_SECONDS)
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1 or timeout > 3600:
            issues.append(f"{label}: timeout must be an integer between 1 and 3600 seconds.")
            timeout = DEFAULT_TIMEOUT_SECONDS

        report_format = ""
        report_path = ""
        raw_report = raw.get("report")
        if not isinstance(raw_report, dict):
            issues.append(
                f"{label}: report is required; specify an object with format and path "
                f"(supported formats: {', '.join(REPORT_FORMATS)})."
            )
        else:
            for key in raw_report:
                if key not in {"format", "path"}:
                    issues.append(f"{label}: unknown report field '{key}'.")
            candidate_format = raw_report.get("format")
            if not isinstance(candidate_format, str) or candidate_format not in REPORT_FORMATS:
                issues.append(
                    f"{label}: report.format must be one of: {', '.join(REPORT_FORMATS)}."
                )
            else:
                report_format = candidate_format
            candidate_path = raw_report.get("path")
            if not isinstance(candidate_path, str) or not candidate_path.strip():
                issues.append(f"{label}: report.path must be a non-empty string.")
            else:
                parsed_path = PurePosixPath(candidate_path)
                if (
                    "\\" in candidate_path
                    or candidate_path != candidate_path.strip()
                    or parsed_path.is_absolute()
                    or ".." in parsed_path.parts
                    or len(parsed_path.parts) < 2
                    or parsed_path.parts[0] != "evidence"
                ):
                    issues.append(
                        f"{label}: report.path must be a relative POSIX path under "
                        "'evidence/' inside the change directory (for example evidence/reports/tests.xml)."
                    )
                else:
                    report_path = parsed_path.as_posix()
        if len(issues) > issue_count_before:
            # Never return a gate that has schema or validation problems: callers
            # must not execute a partially-valid command.
            continue
        gates.append(
            Gate(
                id=gate_id,
                command=command,
                acceptance=tuple(acceptance),
                description=description.strip(),
                timeout=timeout,
                report_format=report_format,
                report_path=report_path,
            )
        )
    return gates, issues


def suggestion_for_task(task_id: str) -> str:
    """Return a tiny reminder used in CLI output (kept here for reuse)."""

    return f"spechelix task <change> {task_id}"
