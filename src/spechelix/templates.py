"""Shipped templates and the single source of generated project artifacts."""

from __future__ import annotations

import json
from importlib import resources


def _asset_text(*parts: str) -> str:
    return resources.files("spechelix").joinpath("assets", *parts).read_text(encoding="utf-8")


def constitution(project: str, date: str) -> str:
    return (
        _asset_text("constitution.md")
        .replace("{{PROJECT}}", project)
        .replace("{{DATE}}", date)
    )


def agents_block() -> str:
    return _asset_text("agents-block.md").strip() + "\n"


def skill_markdown() -> str:
    return _asset_text("skills", "spechelix", "SKILL.md").strip() + "\n"


def proposal(title: str, track: str) -> str:
    alternatives = ""
    non_goals = ""
    if track in {"standard", "deep"}:
        alternatives = (
            "\n## Alternatives Considered\n\n"
            "<!-- Compare at least two real options (including doing less) and explain why this one wins. -->\n"
        )
        non_goals = "\n## Non-Goals\n\n<!-- What is deliberately out of scope for this change? -->\n"
    if track == "deep":
        non_goals = "\n## Non-Goals\n\n<!-- Required for deep changes: name what must not change and what is out of scope. -->\n"
    return (
        f"# Proposal: {title}\n\n"
        "## Why\n\n<!-- Problem or opportunity, who is affected, and why now. Link evidence. -->\n\n"
        "## What Changes\n\n<!-- Observable behaviour changes and affected capabilities. -->\n"
        f"{alternatives}{non_goals}"
    )


def design(title: str, track: str) -> str:
    rollback = ""
    if track == "deep":
        rollback = (
            "\n## Rollback\n\n"
            "<!-- How to restore the previous behaviour/data/contract if this change fails. -->\n"
        )
    return (
        f"# Design: {title}\n\n"
        "## Approach\n\n<!-- Chosen design, key interfaces/data, why it is the simplest sufficient option. -->\n\n"
        "## Risks\n\n<!-- Real risks, blast radius, mitigations, and open questions. -->\n\n"
        "## Verification Strategy\n\n<!-- Which commands prove which acceptance criteria; what review is needed; known blind spots. -->\n"
        f"{rollback}"
    )


def delta(capability: str) -> str:
    return (
        f"# Delta Spec: {capability}\n\n"
        "<!--\n"
        "Replace the commented example with real requirements. Keep only sections you need.\n"
        "Grammar:\n"
        "  ## ADDED Requirements / ## MODIFIED Requirements / ## REMOVED Requirements\n"
        "  ### FR-001 Short outcome title\n"
        "  Normative statement (MUST/SHALL). Then one or more:\n"
        "  #### AC-001.1 Observable acceptance criterion\n"
        "  - **Given** ...\n  - **When** ...\n  - **Then** ...\n"
        "-->\n\n"
        "## ADDED Requirements\n\n"
        "<!--\n"
        "### FR-001 Example outcome\n"
        "The system MUST behave in an observable way.\n\n"
        "#### AC-001.1 Example acceptance criterion\n"
        "- **Given** a precondition\n"
        "- **When** an action happens\n"
        "- **Then** an observable result is true\n"
        "-->\n"
    )


def tasks(title: str) -> str:
    return (
        f"# Tasks: {title}\n\n"
        "<!--\n"
        "One task per line. Every task references delta requirement IDs and every requirement has a task.\n"
        "Format: - [ ] T001 [FR-001] Small vertical slice with observable completion\n"
        "Mark done only after implementing and verifying the slice: spechelix task <change> T001\n"
        "-->\n"
    )


def gates_json() -> str:
    return json.dumps({"schema_version": 2, "gates": []}, ensure_ascii=False, indent=2) + "\n"


def config(project: str, default_track: str, adapters: list[str], created_at: str) -> dict[str, object]:
    return {
        "schema_version": 1,
        "project": project,
        "created_at": created_at,
        "default_track": default_track,
        "adapters": adapters,
        "sensitive_capabilities": [],
    }
