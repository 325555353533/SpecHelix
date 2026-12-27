from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from conftest import cdir

from spechelix.artifacts import (
    extract_h2_sections,
    parse_gates_document,
    parse_tasks,
    set_task_checkbox,
)
from spechelix.errors import HelixError
from spechelix.fingerprint import compute_fingerprint, list_source_files
from spechelix.service import SpecHelix
from spechelix.specs import parse_canonical, parse_delta
from spechelix.templates import delta as delta_template
from spechelix.templates import design as design_template
from spechelix.templates import gates_json, skill_markdown
from spechelix.templates import proposal as proposal_template
from spechelix.util import strip_html_comments


def test_strip_html_comments_preserves_line_count_and_inline_text() -> None:
    text = "a <!-- hidden\nstill hidden --> b\nc <!-- one --> d\ne f --> g\n<!-- trailing"
    lines = strip_html_comments(text)
    assert len(lines) == 5
    assert lines[0].strip() == "a"
    assert lines[1].strip() == "b"
    assert lines[2].strip() == "c  d"
    assert lines[3].strip() == "e f --> g"
    assert lines[4].strip() == ""


def test_extract_h2_sections_is_comment_and_fence_aware() -> None:
    text = """# Title
## Why
Real reason.

```markdown
## Not A Section
```

## What   Changes
<!-- a comment -->
First.
## What Changes
Second.
<!--
## Hidden
-->
"""
    sections = extract_h2_sections(text)
    assert sections["why"].startswith("Real reason.")
    assert "not a section" not in sections
    assert "hidden" not in sections
    assert sections["what changes"] == "First.\nSecond."


def test_parse_tasks_reads_done_open_refs_and_flags_malformed() -> None:
    text = """# Tasks
- [ ] T001 [FR-001] Build one thing
- [x] T002 [FR-001, NFR-001] Build another thing
* [ ] T003 [FR-001] Wrong bullet marker is not a task
- [X] T004 [FR-002] Upper-case X counts as done
- [ ] T005 [FR003] Bad ref format is malformed
- [ ] T001 [FR-001] Duplicate
<!-- - [ ] T099 [FR-999] Commented task must not parse -->
"""
    tasks, issues = parse_tasks(text)
    assert [(t.id, t.done, t.requirements) for t in tasks] == [
        ("T001", False, ("FR-001",)),
        ("T002", True, ("FR-001", "NFR-001")),
        ("T004", True, ("FR-002",)),
    ]
    assert any("malformed task" in issue for issue in issues)
    assert any("duplicate task id T001" in issue for issue in issues)
    assert not any("T099" in issue for issue in issues)


def test_set_task_checkbox_preserves_crlf_and_other_content() -> None:
    text = "# Tasks\r\n\r\n- [ ] T001 [FR-001] One\r\n- [X] T002 [FR-002] Two\r\n\r\nNote stays.\r\n"
    done = set_task_checkbox(text, "T001", True)
    assert "- [x] T001 [FR-001] One\r\n" in done
    assert "- [X] T002 [FR-002] Two\r\n" in done
    assert "Note stays.\r\n" in done
    reopened = set_task_checkbox(done, "T002", False)
    assert "- [ ] T002 [FR-002] Two\r\n" in reopened
    with pytest.raises(HelixError, match="exactly once"):
        set_task_checkbox("No tasks here\n", "T001", True)


def test_set_task_checkbox_ignores_commented_examples_when_counting_matches() -> None:
    example = "<!--\n- [ ] T001 [FR-001] Example\n-->\n"
    task = "- [ ] T001 [FR-001] Real task\n"
    with pytest.raises(HelixError, match="found 0"):
        set_task_checkbox(example, "T001", True)
    assert set_task_checkbox(example + task, "T001", True) == example + task.replace("[ ]", "[x]")
    with pytest.raises(HelixError, match="found 2"):
        set_task_checkbox(example + task + task, "T001", True)


def test_set_task_checkbox_preserves_inline_comments_and_their_brackets() -> None:
    prefix = "<!-- [ ] example -->  - ["
    suffix = "] T001 [FR-001] Real <!-- detail --> task"
    text = prefix + " " + suffix
    done = set_task_checkbox(text, "T001", True)
    assert done == prefix + "x" + suffix
    assert parse_tasks(done)[0][0].done
    assert set_task_checkbox(done, "T001", False) == text


