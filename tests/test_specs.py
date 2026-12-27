from __future__ import annotations

import pytest

from spechelix.specs import (
    CanonicalSpec,
    DeltaSpec,
    merge_delta,
    parse_canonical,
    parse_delta,
    render_canonical,
)

CANONICAL = """# Capability: auth

Preamble text is ignored.

## Requirements

### FR-001 Session expiry
The system MUST reject expired sessions.

#### AC-001.1 Expired token is rejected
- **Given** a token expired one minute ago
- **When** the client calls a protected endpoint
- **Then** the response status is 401

### NFR-001 Auditability
Every rejected session MUST be logged.

#### AC-002.1 Rejection is audited
- **Given** an expired token
- **When** it is rejected
- **Then** an audit record exists
"""

DELTA = """# Delta Spec: billing

## ADDED Requirements

### Requirement: FR-010 Proration
The system SHALL prorate the current billing period.

#### Scenario: AC-010.1 Mid-cycle upgrade
- **Given** a paid plan
- **When** the user upgrades mid-cycle
- **Then** the invoice contains a prorated charge

## MODIFIED Requirements

### FR-011 Invoice currency
Invoices MUST show the account currency.

#### AC-011.1 Currency shown
- **Given** an account in EUR
- **When** an invoice is issued
- **Then** the invoice shows EUR

## REMOVED Requirements

### FR-012 Legacy discount
No longer offered after the pricing simplification.
"""


def issues_text(issues: list[str]) -> str:
    return "\n".join(issues)


def test_parse_canonical_reads_requirements_and_acceptance() -> None:
    spec, issues = parse_canonical(CANONICAL, "auth")
    assert issues == []
    assert spec.capability == "auth"
    assert [r.id for r in spec.requirements] == ["FR-001", "NFR-001"]
    first = spec.requirements[0]
    assert first.title == "Session expiry"
    assert "MUST reject expired sessions" in first.statement
    assert [a.id for a in first.acceptance] == ["AC-001.1"]
    assert "response status is 401" in first.acceptance[0].body
    assert spec.acceptance_ids() == ["AC-001.1", "AC-002.1"]


def test_render_canonical_roundtrips_and_is_stable() -> None:
    spec, _ = parse_canonical(CANONICAL, "auth")
    rendered = render_canonical(spec)
    reparsed, issues = parse_canonical(rendered, "auth")
    assert issues == []
    assert reparsed == spec
    assert render_canonical(reparsed) == rendered


def test_python_comment_in_fenced_scenario_survives_merge_and_render() -> None:
    body = """Given a user, when signing in, then show a greeting.
```python
# Include the user's name
print("Hello, Alice")
```
The greeting must include the name."""
    text = (
        "## ADDED\n### FR-001 Welcome\nThe system MUST greet users.\n"
        f"#### AC-001.1 Greeting\n{body}\n"
    )
    delta, issues = parse_delta(text, "auth")
    assert issues == []
    merged, issues = merge_delta(None, delta)
    assert issues == [] and merged is not None
    canonical, issues = parse_canonical(render_canonical(merged), "auth")
    assert issues == [] and canonical == merged
    assert canonical.requirements[0].acceptance[0].body == body


def test_fenced_html_literals_do_not_hide_later_acceptance_or_keep_external_comments() -> None:
    example = '```python\nprint("<!-- header -->")\nprint("<!--")\n```'
    text = (
        "## ADDED\n<!--\n```\n### FR-999 Commented example\n-->\n"
        "### FR-001 HTML\nThe system MUST display <!-- a note -->markup.\n"
        f"#### AC-001.1 Show literal text\n{example}\n"
        "#### AC-001.2 Keep the next scenario\nVisible.<!-- hidden\nstill hidden -->\n"
    )
    delta, issues = parse_delta(text, "docs")
    assert issues == []
    assert delta.requirement_ids() == ["FR-001"]
    assert delta.added[0].statement == "The system MUST display markup."
    assert [ac.body for ac in delta.added[0].acceptance] == [example, "Visible."]


@pytest.mark.parametrize("marker", ["`", "~"])
def test_fenced_example_cannot_define_requirements_or_switch_sections(marker: str) -> None:
    example = (
        f"{marker * 4}markdown\n{marker * 3}\n"
        "## REMOVED\n### FR-099 Example only\n#### AC-099.1 Example only\n"
        f"{marker * 3}\n{marker * 5}"
    )
    text = (
        "## ADDED\n### FR-001 Tutorial\nThe tutorial MUST show this example.\n"
        f"{example}\n#### AC-001.1 Display\nGiven a reader, when viewing, then show it.\n"
    )
    delta, issues = parse_delta(text, "docs")
    assert issues == []
    assert delta.requirement_ids() == ["FR-001"]
    assert delta.acceptance_ids() == ["AC-001.1"]
    assert example in delta.added[0].statement


def test_unclosed_fence_reports_where_later_headings_were_hidden() -> None:
    _, issues = parse_canonical(CANONICAL + "```python\n~~~\n### FR-999 Next\n", "auth")
    assert f"line {len(CANONICAL.splitlines()) + 1}: unclosed code fence" in issues


