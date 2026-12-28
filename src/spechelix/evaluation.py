"""Deterministic evaluation of one change: structure, traceability, proof, review.

No network, LLM, or third-party dependency is involved. The result is a
``ChangeReport`` that both the CLI and tests consume through a single contract.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import SCHEMA_VERSION
from .artifacts import extract_h2_sections, parse_gates_document, parse_tasks
from .errors import HelixError
from .findings import (
    fold_finding_records,
    review_record_shape_valid,
)
from .fingerprint import Fingerprint, bind_change, compute_fingerprint
from .fingerprint_service import FingerprintService
from .models import (
    ChangeReport,
    Gate,
    GateStatus,
    Issue,
    ReviewStatus,
)
from .policy import SECTION_TITLES, TRACK_POLICY, validate_track_history
from .reporting import result_is_green, validate_report_bytes
from .specs import (
    CanonicalSpec,
    DeltaSpec,
    Requirement,
    merge_delta,
    parse_canonical,
    parse_delta,
)
from .util import read_text, sha256_file, validate_capability
from .workspace import Workspace

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .snapshot import ReadScope

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_GIVEN_RE = re.compile(r"\bgiven\b", re.I)
_WHEN_RE = re.compile(r"\bwhen\b", re.I)
_THEN_RE = re.compile(r"\bthen\b", re.I)
_NORMATIVE_RE = re.compile(r"\b(?:MUST|SHALL)\b")
_MISSING = object()


def _meaningful(text: str) -> bool:
    return bool(_COMMENT_RE.sub("", text).strip())


def _add(
    issues: list[Issue],
    code: str,
    message: str,
    *,
    hint: str | None = None,
    severity: str = "error",
) -> None:
    issues.append(Issue(code=code, message=message, hint=hint, severity=severity))


class _ManifestChanged(Exception):
    """The active manifest changed between parsing and the fast read."""


def evaluate_change(
    workspace: Workspace,
    change_id: str,
    *,
    scope: ReadScope | None = None,
    fingerprint_service: FingerprintService | None = None,
) -> ChangeReport:
    """Evaluate a single active change and return its derived status."""

    for attempt in range(2):
        try:
            return _evaluate_change_once(
                workspace,
                change_id,
                scope=scope,
                fingerprint_service=fingerprint_service,
            )
        except _ManifestChanged:
            if attempt:
                raise HelixError(
                    "change.json changed while the change was being evaluated; retry the command."
                ) from None
    raise AssertionError("unreachable")  # pragma: no cover


def _evaluate_change_once(
    workspace: Workspace,
    change_id: str,
    *,
    scope: ReadScope | None = None,
    fingerprint_service: FingerprintService | None = None,
) -> ChangeReport:
    cdir = workspace.changes_dir / change_id
    manifest, manifest_issues = workspace.parse_manifest(cdir)
    if manifest is None:
        issues = [Issue(code="invalid-manifest", message=msg) for msg in manifest_issues]
        if not issues:
            issues = [Issue(code="invalid-manifest", message="change.json is missing")]
        return ChangeReport(
            id=change_id,
            title="",
            track="unknown",
            author="",
            phase="draft",
            issues=issues,
            next_steps=["Repair .spechelix/changes/" + change_id + "/change.json: " + issues[0].message],
        )

    track = manifest.track
    policy = TRACK_POLICY[track]
    issues: list[Issue] = []
    spec_ok = True
    plan_ok = True
    baseline_stale = False
    gates_config_ok = True
    fingerprint_payload: dict[str, Any] | None = None
    delta_req_ids: set[str] = set()

    # --------------------------------------------------------- track history
    effective_track, history_problems = validate_track_history(manifest.history)
    for problem in history_problems:
        _add(
            issues,
            "track-history-invalid",
            f"Track history is invalid: {problem}.",
            hint="Restore change.json from version control; only 'spechelix retrack' may raise a track.",
        )
    if effective_track is not None and effective_track != manifest.track:
        _add(
            issues,
            "track-history-mismatch",
            f"Manifest track '{manifest.track}' does not match the effective track '{effective_track}' derived from history.",
            hint=(
                f"Restore the manifest track, or raise it explicitly with: "
                f'spechelix retrack {change_id} --track <higher> --reason "..."'
            ),
        )

    # ------------------------------------------------------------- proposal
    proposal_text = read_text(cdir / "proposal.md")
    if proposal_text is None:
        spec_ok = False
        _add(
            issues,
            "missing-proposal",
            "proposal.md is missing.",
            hint=f"Create proposal.md under .spechelix/changes/{change_id}/ with the required sections.",
        )
    else:
        sections = extract_h2_sections(proposal_text)
        for section in policy.proposal_sections:
            title = SECTION_TITLES.get(section, section.title())
            if section not in sections:
                spec_ok = False
                _add(
                    issues,
                    "missing-proposal-section",
                    f"proposal.md is missing required section '## {title}' for the {track} track.",
                    hint=f"Add a non-empty '## {title}' section to proposal.md.",
                )
            elif not _meaningful(sections[section]):
                spec_ok = False
                _add(
                    issues,
                    "empty-proposal-section",
                    f"proposal.md section '## {title}' has no content.",
                    hint=f"Explain '{title}' in proposal.md, or remove the empty placeholder.",
                )

    # --------------------------------------------------------------- design
    design_text = read_text(cdir / "design.md")
    if policy.design_required:
        if design_text is None:
            plan_ok = False
            _add(
                issues,
                "missing-design",
                f"design.md is required for the {track} track.",
                hint="Create design.md with the required decision, risk, verification, and rollback sections.",
            )
        else:
            design_sections = extract_h2_sections(design_text)
            for section in policy.design_sections:
                title = SECTION_TITLES.get(section, section.title())
                if section not in design_sections:
                    plan_ok = False
                    _add(
                        issues,
                        "missing-design-section",
                        f"design.md is missing required section '## {title}' for the {track} track.",
                        hint=f"Add a non-empty '## {title}' section to design.md.",
                    )
                elif not _meaningful(design_sections[section]):
                    plan_ok = False
                    _add(
                        issues,
                        "empty-design-section",
                        f"design.md section '## {title}' has no content.",
                        hint=f"Fill in '{title}' in design.md; it is required for the {track} track.",
                    )

    # ----------------------------------------------------------------- specs
    deltas: dict[str, DeltaSpec] = {}
    specs_dir = cdir / "specs"
    delta_paths: dict[str, Path] = {}
    if specs_dir.is_dir():
        for entry in sorted(specs_dir.iterdir(), key=lambda p: p.name):
            if entry.name.startswith("."):
                continue
            try:
                validate_capability(entry.name)
            except HelixError as exc:
                spec_ok = False
                _add(issues, "invalid-capability", f"specs/{entry.name}: {exc.message}")
                continue
            if not entry.is_dir():
                spec_ok = False
                _add(
                    issues,
                    "unexpected-delta",
                    f"specs/{entry.name} must be a capability directory containing spec.md.",
                )
                continue
            spec_path = entry / "spec.md"
            if not spec_path.is_file():
                spec_ok = False
                _add(
                    issues,
                    "missing-delta",
                    f"specs/{entry.name}/spec.md is missing.",
                    hint=f"Add a delta spec at specs/{entry.name}/spec.md.",
                )
                continue
            delta_paths[entry.name] = spec_path

    if not delta_paths:
        spec_ok = False
        _add(
            issues,
            "no-delta",
            "This change has no delta spec.",
            hint="Add specs/<capability>/spec.md with at least one ADDED or MODIFIED requirement and acceptance criteria.",
        )

    for cap, path in sorted(delta_paths.items()):
        text = read_text(path, "") or ""
        delta, parse_issues = parse_delta(text, cap)
        deltas[cap] = delta
        for problem in parse_issues:
            spec_ok = False
            _add(
                issues,
                "invalid-delta",
                f"specs/{cap}/spec.md: {problem}",
                hint=f"Fix the delta grammar in specs/{cap}/spec.md (see the SpecHelix skill for exact headings).",
            )
        active = delta.active_requirements()
        if not active:
            spec_ok = False
            _add(
                issues,
                "no-active-requirements",
                f"Delta for '{cap}' must ADD or MODIFY at least one testable requirement.",
                hint=f"Add an ADDED or MODIFIED requirement with an AC to specs/{cap}/spec.md.",
            )
        for requirement in active:
            if not _NORMATIVE_RE.search(requirement.statement):
                spec_ok = False
                _add(
                    issues,
                    "non-normative-requirement",
                    f"{requirement.id} ({cap}) must state a normative MUST or SHALL obligation.",
                    hint=f"Rewrite {requirement.id} in specs/{cap}/spec.md using MUST/SHALL.",
                )
            for acceptance in requirement.acceptance:
                missing = [
                    word
                    for word, pattern in (
                        ("Given", _GIVEN_RE),
                        ("When", _WHEN_RE),
                        ("Then", _THEN_RE),
                    )
                    if not pattern.search(acceptance.body)
                ]
                if missing:
                    spec_ok = False
                    _add(
                        issues,
                        "incomplete-scenario",
                        f"{acceptance.id} ({requirement.id}) is missing scenario keyword(s): {', '.join(missing)}.",
                        hint=f"Write {acceptance.id} as Given/When/Then so it is falsifiable.",
                    )
        for requirement in delta.requirements():
            delta_req_ids.add(requirement.id)

    # IDs must be unambiguous across all delta capabilities in this change.
    req_owner: dict[str, str] = {}
    ac_owner: dict[str, str] = {}
    for cap, delta in deltas.items():
        for requirement in delta.requirements():
            owner = req_owner.setdefault(requirement.id, cap)
            if owner != cap:
                spec_ok = False
                _add(
                    issues,
                    "duplicate-requirement-id",
                    f"Requirement id {requirement.id} appears in both '{owner}' and '{cap}'.",
                    hint="Requirement ids must be unique across capabilities in a change; use another number.",
                )
        for requirement in delta.active_requirements():
            for acceptance in requirement.acceptance:
                owner = ac_owner.setdefault(acceptance.id, cap)
                if owner != cap:
                    spec_ok = False
                    _add(
                        issues,
                        "duplicate-ac-id",
                        f"Acceptance id {acceptance.id} appears in both '{owner}' and '{cap}'.",
                        hint="Acceptance ids must be unique across capabilities in a change.",
                    )

    def check_retained_ids(other_cap: str, requirement: Requirement) -> None:
        """Check delta IDs against a requirement carried over from the baseline."""

        nonlocal spec_ok
        if requirement.id in delta_req_ids:
            spec_ok = False
            _add(
                issues,
                "cross-capability-duplicate",
                f"Requirement id {requirement.id} already exists in canonical capability '{other_cap}'.",
                hint="Requirement ids must be globally unique across the project.",
            )
        for acceptance in requirement.acceptance:
            owner = ac_owner.get(acceptance.id)
            if owner is not None and owner != other_cap:
                spec_ok = False
                _add(
                    issues,
                    "cross-capability-duplicate",
                    f"Acceptance id {acceptance.id} already exists in canonical capability '{other_cap}'.",
                    hint="Acceptance ids must be globally unique across the project.",
                )

    # --------------------------------------------------- canonical & baseline
    if fingerprint_service is not None:
        # A research mirror (or a service for another tree) must never be an
        # authority for evidence, even if it reports itself as trusted.
        if (
            type(fingerprint_service) is not FingerprintService
            or fingerprint_service.root != workspace.root.resolve()
        ):
            raise HelixError("Expected a strict fingerprint service for this workspace.")
        fingerprint_result = fingerprint_service.compute(cdir, manifest, mode="fast")
        if fingerprint_result.effective_mode != "strict" or fingerprint_result.hit_source is not None:
            raise HelixError("Unverified cached fingerprints cannot determine evidence freshness.")
        if fingerprint_result.manifest_changed or fingerprint_result.binding_changed:
            raise _ManifestChanged
        current_fp = fingerprint_result.fingerprint
        fingerprint_payload = fingerprint_result.to_dict()
    elif scope is None:
        current_fp = compute_fingerprint(workspace.root, cdir, manifest)
    else:
        current_fp = bind_change(scope.source_once(), cdir, manifest)
    for cap, delta in sorted(deltas.items()):
        canonical_path = workspace.canonical_path(cap)
        existing: CanonicalSpec | None = None
        canonical_bad = False
        if canonical_path.is_file():
            try:
                canonical_text = canonical_path.read_text(encoding="utf-8")
            except OSError as exc:
                spec_ok = False
                canonical_bad = True
                _add(issues, "invalid-canonical", f"specs/{cap}/spec.md cannot be read: {exc}")
                canonical_text = ""
            if not canonical_bad:
                existing, canonical_issues = parse_canonical(canonical_text, cap)
                for problem in canonical_issues:
                    spec_ok = False
                    canonical_bad = True
                    _add(
                        issues,
                        "invalid-canonical",
                        f"Canonical specs/{cap}/spec.md is invalid: {problem}",
                    )
        current_sha = sha256_file(canonical_path) if canonical_path.is_file() else None
        expected = manifest.baseline.get(cap, _MISSING)
        if expected is _MISSING or expected != current_sha:
            baseline_stale = True
            _add(
                issues,
                "baseline-stale",
                f"Canonical baseline for '{cap}' changed since this change was created.",
                hint=f'Review the overlap with canonical specs, then run: spechelix rebase {change_id} --reason "why it is still valid"',
            )
        else:
            snapshot_path = cdir / "baseline" / f"{cap}.md"
            snapshot_sha = sha256_file(snapshot_path) if snapshot_path.is_file() else None
            snapshot_ok = (expected is None and snapshot_sha is None) or (
                isinstance(expected, str) and snapshot_sha == expected
            )
            if not snapshot_ok:
                _add(
                    issues,
                    "baseline-snapshot-invalid",
                    f"Baseline snapshot for '{cap}' is missing or does not match the accepted baseline hash.",
                    hint=f'Restore the snapshot from version control, or refresh it explicitly with: spechelix rebase {change_id} --reason "refresh baseline snapshot"',
                )
        if not canonical_bad:
            if track == "light":
                retrack_hint = (
                    f'Run: spechelix retrack {change_id} --track standard --reason "..." '
                    "then re-prove and obtain an independent review."
                )
                if cap in workspace.sensitive_capabilities:
                    _add(
                        issues,
                        "track-too-low",
                        f"Capability '{cap}' is declared sensitive in project config; the light track is not allowed.",
                        hint=retrack_hint,
                    )
                if delta.removed:
                    _add(
                        issues,
                        "track-too-low",
                        f"Light track cannot REMOVE existing requirement(s) in '{cap}': "
                        f"{', '.join(req.id for req in delta.removed)}.",
                        hint=retrack_hint,
                    )
                for modified in delta.modified:
                    _add(
                        issues,
                        "track-too-low",
                        f"Light track cannot MODIFY existing requirement {modified.id} in '{cap}'. "
                        "Only ADDED requirements may use light: identical acceptance criteria do not prove "
                        "that changed requirement wording preserves the normative meaning. Retrack to "
                        "standard or deep and obtain independent review.",
                        hint=retrack_hint,
                    )
            merged, merge_issues = merge_delta(existing, delta)
            for problem in merge_issues:
                spec_ok = False
                _add(issues, "delta-conflict", problem)
            if merged is not None:
                seen_acs: set[str] = set()
                changed_ids = set(delta.requirement_ids())
                for requirement in merged.requirements:
                    # Other deltas can collide with untouched rows even when
                    # this capability also has a delta. Replaced rows no longer
                    # own their previous ACs, so check the merged view.
                    if len(deltas) > 1 and requirement.id not in changed_ids:
                        check_retained_ids(cap, requirement)
                    for acceptance in requirement.acceptance:
                        if acceptance.id in seen_acs:
                            spec_ok = False
                            _add(
                                issues,
                                "duplicate-ac-id",
                                f"Merged capability '{cap}' would contain duplicate acceptance id {acceptance.id}.",
                                hint="Choose an acceptance id that is not already used by this capability.",
                            )
                        seen_acs.add(acceptance.id)

    # Cross-capability ID collisions with canonical specs not touched by this change.
    if delta_req_ids or ac_owner:
        for other_path in workspace.canonical_spec_paths():
            other_cap = other_path.parent.name
            if other_cap in deltas or other_cap.startswith("."):
                continue
            try:
                other_text = other_path.read_text(encoding="utf-8")
            except OSError:
                continue
            other_spec, _other_issues = parse_canonical(other_text, other_cap)
            for requirement in other_spec.requirements:
                check_retained_ids(other_cap, requirement)

    # ---------------------------------------------------------------- tasks
    tasks_text = read_text(cdir / "tasks.md")
    tasks = ()
    if tasks_text is None:
        plan_ok = False
        _add(
            issues,
            "missing-tasks",
            "tasks.md is missing.",
            hint="Create tasks.md with one task per line: - [ ] T001 [FR-001] Small vertical slice.",
        )
    else:
        parsed_tasks, task_problems = parse_tasks(tasks_text)
        tasks = tuple(parsed_tasks)
        for problem in task_problems:
            plan_ok = False
            _add(issues, "invalid-task", f"tasks.md: {problem}", hint="Use '- [ ] T001 [FR-001] Description' exactly.")
        if not tasks:
            plan_ok = False
            _add(
                issues,
                "no-tasks",
                "tasks.md contains no tasks.",
                hint="Add at least one task: - [ ] T001 [FR-001] Small vertical slice.",
            )
        else:
            referenced: set[str] = set()
            for task in tasks:
                unknown = [ref for ref in task.requirements if ref not in delta_req_ids]
                if unknown:
                    plan_ok = False
                    _add(
                        issues,
                        "unknown-task-reference",
                        f"Task {task.id} references unknown requirement(s): {', '.join(unknown)}.",
                        hint="Task references must be requirement ids present in this change's delta specs.",
                    )
                referenced.update(ref for ref in task.requirements if ref in delta_req_ids)
            active_req_ids = {
                req.id for delta in deltas.values() for req in delta.active_requirements()
            }
            for requirement_id in sorted(active_req_ids - referenced):
                plan_ok = False
                _add(
                    issues,
                    "uncovered-requirement",
                    f"Requirement {requirement_id} is not referenced by any task.",
                    hint=f"Add or update a task in tasks.md so it references [{requirement_id}].",
                )
            open_tasks = [task.id for task in tasks if not task.done]
            if open_tasks:
                _add(
                    issues,
                    "open-tasks",
                    f"{len(open_tasks)} task(s) are still open: {', '.join(open_tasks)}.",
                    hint=f"Finish each open slice, then mark it done: spechelix task {change_id} <task-id> (after its check passes).",
                )

    # --------------------------------------------------------------- gates
    gates: list[Gate] = []
    gates_path = cdir / "gates.json"
    active_acs = sorted(
        {ac.id for delta in deltas.values() for req in delta.active_requirements() for ac in req.acceptance}
    )
    if not gates_path.is_file():
        gates_config_ok = False
        _add(
            issues,
            "missing-gates",
            "gates.json is missing.",
            hint="Create gates.json with at least one real verification command mapped to your acceptance ids.",
        )
    else:
        try:
            raw_gates = json.loads(gates_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            gates_config_ok = False
            _add(issues, "invalid-gates", f"gates.json cannot be parsed: {exc}")
            raw_gates = None
        if raw_gates is not None:
            gates, gate_problems = parse_gates_document(raw_gates)
            for problem in gate_problems:
                gates_config_ok = False
                _add(issues, "invalid-gates", problem)
            if not gates and not gate_problems:
                gates_config_ok = False
                _add(
                    issues,
                    "no-gates",
                    "No verification gates are configured.",
                    hint='Add a gate to gates.json, e.g. {"id":"tests","command":"python -m pytest -q","acceptance":["AC-001.1"]}.',
                )
            mapped: set[str] = set()
            for gate in gates:
                unknown_ac = [ac for ac in gate.acceptance if ac not in active_acs]
                if unknown_ac:
                    gates_config_ok = False
                    _add(
                        issues,
                        "unmapped-gate",
                        f"Gate '{gate.id}' maps to acceptance id(s) not in this change: {', '.join(unknown_ac)}.",
                        hint="Use acceptance ids from the added/modified requirements in this change's delta specs.",
                    )
                mapped.update(ac for ac in gate.acceptance if ac in active_acs)
            if active_acs:
                for acceptance_id in active_acs:
                    if acceptance_id not in mapped:
                        gates_config_ok = False
                        _add(
                            issues,
                            "acceptance-not-mapped",
                            f"Acceptance criterion {acceptance_id} is not mapped to any gate.",
                            hint=f"Add {acceptance_id} to a gate's acceptance list in gates.json so fresh proof covers it.",
                        )
            elif gates:
                gates_config_ok = False

    # ------------------------------------------------------- evidence freshness
    gate_statuses: list[GateStatus] = []
    passed_by_gate: dict[str, bool] = {}
    for gate in gates:
        status = _evaluate_gate_evidence(cdir, gate, current_fp, issues, change_id)
        gate_statuses.append(status)
        passed_by_gate[gate.id] = status.ok

    coverage: dict[str, str] = {ac: "uncovered" for ac in active_acs}
    for acceptance_id in active_acs:
        covering = [gate for gate in gates if acceptance_id in gate.acceptance]
        states = [next(s.state for s in gate_statuses if s.id == gate.id) for gate in covering]
        if "passed" in states:
            coverage[acceptance_id] = "passed"
        elif "failed" in states:
            coverage[acceptance_id] = "failed"
        elif "stale" in states:
            coverage[acceptance_id] = "stale"
        elif "invalid" in states:
            coverage[acceptance_id] = "invalid"
        elif "missing" in states:
            coverage[acceptance_id] = "missing"
        else:
            coverage[acceptance_id] = "uncovered"

    # --------------------------------------------------------------- reviews
    reviews: list[ReviewStatus] = []
    review_dir = cdir / "evidence" / "reviews"
    raw_review_records: list[dict[str, Any]] = []
    if review_dir.is_dir():
        for path in sorted(file for file in review_dir.glob("*.json") if file.is_file()):
            try:
                raw_review: Any = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                _add(issues, "invalid-review", f"Review record {path.name} cannot be parsed: {exc}")
                continue
            valid, problem = review_record_shape_valid(raw_review, change_id)
            if not valid:
                _add(issues, "invalid-review", f"Review record {path.name} is invalid: {problem}")
                continue
            fresh = bool(raw_review["fingerprint"] == current_fp.digest)
            raw_review_records.append(raw_review)
            reviews.append(
                ReviewStatus(
                    reviewer=raw_review["reviewer"],
                    mode=raw_review["mode"],
                    verdict=raw_review["verdict"],
                    recorded_at=raw_review["recorded_at"],
                    fresh=fresh,
                    evidence_path=path.relative_to(cdir).as_posix(),
                    notes=raw_review.get("notes", ""),
                )
            )
    reviews.sort(key=lambda item: (item.recorded_at, item.evidence_path or ""))
    raw_review_records.sort(
        key=lambda item: (
            item["recorded_at"],
            item["reviewer"].strip().casefold(),
            item["fingerprint"],
        )
    )
    findings_state, finding_problems = fold_finding_records(raw_review_records)
    for problem in finding_problems:
        _add(
            issues,
            "invalid-finding",
            f"Review finding records are inconsistent: {problem}.",
            hint=(
                "Repair the review records; only the original reviewer can resolve a finding, "
                "and only in a later review recorded on a different fingerprint."
            ),
        )
    findings_ordered = sorted(findings_state.values(), key=lambda item: int(item.id[1:]))
    open_blocking = [finding for finding in findings_ordered if finding.blocking]
    if open_blocking:
        detail = ", ".join(
            f"{finding.id} ({finding.severity}, raised by {finding.raised_by})"
            for finding in open_blocking
        )
        first = open_blocking[0]
        _add(
            issues,
            "open-findings",
            f"Open blocker/major finding(s) remain: {detail}.",
            hint=(
                f'Only the original reviewer can resolve each finding after rework and fresh proof, e.g.: '
                f'spechelix review {change_id} --reviewer "{first.raised_by}" --mode {first.raised_mode} '
                f'--verdict pass --resolve {first.id} --notes "verified the fix and residual risk"'
            ),
        )
    open_minor = [
        finding
        for finding in findings_ordered
        if finding.status == "open" and finding.severity == "minor"
    ]
    if open_minor:
        _add(
            issues,
            "open-minor-findings",
            "Open minor finding(s) (non-blocking): "
            + ", ".join(f"{finding.id} raised by {finding.raised_by}" for finding in open_minor)
            + ".",
            severity="warning",
            hint="The original reviewer may resolve minor findings in a later review; they do not block verification.",
        )

    author_key = manifest.author.strip().casefold()
    for review in reviews:
        if (
            review.fresh
            and review.reviewer.strip().casefold() == author_key
            and review.mode in policy.review_modes
        ):
            _add(
                issues,
                "self-review-not-allowed",
                f"Review by '{review.reviewer}' cannot count: the reviewer is the change author.",
                hint="Ask a different reviewer to inspect the change and record a fresh review.",
            )

    latest_by_mode: dict[str, dict[str, ReviewStatus]] = {}
    for mode in policy.review_modes:
        relevant = [
            review
            for review in reviews
            if review.mode == mode
            and review.fresh
            and review.reviewer.strip().casefold() != author_key
        ]
        if not relevant:
            _add(
                issues,
                "review-required",
                f"{track} track requires a fresh {mode} review by someone other than the author.",
                hint=(
                    f'spechelix review {change_id} --reviewer "<independent-reviewer>" '
                    f'--mode {mode} --verdict pass --notes "<what was checked and residual risk>"'
                ),
            )
            continue
        latest: dict[str, ReviewStatus] = {}
        for review in relevant:
            latest[review.reviewer.strip().casefold()] = review
        latest_by_mode[mode] = latest
        blocked_by = sorted(name for name, review in latest.items() if review.verdict == "changes-requested")
        if blocked_by:
            _add(
                issues,
                "review-changes-requested",
                f"{mode} reviewer(s) requested changes: {', '.join(blocked_by)}.",
                hint="Resolve the findings, re-run proof if inputs changed, then ask the reviewer to record a passing re-review.",
            )
        if not any(review.verdict == "pass" for review in latest.values()):
            _add(
                issues,
                "review-not-passed",
                f"No current {mode} review has a passing verdict.",
                hint=f"Complete the {mode} review and record a pass with spechelix review.",
            )

    if track == "deep":
        independent_passes = {
            key for key, review in latest_by_mode.get("independent", {}).items() if review.verdict == "pass"
        }
        adversarial_passes = {
            key for key, review in latest_by_mode.get("adversarial", {}).items() if review.verdict == "pass"
        }
        if independent_passes and adversarial_passes and not any(
            independent != adversarial
            for independent in independent_passes
            for adversarial in adversarial_passes
        ):
            shared = ", ".join(sorted(independent_passes))
            _add(
                issues,
                "dual-mode-reviewer-separation",
                "Deep track requires independent and adversarial passes from different reviewers "
                f"(reviewer names are compared after trimming and case-folding); current passes are both from: {shared}.",
                hint=(
                    "Ask a second reviewer who is not the author to record the missing mode: "
                    f'spechelix review {change_id} --reviewer "<second-reviewer>" --mode adversarial '
                    '--verdict pass --notes "<what was attacked and residual risk>"'
                ),
            )

    # ----------------------------------------------------------------- phase
    if not spec_ok:
        phase = "draft"
    elif not plan_ok or not tasks:
        phase = "specified"
    else:
        done = sum(1 for task in tasks if task.done)
        if done == 0:
            phase = "planned"
        elif done < len(tasks):
            phase = "in_progress"
        else:
            phase = "implemented"

    canonical_ready = spec_ok and not baseline_stale
    has_errors = any(issue.severity == "error" for issue in issues)
    can_archive = bool(
        spec_ok
        and plan_ok
        and gates_config_ok
        and tasks
        and not has_errors
        and not baseline_stale
        and all(passed_by_gate.values())
        and len(coverage) == len(active_acs)
        and all(state == "passed" for state in coverage.values())
    )
    if can_archive:
        phase = "verified"

    report = ChangeReport(
        id=manifest.id,
        title=manifest.title,
        track=track,
        author=manifest.author,
        phase=phase,
        canonical_ready=canonical_ready,
        requirements=tuple(req for cap in sorted(deltas) for req in deltas[cap].requirements()),
        deltas=deltas,
        tasks=tasks,
        gates=tuple(gates),
        gate_statuses=tuple(gate_statuses),
        coverage=coverage,
        reviews=tuple(reviews),
        findings=tuple(finding.to_dict() for finding in findings_ordered),
        issues=issues,
        baseline_stale=baseline_stale,
        can_archive=can_archive,
        acceptance_total=len(active_acs),
        acceptance_covered=sum(1 for state in coverage.values() if state == "passed"),
        fingerprint=fingerprint_payload,
    )

    steps: list[str] = []
    open_ids = [task.id for task in tasks if not task.done]
    if plan_ok and open_ids:
        steps.append(
            f"Complete open task(s) {', '.join(open_ids)}; mark each with: spechelix task {change_id} <task-id>"
        )
    for issue in issues:
        if issue.severity != "error":
            continue
        step = issue.hint or issue.message
        if step not in steps:
            steps.append(step)
    if can_archive and not has_errors:
        steps = [f"All checks pass. Archive with: spechelix archive {change_id}"]
    if not steps:
        steps = ["No immediate action."]
    report.next_steps = steps
    return report


def _evaluate_gate_evidence(
    cdir: Path,
    gate: Gate,
    current_fp: Fingerprint,
    issues: list[Issue],
    change_id: str,
) -> GateStatus:
    gate_dir = cdir / "evidence" / "gates" / gate.id
    files = sorted(path for path in gate_dir.glob("*.json") if path.is_file()) if gate_dir.is_dir() else []
    if not files:
        _add(
            issues,
            "gate-not-run",
            f"Gate '{gate.id}' has no evidence.",
            hint=f"Run: spechelix prove {change_id} --gate {gate.id} (or --all)",
        )
        return GateStatus(id=gate.id, state="missing", required=gate.acceptance)

    path = files[-1]
    rel = path.relative_to(cdir).as_posix()
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _add(issues, "invalid-evidence", f"Evidence {rel} cannot be parsed: {exc}")
        return GateStatus(
            id=gate.id, state="invalid", required=gate.acceptance, evidence_path=rel,
            detail="invalid JSON",
        )

    def invalid(detail: str) -> GateStatus:
        _add(issues, "invalid-evidence", f"Evidence {rel} for gate '{gate.id}' is invalid: {detail}.")
        return GateStatus(
            id=gate.id, state="invalid", required=gate.acceptance, evidence_path=rel, detail=detail
        )

    if not isinstance(data, dict):
        return invalid("not a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        return invalid("unsupported schema_version")
    if data.get("change_id") != change_id or data.get("gate_id") != gate.id:
        return invalid("change_id or gate_id mismatch")
    if not isinstance(data.get("fingerprint"), str) or not data["fingerprint"]:
        return invalid("missing fingerprint")
    if not isinstance(data.get("recorded_at"), str) or not data["recorded_at"]:
        return invalid("missing recorded_at")
    exit_code = data.get("exit_code")
    if exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)):
        return invalid("exit_code must be an integer or null")

    if data.get("command") != gate.command or data.get("acceptance") != list(gate.acceptance):
        _add(
            issues,
            "evidence-stale",
            f"Evidence for gate '{gate.id}' does not match the current gate definition.",
            hint=f"Re-run: spechelix prove {change_id} --gate {gate.id} (or --all)",
        )
        return GateStatus(
            id=gate.id,
            state="stale",
            required=gate.acceptance,
            recorded_at=data["recorded_at"],
            exit_code=exit_code,
            evidence_path=rel,
            detail="gate definition changed",
        )

    if data["fingerprint"] != current_fp.digest:
        _add(
            issues,
            "evidence-stale",
            f"Evidence for gate '{gate.id}' is stale: specs, design, gates, or source code changed after it ran.",
            hint=f"Re-run: spechelix prove {change_id} --gate {gate.id} (or --all)",
        )
        return GateStatus(
            id=gate.id,
            state="stale",
            required=gate.acceptance,
            recorded_at=data["recorded_at"],
            exit_code=exit_code,
            evidence_path=rel,
            detail="fingerprint changed",
        )

    report_meta = data.get("report")
    if (
        not isinstance(report_meta, dict)
        or report_meta.get("format") != gate.report_format
        or report_meta.get("path") != gate.report_path
    ):
        return invalid("missing or mismatched structured report metadata")
    report_file = cdir / gate.report_path
    # Validate exactly the bytes whose digest was compared with the proof.
    try:
        report_bytes = report_file.read_bytes() if report_file.is_file() else None
    except OSError as exc:
        return invalid(f"cannot read structured report: {exc}")
    actual_report_sha = hashlib.sha256(report_bytes).hexdigest() if report_bytes is not None else None
    recorded_report_sha = report_meta.get("sha256")
    if recorded_report_sha is None:
        if actual_report_sha is not None:
            return invalid("structured report file exists but evidence recorded no report hash")
        if data.get("passed") is True or data.get("result") is not None:
            return invalid("evidence claims a structured result without a recorded report")
    elif not isinstance(recorded_report_sha, str) or recorded_report_sha != actual_report_sha:
        return invalid("structured report file is missing or changed after proof")
    else:
        # Re-parse the report and compare it with the counts recorded in the
        # evidence file. Editing only evidence counts/passed flags is detected.
        parsed_counts, parsed_error = validate_report_bytes(report_bytes, gate.report_format)
        if parsed_error or parsed_counts is None:
            # A normal failed proof may legitimately record an invalid report.
            # Claiming a passing/green result alongside such a report is invalid.
            if (
                data.get("passed") is True
                or data.get("result") is not None
                or data.get("result_ok") is True
            ):
                return invalid(
                    f"evidence claims a result that the parsed structured report does not support: "
                    f"{parsed_error or 'invalid report'}"
                )
        elif data.get("result") != parsed_counts.to_dict():
            return invalid("recorded result counts do not match the parsed structured report")

    output = data.get("output")
    capture_complete = True
    capture_error: Any = None
    if isinstance(output, dict):
        if "capture_complete" in output:
            raw_complete = output.get("capture_complete")
            if not isinstance(raw_complete, bool):
                return invalid("output.capture_complete must be a boolean")
            capture_complete = raw_complete
        capture_error = output.get("capture_error")
    launch_error = data.get("launch_error")
    if data.get("passed") is True and (
        not capture_complete or bool(capture_error) or bool(launch_error)
    ):
        return invalid(
            "evidence claims a pass with incomplete output capture, "
            "capture error, or launch error"
        )
    capture_ok = capture_complete and not capture_error

    result_ok, result_error = result_is_green(data.get("result"))
    if not result_ok and data.get("result") is None and isinstance(data.get("result_error"), str):
        result_error = data["result_error"]
    timed_out = data.get("timed_out") is True
    fingerprint_changed = data.get("fingerprint_changed") is True
    passed = (
        data.get("passed") is True
        and exit_code == 0
        and not timed_out
        and not fingerprint_changed
        and capture_ok
        and not launch_error
        and result_ok
    )
    if not passed:
        _add(
            issues,
            "gate-failed",
            f"Gate '{gate.id}' did not pass (exit_code={exit_code}, timed_out={timed_out}, "
            f"fingerprint_changed={fingerprint_changed}, result_ok={result_ok}).",
            hint=f"Inspect the failure, fix the cause, then re-run: spechelix prove {change_id} --gate {gate.id}",
        )
        return GateStatus(
            id=gate.id,
            state="failed",
            required=gate.acceptance,
            recorded_at=data["recorded_at"],
            exit_code=exit_code,
            evidence_path=rel,
            detail=(
                "timed out"
                if timed_out
                else "workspace changed during proof"
                if fingerprint_changed
                else "output capture incomplete"
                if not capture_ok
                else f"launch error: {launch_error}"
                if launch_error
                else f"exit code {exit_code}"
                if exit_code != 0
                else (result_error or "structured result report is not green")
            ),
        )

    return GateStatus(
        id=gate.id,
        state="passed",
        required=gate.acceptance,
        recorded_at=data["recorded_at"],
        exit_code=exit_code,
        evidence_path=rel,
    )


def active_review_requirements(report: ChangeReport) -> list[str]:
    """Return review modes still needed, for concise human summaries."""

    if report.track == "unknown" or report.track not in TRACK_POLICY:
        return []
    return list(TRACK_POLICY[report.track].review_modes)