def test_parse_gates_document_valid_and_schema_errors() -> None:
    good = {
        "schema_version": 2,
        "gates": [
            {
                "id": "tests",
                "command": "python -m pytest -q --junitxml=.spechelix/changes/c/evidence/reports/tests.xml",
                "acceptance": ["AC-001.1"],
                "report": {"format": "junit-xml", "path": "evidence/reports/tests.xml"},
            },
            {
                "id": "lint",
                "command": "python lint_gate.py",
                "acceptance": ["AC-001.2"],
                "description": "Lint",
                "timeout": 30,
                "report": {"format": "spechelix-json", "path": "evidence/reports/lint.json"},
            },
        ],
    }
    gates, issues = parse_gates_document(good)
    assert issues == []
    assert [g.id for g in gates] == ["tests", "lint"]
    assert gates[1].timeout == 30 and gates[1].description == "Lint"
    assert gates[0].report_format == "junit-xml" and gates[0].report_path == "evidence/reports/tests.xml"
    assert gates[1].report_format == "spechelix-json" and gates[1].report_path == "evidence/reports/lint.json"

    bad = {
        "schema_version": 1,
        "unexpected": True,
        "gates": [
            "not an object",
            {"id": "tests", "command": "x", "acceptance": ["AC-1"], "extra": 1, "report": {"format": "spechelix-json", "path": "evidence/reports/t.json"}},
            {"id": "tests", "command": "y", "acceptance": ["AC-1"], "report": {"format": "spechelix-json", "path": "evidence/reports/t.json"}},
            {"id": "bad id", "command": "y", "acceptance": ["AC-1"], "report": {"format": "spechelix-json", "path": "evidence/reports/t.json"}},
            {"id": "empty", "command": "  ", "acceptance": ["AC-1"], "report": {"format": "spechelix-json", "path": "evidence/reports/t.json"}},
            {"id": "noac", "command": "x", "acceptance": [], "report": {"format": "spechelix-json", "path": "evidence/reports/t.json"}},
            {"id": "dupac", "command": "x", "acceptance": ["AC-1", "AC-1"], "report": {"format": "spechelix-json", "path": "evidence/reports/t.json"}},
            {"id": "bools", "command": "x", "acceptance": ["AC-1"], "timeout": True, "report": {"format": "spechelix-json", "path": "evidence/reports/t.json"}},
            {"id": "noreport", "command": "x", "acceptance": ["AC-1"]},
            {"id": "badfmt", "command": "x", "acceptance": ["AC-1"], "report": {"format": "xml", "path": "evidence/reports/x.xml"}},
            {"id": "badpath", "command": "x", "acceptance": ["AC-1"], "report": {"format": "junit-xml", "path": "../outside.xml"}},
            {"id": "outside-evidence", "command": "x", "acceptance": ["AC-1"], "report": {"format": "junit-xml", "path": "reports/x.xml"}},
            {"id": "reportextra", "command": "x", "acceptance": ["AC-1"], "report": {"format": "junit-xml", "path": "evidence/reports/x.xml", "extra": True}},
            {"id": "okay", "command": "echo ok", "acceptance": ["AC-2"], "report": {"format": "spechelix-json", "path": "evidence/reports/okay.json"}},
        ],
    }
    gates, issues = parse_gates_document(bad)
    joined = "\n".join(issues).lower()
    for needle in (
        "unknown top-level",
        "schema_version must be 2",
        "unknown field",
        "duplicate gate id",
        "command",
        "acceptance",
        "timeout",
        "report is required",
        "report.format",
        "report.path",
        "unknown report field",
    ):
        assert needle.lower() in joined, (needle, issues)
    assert [g.id for g in gates] == ["okay"]
    assert parse_gates_document([]) == ([], ["gates.json must be a JSON object."])
    assert parse_gates_document({"schema_version": 2, "gates": "no"})[1]
    legacy = parse_gates_document(
        {"schema_version": 1, "gates": [{"id": "tests", "command": "true", "acceptance": ["AC-1"]}]}
    )
    assert legacy[0] == []
    assert any("schema_version must be 2" in issue for issue in legacy[1])
    assert any("report is required" in issue for issue in legacy[1])