def test_indented_code_and_inline_backticks_do_not_hide_real_headings() -> None:
    text = "    ```python\n```literal```\n" + CANONICAL
    spec, issues = parse_canonical(text, "auth")
    assert issues == []
    assert spec.requirement_ids() == ["FR-001", "NFR-001"]


def test_parse_delta_accepts_sections_with_and_without_requirements_suffix() -> None:
    delta, issues = parse_delta(DELTA, "billing")
    assert issues == []
    assert [r.id for r in delta.added] == ["FR-010"]
    assert [r.id for r in delta.modified] == ["FR-011"]
    assert [r.id for r in delta.removed] == ["FR-012"]
    assert delta.added[0].acceptance[0].id == "AC-010.1"
    assert delta.removed[0].title == "Legacy discount"


def test_merge_delta_applies_add_modify_remove_and_tracks_order() -> None:
    original, _ = parse_canonical(
        """# Capability: billing
## Requirements
### FR-011 Invoice currency
Invoices show USD.

#### AC-011.1 USD shown
Then USD is shown.

### FR-012 Legacy discount
A discount exists.

#### AC-012.1 Discount
Then a discount applies.
""",
        "billing",
    )
    delta, delta_issues = parse_delta(DELTA, "billing")
    assert delta_issues == []
    merged, issues = merge_delta(original, delta)
    assert issues == []
    assert merged is not None
    assert [r.id for r in merged.requirements] == ["FR-011", "FR-010"]
    assert "account currency" in merged.requirements[0].statement
    assert "USD" not in merged.requirements[0].statement


def test_merge_delta_into_missing_capability_accepts_only_added() -> None:
    delta = DeltaSpec(
        capability="billing",
        added=parse_delta(DELTA, "billing")[0].added,
        modified=(),
        removed=(),
    )
    merged, issues = merge_delta(None, delta)
    assert issues == []
    assert merged is not None
    assert [r.id for r in merged.requirements] == ["FR-010"]


def test_merge_delta_rejects_operations_against_missing_or_existing_ids() -> None:
    canonical, _ = parse_canonical(CANONICAL, "auth")
    add_existing = parse_delta(
        "# Delta: auth\n## ADDED\n### FR-001 Duplicate\nThe system MUST not duplicate.\n\n"
        "#### AC-001.1 X\nThen X.\n",
        "auth",
    )[0]
    _, issues = merge_delta(canonical, add_existing)
    assert any("already exists" in msg for msg in issues)

    modify_missing = parse_delta(
        "# Delta: auth\n## MODIFIED\n### FR-999 Missing\nIt MUST be missing.\n\n"
        "#### AC-999.1 X\nThen X.\n",
        "auth",
    )[0]
    _, issues = merge_delta(canonical, modify_missing)
    assert any("does not exist" in msg for msg in issues)

    remove_missing = parse_delta(
        "# Delta: auth\n## REMOVED\n### FR-999 Missing\nObsolete.\n", "auth"
    )[0]
    _, issues = merge_delta(canonical, remove_missing)
    assert any("does not exist" in msg for msg in issues)


def test_parse_canonical_reports_duplicate_ids_and_missing_acceptance() -> None:
    text = """# Capability: auth
## Requirements
### FR-001 One
The system MUST do one.
#### AC-001.1 One scenario
Then one.

### FR-001 Again
The system MUST do again.
"""
    _, issues = parse_canonical(text, "auth")
    joined = issues_text(issues)
    assert "duplicate requirement id fr-001" in joined.lower()
    assert "no acceptance" in joined.lower()


def test_parse_canonical_reports_malformed_and_unknown_headings() -> None:
    text = """# Capability: auth
## Weird Section
## Requirements
### Requirement: No identifier
This heading lacks an ID.
#### Scenario: also-no-id
No identifier here either.
"""
    _, issues = parse_canonical(text, "auth")
    joined = issues_text(issues).lower()
    assert "unknown section" in joined
    assert "invalid requirement heading" in joined
    assert "invalid acceptance heading" in joined


def test_parse_delta_reports_conflicts_and_bad_operations() -> None:
    text = """# Delta: auth
## ADDED
### FR-001 One
Must do one.

#### AC-001.1 One
Then one.
## MODIFIED
### FR-001 One
Must do one differently.

#### AC-001.2 Again
Then again.
## REMOVED
### FR-002 Gone
No reason needed beyond this sentence.
## UNKNOWN
"""
    _, issues = parse_delta(text, "auth")
    joined = issues_text(issues).lower()
    assert "appears in multiple delta sections" in joined
    assert "unknown delta section" in joined


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        (
            "# Delta: auth\n## ADDED\n### FR-001 One\nMust do one.\n",
            "no acceptance",
        ),
        (
            "# Delta: auth\n## ADDED\n### FR-001 One\n\n#### AC-001.1 One\nThen one.\n",
            "empty statement",
        ),
        (
            "# Delta: auth\n## REMOVED\n### FR-001 One\n",
            "reason",
        ),
    ],
)
def test_parse_delta_reports_incomplete_requirements(text: str, needle: str) -> None:
    _, issues = parse_delta(text, "auth")
    assert any(needle in msg.lower() for msg in issues), issues


def test_canonical_spec_acceptance_ids_helper() -> None:
    spec = CanonicalSpec(capability="x", requirements=())
    assert spec.acceptance_ids() == []
    assert "No active requirements" in render_canonical(spec)
