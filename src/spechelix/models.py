"""Typed domain objects shared by the engine and the CLI.

The on-disk formats are deliberately JSON plus Markdown. These dataclasses are
the in-memory contract; serialization helpers live next to the objects that own
the format so there is no second schema to keep in sync.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .specs import CanonicalSpec, DeltaSpec, Requirement

TRACKS: tuple[str, ...] = ("light", "standard", "deep")
REVIEW_MODES: tuple[str, ...] = ("independent", "adversarial")
VERDICTS: tuple[str, ...] = ("pass", "changes-requested")
GATES_SCHEMA_VERSION = 2
RESULT_SCHEMA_VERSION = 1
REPORT_FORMATS: tuple[str, ...] = ("junit-xml", "spechelix-json")
MAX_ACTIVE_TASKS = 500
MAX_GATES = 100
DEFAULT_TIMEOUT_SECONDS = 300


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    message: str
    severity: str = "error"
    hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "severity": self.severity,
        }
        if self.hint:
            result["hint"] = self.hint
        return result


@dataclass(frozen=True, slots=True)
class ChangeManifest:
    """Durable metadata for one active change."""

    id: str
    title: str
    track: str
    author: str
    created_at: str
    baseline: dict[str, str | None] = field(default_factory=dict)
    history: tuple[dict[str, Any], ...] = ()
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "title": self.title,
            "track": self.track,
            "author": self.author,
            "created_at": self.created_at,
            "baseline": dict(sorted(self.baseline.items())),
            "history": list(self.history),
        }


@dataclass(frozen=True, slots=True)
class Task:
    id: str
    description: str
    requirements: tuple[str, ...]
    done: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "requirements": list(self.requirements),
            "done": self.done,
        }


@dataclass(frozen=True, slots=True)
class Gate:
    id: str
    command: str
    acceptance: tuple[str, ...]
    description: str = ""
    timeout: int = DEFAULT_TIMEOUT_SECONDS
    report_format: str = "spechelix-json"
    report_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "command": self.command,
            "acceptance": list(self.acceptance),
            "description": self.description,
            "timeout": self.timeout,
            "report": {"format": self.report_format, "path": self.report_path},
        }


@dataclass(frozen=True, slots=True)
class GateStatus:
    """Derived status of one configured gate against current evidence."""

    id: str
    state: str  # passed | failed | missing | stale | invalid
    required: tuple[str, ...] = ()
    recorded_at: str | None = None
    exit_code: int | None = None
    evidence_path: str | None = None
    detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.state == "passed"

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.id,
            "state": self.state,
            "required_acceptance": list(self.required),
            "ok": self.ok,
        }
        if self.recorded_at is not None:
            result["recorded_at"] = self.recorded_at
        if self.exit_code is not None:
            result["exit_code"] = self.exit_code
        if self.evidence_path is not None:
            result["evidence_path"] = self.evidence_path
        if self.detail:
            result["detail"] = self.detail
        return result


@dataclass(frozen=True, slots=True)
class ReviewStatus:
    reviewer: str
    mode: str
    verdict: str
    recorded_at: str
    fresh: bool
    evidence_path: str | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "reviewer": self.reviewer,
            "mode": self.mode,
            "verdict": self.verdict,
            "recorded_at": self.recorded_at,
            "fresh": self.fresh,
            "evidence_path": self.evidence_path,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class ParsedChange:
    """Pure parsed view of a change directory before policy evaluation."""

    manifest: ChangeManifest | None
    proposal_text: str | None
    design_text: str | None
    tasks_text: str | None
    tasks: tuple[Task, ...]
    deltas: dict[str, DeltaSpec]
    canonical: dict[str, CanonicalSpec | None]
    gates: tuple[Gate, ...]
    issues: tuple[Issue, ...] = ()


@dataclass(slots=True)
class ChangeReport:
    """Evaluated status for one change. This is the CLI's JSON contract."""

    id: str
    title: str
    track: str
    author: str
    phase: str
    canonical_ready: bool = False
    requirements: tuple[Requirement, ...] = ()
    deltas: dict[str, DeltaSpec] = field(default_factory=dict)
    tasks: tuple[Task, ...] = ()
    gates: tuple[Gate, ...] = ()
    gate_statuses: tuple[GateStatus, ...] = ()
    coverage: dict[str, str] = field(default_factory=dict)
    reviews: tuple[ReviewStatus, ...] = ()
    findings: tuple[dict[str, Any], ...] = ()
    issues: list[Issue] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    baseline_stale: bool = False
    can_archive: bool = False
    acceptance_total: int = 0
    acceptance_covered: int = 0
    fingerprint: dict[str, Any] | None = None

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def verified(self) -> bool:
        return self.canonical_ready and not self.errors and self.can_archive

    def tasks_done(self) -> int:
        return sum(1 for task in self.tasks if task.done)

    def gates_passed(self) -> int:
        return sum(1 for status in self.gate_statuses if status.ok)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "id": self.id,
            "title": self.title,
            "track": self.track,
            "author": self.author,
            "phase": self.phase,
            "verified": self.verified,
            "can_archive": self.can_archive,
            "baseline_stale": self.baseline_stale,
            "tasks": {"done": self.tasks_done(), "total": len(self.tasks)},
            "gates": {"passed": self.gates_passed(), "total": len(self.gate_statuses)},
            "acceptance": {
                "covered": self.acceptance_covered,
                "total": self.acceptance_total,
                "by_criterion": [
                    {"id": ac, "state": self.coverage.get(ac, "uncovered")}
                    for ac in sorted(self.coverage)
                ],
            },
            "issues": [issue.to_dict() for issue in self.issues],
            "next_steps": list(self.next_steps),
            "gate_statuses": [status.to_dict() for status in self.gate_statuses],
            "reviews": [review.to_dict() for review in self.reviews],
            "findings": [dict(finding) for finding in self.findings],
            "requirements": [
                {
                    "id": req.id,
                    "title": req.title,
                    "acceptance": [a.id for a in req.acceptance],
                }
                for req in self.requirements
            ],
            "task_list": [task.to_dict() for task in self.tasks],
        }
        if self.fingerprint is not None:
            payload["fingerprint"] = dict(self.fingerprint)
        return payload
