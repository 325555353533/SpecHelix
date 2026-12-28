"""Requirement, acceptance-criterion, and delta-spec grammar.

The grammar is a deliberately small, deterministic subset of Markdown designed
for review by humans and exact parsing by machines:

* Requirement headings are level-3: ``### FR-001 Title``.
* Acceptance headings are level-4: ``#### AC-001.1 Title``.
* Delta files use ``## ADDED``, ``## MODIFIED``, and ``## REMOVED`` sections
  (an optional trailing ``Requirements`` word is accepted for compatibility).

Only the standard library is used. Parsing never infers missing identifiers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REQ_ID_PATTERN = r"[A-Z][A-Z0-9]*-\d+"
AC_ID_PATTERN = r"AC-[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*"
CAPABILITY_PATTERN = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"

_REQ_HEADING = re.compile(
    rf"^###\s+(?:Requirement:\s*)?({REQ_ID_PATTERN})\s*(?:(?:\u2014|\u2013|-|:)\s*)?(.*?)\s*$"
)
_AC_HEADING = re.compile(
    rf"^####\s+(?:Scenario:\s*)?({AC_ID_PATTERN})\s*(?:(?:\u2014|\u2013|-|:)\s*)?(.*?)\s*$"
)
_DELTA_SECTION = re.compile(r"^##\s+(ADDED|MODIFIED|REMOVED)(?:\s+Requirements)?\s*$", re.I)
_CANONICAL_SECTION = re.compile(r"^##\s+Requirements\s*$", re.I)
_CODE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_HTML_COMMENT = re.compile(r"<!--.*?(-->|$)")


@dataclass(frozen=True, slots=True)
class Acceptance:
    """A single falsifiable acceptance scenario."""

    id: str
    title: str
    body: str


@dataclass(frozen=True, slots=True)
class Requirement:
    """A numbered requirement and its acceptance criteria."""

    id: str
    title: str
    statement: str
    acceptance: tuple[Acceptance, ...] = ()


@dataclass(frozen=True, slots=True)
class CanonicalSpec:
    """The current authoritative requirements for one capability."""

    capability: str
    requirements: tuple[Requirement, ...] = ()

    def acceptance_ids(self) -> list[str]:
        return [a.id for r in self.requirements for a in r.acceptance]

    def requirement_ids(self) -> list[str]:
        return [r.id for r in self.requirements]


@dataclass(frozen=True, slots=True)
class DeltaSpec:
    """A proposed change to a capability, expressed as add/modify/remove."""

    capability: str
    added: tuple[Requirement, ...] = ()
    modified: tuple[Requirement, ...] = ()
    removed: tuple[Requirement, ...] = ()

    def requirements(self) -> tuple[Requirement, ...]:
        return (*self.added, *self.modified, *self.removed)

    def active_requirements(self) -> tuple[Requirement, ...]:
        return (*self.added, *self.modified)

    def requirement_ids(self) -> list[str]:
        return [r.id for r in self.requirements()]

    def acceptance_ids(self) -> list[str]:
        return [a.id for r in self.active_requirements() for a in r.acceptance]


@dataclass(slots=True)
class _DraftAcceptance:
    id: str
    title: str
    body_lines: list[str]


@dataclass(slots=True)
class _DraftRequirement:
    id: str
    title: str
    line: int
    statement_lines: list[str]
    acceptance: list[_DraftAcceptance]


def _units(lines: list[str]) -> str:
    return "\n".join(lines).strip()


def parse_canonical(text: str, capability: str) -> tuple[CanonicalSpec, list[str]]:
    """Parse a canonical capability spec. Returns partial data plus issues."""

    return _parse(text, capability, mode="canonical")


def parse_delta(text: str, capability: str) -> tuple[DeltaSpec, list[str]]:
    """Parse a delta spec. Returns partial data plus issues."""

    added, modified, removed, issues = _parse_delta(text, capability)
    return DeltaSpec(capability, tuple(added), tuple(modified), tuple(removed)), issues


def _parse(text: str, capability: str, *, mode: str) -> tuple[CanonicalSpec, list[str]]:
    if mode != "canonical":  # pragma: no cover - internal misuse guard
        raise ValueError(mode)
    reqs, _modified, _removed, issues = _parse_sections(text, mode="canonical")
    _check_ids(reqs, [], [], issues, mode="canonical")
    return CanonicalSpec(capability=capability, requirements=tuple(reqs)), issues


def _parse_delta(
    text: str, capability: str
) -> tuple[list[Requirement], list[Requirement], list[Requirement], list[str]]:
    added, modified, removed, issues = _parse_sections(text, mode="delta")
    _check_ids(added, modified, removed, issues, mode="delta")
    return added, modified, removed, issues


def _parse_sections(
    text: str, *, mode: str
) -> tuple[list[Requirement], list[Requirement], list[Requirement], list[str]]:
    issues: list[str] = []
    buckets: dict[str, list[Requirement]] = {"ADDED": [], "MODIFIED": [], "REMOVED": []}
    canonical_reqs: list[Requirement] = []
    section: str | None = None
    req: _DraftRequirement | None = None
    ac: _DraftAcceptance | None = None
    target: list[Requirement] | None = None
    saw_delta_section = False
    fence: str | None = None
    fence_line = 0
    in_comment = False

    def remove_comment(match: re.Match[str]) -> str:
        nonlocal in_comment
        in_comment = not match[1]
        return ""

    def finish_requirement() -> None:
        nonlocal req, ac
        if req is None:
            return
        if not req.title.strip():
            issues.append(f"line {req.line}: requirement {req.id} has an empty title")
        if not _units(req.statement_lines):
            if mode == "delta" and section == "REMOVED":
                issues.append(f"line {req.line}: requirement {req.id} has an empty removal reason")
            else:
                issues.append(f"line {req.line}: requirement {req.id} has an empty statement")
        acceptance: list[Acceptance] = []
        for draft_ac in req.acceptance:
            if not draft_ac.title.strip():
                issues.append(f"acceptance {draft_ac.id} has an empty title")
            body = _units(draft_ac.body_lines)
            if not body:
                issues.append(f"acceptance {draft_ac.id} has an empty scenario")
            acceptance.append(Acceptance(id=draft_ac.id, title=draft_ac.title, body=body))
        built = Requirement(
            id=req.id,
            title=req.title,
            statement=_units(req.statement_lines),
            acceptance=tuple(acceptance),
        )
        if mode == "canonical":
            if len(acceptance) == 0:
                issues.append(f"requirement {req.id} has no acceptance criteria")
            canonical_reqs.append(built)
        elif target is not None:
            if section != "REMOVED" and len(acceptance) == 0:
                issues.append(f"requirement {req.id} has no acceptance criteria")
            if section == "REMOVED":
                built = Requirement(id=built.id, title=built.title, statement=built.statement)
            buckets[section].append(built)
        req = None
        ac = None

    for line_no, raw in enumerate(text.splitlines(), start=1):
        # Only prose can start a comment. A literal <!-- in an example must
        # not hide the closing fence or the rest of the spec.
        if fence is None:
            if in_comment:
                _, end, raw = raw.partition("-->")
                in_comment = not end
            raw = _HTML_COMMENT.sub(remove_comment, raw)
        line = raw.rstrip()
        stripped = line.strip()

        # Keep fenced examples in the body. A heading or a Python comment
        # inside an example must not end the current requirement.
        marker = _CODE_FENCE.match(line)
        if fence is not None:
            if marker and marker[1].startswith(fence) and not marker[2]:
                fence = None
        elif marker and (marker[1].startswith("~") or "`" not in marker[2]):
            fence = marker[1]
            fence_line = line_no
        elif line.startswith("# "):
            finish_requirement()
            continue

        elif line.startswith("## ") and not line.startswith("### "):
            finish_requirement()
            target = None
            section = None
            if mode == "canonical":
                if _CANONICAL_SECTION.match(stripped):
                    section = "CANONICAL"
                else:
                    issues.append(f"line {line_no}: unknown section heading: {stripped}")
            else:
                match = _DELTA_SECTION.match(stripped)
                if match:
                    section = match.group(1).upper()
                    target = buckets[section]
                    saw_delta_section = True
                else:
                    issues.append(f"line {line_no}: unknown delta section: {stripped}")
            continue

        elif line.startswith("### ") and not line.startswith("#### "):
            finish_requirement()
            match = _REQ_HEADING.match(stripped)
            if not match:
                issues.append(f"line {line_no}: invalid requirement heading: {stripped}")
                target = None
                continue
            if mode == "canonical" and section != "CANONICAL":
                issues.append(
                    f"line {line_no}: requirement heading outside '## Requirements': {match.group(1)}"
                )
            if mode == "delta" and section is None:
                issues.append(
                    f"line {line_no}: requirement {match.group(1)} is outside a delta section"
                )
            req = _DraftRequirement(
                id=match.group(1),
                title=match.group(2).strip(),
                line=line_no,
                statement_lines=[],
                acceptance=[],
            )
            ac = None
            continue

        elif line.startswith("#### "):
            match = _AC_HEADING.match(stripped)
            if req is None:
                if not match or not stripped.startswith("#### "):
                    issues.append(f"line {line_no}: invalid acceptance heading: {stripped}")
                else:
                    issues.append(
                        f"line {line_no}: acceptance {match.group(1)} appears before any requirement"
                    )
                ac = None
                continue
            if not match:
                issues.append(f"line {line_no}: invalid acceptance heading: {stripped}")
                ac = None
                continue
            ac = _DraftAcceptance(id=match.group(1), title=match.group(2).strip(), body_lines=[])
            req.acceptance.append(ac)
            continue

        if ac is not None:
            ac.body_lines.append(line)
        elif req is not None:
            req.statement_lines.append(line)

    if fence is not None:
        issues.append(f"line {fence_line}: unclosed code fence")
    finish_requirement()

    if mode == "delta":
        if not saw_delta_section:
            issues.append("delta has no ADDED, MODIFIED, or REMOVED section")
        elif not any(buckets.values()):
            issues.append("delta contains no requirements")

    if mode == "canonical":
        return canonical_reqs, [], [], issues
    return buckets["ADDED"], buckets["MODIFIED"], buckets["REMOVED"], issues


def _check_ids(
    added: list[Requirement],
    modified: list[Requirement],
    removed: list[Requirement],
    issues: list[str],
    *,
    mode: str,
) -> None:
    """Detect duplicate requirement and acceptance IDs across all parsed content."""

    if mode == "canonical":
        sections = [("CANONICAL", added)]
    else:
        sections = [("ADDED", added), ("MODIFIED", modified), ("REMOVED", removed)]

    seen_section_by_req: dict[str, str] = {}
    seen_ac: set[str] = set()
    for section, reqs in sections:
        local_req: set[str] = set()
        for requirement in reqs:
            rid = requirement.id
            if rid in local_req:
                issues.append(f"duplicate requirement id {rid}")
            local_req.add(rid)
            if rid in seen_section_by_req and seen_section_by_req[rid] != section:
                issues.append(
                    f"requirement {rid} appears in multiple delta sections "
                    f"({seen_section_by_req[rid]} and {section})"
                )
            else:
                seen_section_by_req.setdefault(rid, section)

            for acceptance in requirement.acceptance:
                if acceptance.id in seen_ac:
                    issues.append(f"duplicate acceptance id {acceptance.id}")
                seen_ac.add(acceptance.id)


def merge_delta(
    canonical: CanonicalSpec | None, delta: DeltaSpec
) -> tuple[CanonicalSpec | None, list[str]]:
    """Apply a delta to a canonical spec without side effects.

    Returns ``(merged, issues)``. On any semantic error the merged value is
    ``None``: callers must not partially apply a delta.
    """

    issues: list[str] = []
    items: list[Requirement] = list(canonical.requirements) if canonical else []
    by_id: dict[str, Requirement] = {r.id: r for r in items}

    for requirement in delta.added:
        if requirement.id in by_id:
            issues.append(
                f"cannot ADD {requirement.id}: requirement already exists in {delta.capability}"
            )
        else:
            items.append(requirement)
            by_id[requirement.id] = requirement

    for requirement in delta.modified:
        if requirement.id not in by_id:
            issues.append(
                f"cannot MODIFY {requirement.id}: requirement does not exist in {delta.capability}"
            )
            continue
        for index, current in enumerate(items):
            if current.id == requirement.id:
                items[index] = requirement
                break
        by_id[requirement.id] = requirement

    for requirement in delta.removed:
        if requirement.id not in by_id:
            issues.append(
                f"cannot REMOVE {requirement.id}: requirement does not exist in {delta.capability}"
            )
            continue
        items = [r for r in items if r.id != requirement.id]
        del by_id[requirement.id]

    if issues:
        return None, issues
    return CanonicalSpec(capability=delta.capability, requirements=tuple(items)), []


def render_canonical(spec: CanonicalSpec) -> str:
    """Render a canonical spec in the stable, machine-readable grammar."""

    lines = [f"# Capability: {spec.capability}", "", "## Requirements", ""]
    if not spec.requirements:
        lines.extend(["No active requirements.", ""])
        return "\n".join(lines).rstrip() + "\n"

    for requirement in spec.requirements:
        lines.append(f"### {requirement.id} {requirement.title}".rstrip())
        lines.append(requirement.statement.strip())
        lines.append("")
        for acceptance in requirement.acceptance:
            lines.append(f"#### {acceptance.id} {acceptance.title}".rstrip())
            lines.append(acceptance.body.strip())
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
