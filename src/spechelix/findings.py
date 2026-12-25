"""Structured review findings that remain open across fingerprints.

A reviewer can raise findings in a review record. Only the original reviewer
(compared after trim + casefold) may resolve a finding, and only in a later
review recorded against a different fingerprint. Blocker/major findings block
completion until resolved; minor findings are warnings. Reviewer identity is
still a local attribution string, not authentication.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .models import REVIEW_MODES, VERDICTS

SEVERITIES: tuple[str, ...] = ("blocker", "major", "minor")
BLOCKING_SEVERITIES: tuple[str, ...] = ("blocker", "major")
FINDING_ID_RE = re.compile(r"^F\d{1,4}$")


@dataclass(frozen=True, slots=True)
class Finding:
    id: str
    severity: str
    summary: str
    raised_by: str
    raised_mode: str
    raised_at: str
    raised_in_fingerprint: str
    resolved_by: str | None = None
    resolved_at: str | None = None
    resolved_in_fingerprint: str | None = None

    @property
    def status(self) -> str:
        return "resolved" if self.resolved_by is not None else "open"

    @property
    def blocking(self) -> bool:
        return self.status == "open" and self.severity in BLOCKING_SEVERITIES

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "severity": self.severity,
            "summary": self.summary,
            "status": self.status,
            "blocking": self.blocking,
            "raised_by": self.raised_by,
            "raised_mode": self.raised_mode,
            "raised_at": self.raised_at,
            "raised_in_fingerprint": self.raised_in_fingerprint,
            "resolved_by": self.resolved_by,
            "resolved_at": self.resolved_at,
            "resolved_in_fingerprint": self.resolved_in_fingerprint,
        }


def validate_finding_input(raw: Any) -> tuple[dict[str, str] | None, str | None]:
    """Validate one finding object (from CLI or a hand-written review record)."""

    if not isinstance(raw, dict):
        return None, "finding must be an object"
    unknown = sorted(set(raw) - {"id", "severity", "summary"})
    missing = sorted({"id", "severity", "summary"} - set(raw))
    if missing or unknown:
        parts = []
        if missing:
            parts.append("missing field(s): " + ", ".join(missing))
        if unknown:
            parts.append("unexpected field(s): " + ", ".join(unknown))
        return None, "; ".join(parts)
    finding_id = raw.get("id")
    if not isinstance(finding_id, str) or not FINDING_ID_RE.match(finding_id.strip().upper()):
        return None, "finding id must match F<number>, for example F1"
    severity = raw.get("severity")
    if not isinstance(severity, str) or severity.strip().lower() not in SEVERITIES:
        return None, f"finding severity must be one of: {', '.join(SEVERITIES)}"
    summary = raw.get("summary")
    if not isinstance(summary, str):
        return None, "finding summary must be a string"
    clean_summary = " ".join(summary.split())
    if not clean_summary:
        return None, "finding summary must be non-empty"
    if len(clean_summary) > 1000:
        return None, "finding summary is too long (limit 1000 characters)"
    return {
        "id": finding_id.strip().upper(),
        "severity": severity.strip().lower(),
        "summary": clean_summary,
    }, None


def _normalize_id_list(raw_list: Any) -> tuple[list[str], str | None]:
    if raw_list is None:
        return [], None
    if not isinstance(raw_list, list):
        return [], "findings/resolves must be a list"
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_list:
        if not isinstance(item, str) or not FINDING_ID_RE.match(item.strip().upper()):
            return [], f"finding id must match F<number>, got {item!r}"
        clean = item.strip().upper()
        if clean in seen:
            return [], f"duplicate finding id {clean} in the same review"
        seen.add(clean)
        result.append(clean)
    return result, None


def normalize_new_findings(raw_list: Any) -> tuple[list[dict[str, str]], str | None]:
    if raw_list is None:
        return [], None
    if not isinstance(raw_list, list):
        return [], "findings must be a list"
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in raw_list:
        normalized, error = validate_finding_input(raw)
        if error or normalized is None:
            return [], error or "invalid finding"
        if normalized["id"] in seen:
            return [], f"duplicate finding id {normalized['id']} in the same review"
        seen.add(normalized["id"])
        result.append(normalized)
    return result, None


def normalize_resolves(raw_list: Any) -> tuple[list[str], str | None]:
    return _normalize_id_list(raw_list)


def review_record_shape_valid(raw: Any, change_id: str) -> tuple[bool, str]:
    """Shape check shared by review loading and evaluation."""

    if not isinstance(raw, dict):
        return False, "not an object"
    if raw.get("schema_version") != SCHEMA_VERSION:
        return False, "unsupported schema_version"
    if raw.get("change_id") != change_id:
        return False, "change_id mismatch"
    for field in ("reviewer", "mode", "verdict", "recorded_at", "fingerprint"):
        if not isinstance(raw.get(field), str) or not raw[field].strip():
            return False, f"missing or invalid {field}"
    if raw["mode"] not in REVIEW_MODES:
        return False, "unknown review mode"
    if raw["verdict"] not in VERDICTS:
        return False, "unknown verdict"
    if not isinstance(raw.get("notes", ""), str):
        return False, "notes must be a string"
    return True, ""


def load_review_records(
    review_dir: Path, change_id: str
) -> tuple[list[dict[str, Any]], list[str]]:
    """Load shape-valid review records sorted by recorded_at, plus file issues."""

    records: list[dict[str, Any]] = []
    issues: list[str] = []
    if not review_dir.is_dir():
        return records, issues
    for path in sorted(file for file in review_dir.glob("*.json") if file.is_file()):
        try:
            raw: Any = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            issues.append(f"Review record {path.name} cannot be parsed: {exc}")
            continue
        valid, problem = review_record_shape_valid(raw, change_id)
        if not valid:
            issues.append(f"Review record {path.name} is invalid: {problem}")
            continue
        records.append(raw)
    records.sort(key=lambda item: (item["recorded_at"], item["reviewer"].strip().casefold(), item["fingerprint"]))
    return records, issues


def fold_finding_records(records: list[dict[str, Any]]) -> tuple[dict[str, Finding], list[str]]:
    """Fold ordered review records into the current finding state.

    ``records`` must already be shape-valid and sorted chronologically. The
    function never mutates its inputs and reports all inconsistencies instead of
    guessing. A resolution must target a finding raised by an *earlier* record,
    by the same normalized reviewer, on a different (later) fingerprint.
    """

    findings: dict[str, Finding] = {}
    issues: list[str] = []
    for record in records:
        reviewer = str(record.get("reviewer", "")).strip()
        reviewer_key = reviewer.casefold()
        recorded_at = str(record.get("recorded_at", ""))
        fingerprint = str(record.get("fingerprint", ""))
        mode = str(record.get("mode", ""))

        raw_resolves = record.get("resolves", [])
        if raw_resolves is None:
            raw_resolves = []
        if not isinstance(raw_resolves, list):
            issues.append(f"review by {reviewer} at {recorded_at}: resolves must be a list")
            raw_resolves = []
        for raw_id in raw_resolves:
            if not isinstance(raw_id, str) or not FINDING_ID_RE.match(raw_id.strip().upper()):
                issues.append(f"review by {reviewer} at {recorded_at}: invalid resolves entry {raw_id!r}")
                continue
            finding_id = raw_id.strip().upper()
            target = findings.get(finding_id)
            if target is None:
                issues.append(
                    f"review by {reviewer} at {recorded_at}: cannot resolve unknown finding {finding_id}"
                )
                continue
            if target.resolved_by is not None:
                issues.append(
                    f"finding {finding_id} was already resolved by {target.resolved_by} at {target.resolved_at}"
                )
                continue
            if reviewer_key != target.raised_by.strip().casefold():
                issues.append(
                    f"finding {finding_id} can only be resolved by its original reviewer ({target.raised_by}), not {reviewer}"
                )
                continue
            if fingerprint == target.raised_in_fingerprint:
                issues.append(
                    f"finding {finding_id} cannot be resolved on the same fingerprint where it was raised; "
                    "record the resolution after rework and fresh proof on changed inputs"
                )
                continue
            findings[finding_id] = replace(
                target,
                resolved_by=reviewer,
                resolved_at=recorded_at,
                resolved_in_fingerprint=fingerprint,
            )

        raw_findings = record.get("findings", [])
        if raw_findings is None:
            raw_findings = []
        if not isinstance(raw_findings, list):
            issues.append(f"review by {reviewer} at {recorded_at}: findings must be a list")
            raw_findings = []
        for raw in raw_findings:
            normalized, error = validate_finding_input(raw)
            if error or normalized is None:
                issues.append(f"review by {reviewer} at {recorded_at}: invalid finding: {error}")
                continue
            finding_id = normalized["id"]
            if finding_id in findings:
                issues.append(
                    f"duplicate finding id {finding_id} raised again by {reviewer} at {recorded_at}"
                )
                continue
            findings[finding_id] = Finding(
                id=finding_id,
                severity=normalized["severity"],
                summary=normalized["summary"],
                raised_by=reviewer,
                raised_mode=mode,
                raised_at=recorded_at,
                raised_in_fingerprint=fingerprint,
            )
    return findings, issues