def test_templates_do_not_create_phantom_requirements_after_fill_instructions() -> None:
    raw_delta = delta_template("auth")
    spec, issues = parse_delta(raw_delta, "auth")
    assert spec.requirements() == ()
    assert any("no requirements" in issue.lower() for issue in issues)
    assert parse_canonical(raw_delta, "auth")[1]  # not accidentally a canonical spec

    for track in ("light", "standard", "deep"):
        prop = proposal_template("Demo", track)
        sections = extract_h2_sections(prop)
        assert "why" in sections and "what changes" in sections
        if track in {"standard", "deep"}:
            assert "alternatives considered" in sections
        if track == "deep":
            assert "non-goals" in sections
        if track != "light":
            design = design_template("Demo", track)
            dsections = extract_h2_sections(design)
            for heading in ("approach", "risks", "verification strategy"):
                assert heading in dsections
            assert ("rollback" in dsections) is (track == "deep")
    assert json.loads(gates_json()) == {"schema_version": 2, "gates": []}
    skill = skill_markdown()
    assert skill.startswith("---\nname: spechelix\n")
    assert "spechelix prove" in skill and "spechelix review" in skill


def test_fingerprint_changes_with_inputs_and_ignores_spechelix_and_task_boxes(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("fp", "Fingerprint", track="light", capabilities=["auth"], author="Alice")
    base = cdir(root, "fp")
    manifest = svc.ws.read_manifest(base)
    first = compute_fingerprint(root, base, manifest)
    second = compute_fingerprint(root, base, manifest)
    assert first.digest == second.digest and len(first.digest) == 64
    assert first.code_digest == second.code_digest

    # Task checkbox changes are intentionally excluded.
    tasks = base / "tasks.md"
    tasks.write_text(tasks.read_text(encoding="utf-8") + "\n- [ ] T001 [FR-001] x\n", encoding="utf-8")
    after_tasks = compute_fingerprint(root, base, manifest)
    assert after_tasks.digest == first.digest

    # Evidence files under .spechelix never affect the source fingerprint.
    write_evidence = base / "evidence" / "gates" / "tests" / "dummy.json"
    write_evidence.parent.mkdir(parents=True, exist_ok=True)
    write_evidence.write_text("{}", encoding="utf-8")
    assert compute_fingerprint(root, base, manifest).digest == first.digest

    # Code, proposal, and gates changes do change it.
    (root / "src.py").write_text("x = 1\n", encoding="utf-8")
    after_code = compute_fingerprint(root, base, manifest)
    assert after_code.digest != first.digest
    assert after_code.code_digest != first.code_digest
    (root / "src.py").write_text("x = 2\n", encoding="utf-8")
    assert compute_fingerprint(root, base, manifest).digest != after_code.digest

    proposal = base / "proposal.md"
    proposal.write_text(proposal.read_text(encoding="utf-8") + "extra\n", encoding="utf-8")
    after_proposal = compute_fingerprint(root, base, manifest)
    assert after_proposal.digest not in {first.digest, after_code.digest}


def test_list_source_files_respects_gitignore_and_excludes_spechelix(tmp_path: Path) -> None:
    root = tmp_path / "gitrepo"
    root.mkdir()
    (root / ".gitignore").write_text("ignored.txt\nbuild/\n", encoding="utf-8")
    (root / "keep.py").write_text("x = 1\n", encoding="utf-8")
    (root / "ignored.txt").write_text("nope\n", encoding="utf-8")
    (root / "build").mkdir()
    (root / "build" / "out.txt").write_text("nope\n", encoding="utf-8")
    (root / ".spechelix").mkdir()
    (root / ".spechelix" / "config.json").write_text("{}", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "keep.py", ".gitignore"], cwd=root, check=True)
    files = list_source_files(root)
    assert files == [".gitignore", "keep.py"]


def test_list_source_files_fallback_excludes_caches_and_venv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import spechelix.fingerprint as fingerprint_module

    monkeypatch.setattr(fingerprint_module, "_is_git_repo", lambda _root: False)
    root = tmp_path / "nogit"
    (root / ".spechelix").mkdir(parents=True)
    (root / ".spechelix" / "config.json").write_text("{}", encoding="utf-8")
    (root / ".venv").mkdir()
    (root / ".venv" / "x.py").write_text("x", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.js").write_text("x", encoding="utf-8")
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "cache.pyc").write_bytes(b"x")
    assert list_source_files(root) == ["main.py"]
