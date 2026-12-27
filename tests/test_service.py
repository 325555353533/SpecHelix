from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import (
    cdir,
    finish_reviews,
    populate_single,
    set_tasks,
    write_utf8,
)

from spechelix import SCHEMA_VERSION
from spechelix.errors import (
    ArchiveBlockedError,
    HelixError,
    NotInitializedError,
)
from spechelix.service import SpecHelix
from spechelix.specs import parse_canonical


def _codes(report: object) -> set[str]:
    return {issue.code for issue in report.errors}  # type: ignore[attr-defined]


# --------------------------------------------------------------------- init / workspace


def test_load_uninitialized_workspace_fails_cleanly(tmp_path: Path) -> None:
    with pytest.raises(NotInitializedError, match="not initialized"):
        SpecHelix.load(tmp_path)


def test_init_creates_files_adapters_and_managed_agents_block(tmp_path: Path) -> None:
    root = tmp_path / "myrepo"
    svc = SpecHelix.init(root, project="My Project", default_track="light", agent="all")
    ws = svc.ws
    assert ws.project == "My Project"
    assert ws.default_track == "light"
    assert ws.adapters == ["claude", "codex", "cursor", "generic"]
    assert (root / ".spechelix" / "config.json").is_file()
    assert (root / ".spechelix" / "constitution.md").read_text(encoding="utf-8").startswith(
        "# Constitution — My Project"
    )
    assert "evidence-gated" in (root / "AGENTS.md").read_text(encoding="utf-8")
    assert (root / ".spechelix" / "skills" / "spechelix" / "SKILL.md").is_file()
    assert (root / ".claude" / "skills" / "spechelix" / "SKILL.md").is_file()
    assert (root / ".agents" / "skills" / "spechelix" / "SKILL.md").is_file()
    cursor = (root / ".cursor" / "rules" / "spechelix.mdc").read_text(encoding="utf-8")
    assert cursor.startswith("---\ndescription:") and "alwaysApply: false" in cursor
    config = json.loads((root / ".spechelix" / "config.json").read_text(encoding="utf-8"))
    assert config["schema_version"] == SCHEMA_VERSION
    assert config["adapters"] == ["claude", "codex", "cursor", "generic"]


def test_init_second_run_requires_force_and_preserves_user_content(svc: SpecHelix) -> None:
    root = svc.root
    agents_path = root / "AGENTS.md"
    agents_path.write_text("# Team rules\n\nKeep this custom preamble.\n\n" + agents_path.read_text(encoding="utf-8"), encoding="utf-8")
    constitution = root / ".spechelix" / "constitution.md"
    constitution.write_text("# Custom constitution\n\nDo not overwrite me.\n", encoding="utf-8")
    skill = root / ".spechelix" / "skills" / "spechelix" / "SKILL.md"
    skill.write_text("user modified", encoding="utf-8")

    with pytest.raises(HelixError, match="already initialized"):
        SpecHelix.init(root)

    refreshed = SpecHelix.init(root, agent="claude", force=True)
    assert refreshed.ws.adapters == ["claude", "generic"]
    assert constitution.read_text(encoding="utf-8") == "# Custom constitution\n\nDo not overwrite me.\n"
    text = agents_path.read_text(encoding="utf-8")
    assert text.count("<!-- spechelix:begin") == 1
    assert "Keep this custom preamble." in text
    assert "evidence-gated SDD" in text
    assert (root / ".claude" / "skills" / "spechelix" / "SKILL.md").is_file()
    assert "SpecHelix" in skill.read_text(encoding="utf-8")


def test_init_rejects_bad_agent_and_preserves_malformed_agents_block(tmp_path: Path) -> None:
    with pytest.raises(HelixError, match="Agent adapter"):
        SpecHelix.init(tmp_path / "x", agent="unknown")
    root = tmp_path / "broken"
    root.mkdir()
    (root / "AGENTS.md").write_text("# Rules\n<!-- spechelix:begin -->\npartial\n", encoding="utf-8")
    with pytest.raises(HelixError, match="malformed"):
        SpecHelix.init(root, agent="all")
    assert (root / "AGENTS.md").read_text(encoding="utf-8").endswith("partial\n")
    assert list(root.iterdir()) == [root / "AGENTS.md"]


@pytest.mark.parametrize(
    "markers",
    [
        "<!-- spechelix:begin -->\nKeep this team rule.\n<!-- spechelix:begin -->\n<!-- spechelix:end -->",
        "<!-- spechelix:begin -->\n<!-- spechelix:end -->\n<!-- spechelix:end -->",
        "<!-- spechelix:end -->\n<!-- spechelix:begin -->",
        "<!-- spechelix:begin\nKeep this team rule.\n<!-- spechelix:end -->",
        "<!-- spechelix:beginning -->\nKeep this team rule.\n<!-- spechelix:end -->",
    ],
    ids=["extra-begin", "extra-end", "reversed", "truncated-begin", "similar-prefix"],
)
def test_init_force_rejects_ambiguous_markers_before_refreshing_files(
    svc: SpecHelix, markers: str
) -> None:
    root = svc.root
    (root / "AGENTS.md").write_text(markers, encoding="utf-8")
    skill = root / ".spechelix" / "skills" / "spechelix" / "SKILL.md"
    skill.write_bytes(b"Local skill text")
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises(HelixError, match="malformed"):
        SpecHelix.init(root, agent="all", force=True)
    assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_init_force_preserves_user_text_around_managed_block(tmp_path: Path) -> None:
    path = tmp_path / "AGENTS.md"
    original = b"# Team rules  \r\n\r\nKeep trailing spaces.  "
    path.write_bytes(original)
    SpecHelix.init(tmp_path)
    assert path.read_bytes().startswith(original + b"\r\n\r\n<!-- spechelix:begin")
    suffix = b"\r\n\r\nTeam notes without final newline"
    path.write_bytes(original + b"\r\n<!-- spechelix:begin -->\r\nOld block\r\n<!-- spechelix:end -->" + suffix)
    SpecHelix.init(tmp_path, force=True)
    refreshed = path.read_bytes()
    assert refreshed.startswith(original + b"\r\n<!-- spechelix:begin")
    assert refreshed.endswith(b"<!-- spechelix:end -->" + suffix)
    assert b"Old block" not in refreshed and b"evidence-gated SDD" in refreshed
    assert b"\n" not in refreshed.replace(b"\r\n", b"")


def test_init_recreates_missing_config_without_overwriting_constitution(svc: SpecHelix) -> None:
    helix = svc.root / ".spechelix"
    constitution = helix / "constitution.md"
    original = b"# Team constitution\r\n\r\nKeep these invariants."
    constitution.write_bytes(original)
    (helix / "config.json").unlink()
    SpecHelix.init(svc.root, force=True)
    assert (helix / "config.json").is_file()
    assert constitution.read_bytes() == original


def test_init_force_appends_missing_agents_block(tmp_path: Path) -> None:
    root = tmp_path / "plain"
    root.mkdir()
    (root / "AGENTS.md").write_text("# Existing rules\n\nBe kind.\n", encoding="utf-8")
    SpecHelix.init(root)
    text = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert text.startswith("# Existing rules\n\nBe kind.")
    assert text.count("<!-- spechelix:begin") == 1
    SpecHelix.init(root, force=True)
    assert (root / "AGENTS.md").read_text(encoding="utf-8").count("<!-- spechelix:begin") == 1


# --------------------------------------------------------------------- new / templates


@pytest.mark.parametrize("track", ["light", "standard", "deep"])
def test_new_creates_track_appropriate_templates(svc: SpecHelix, track: str) -> None:
    report = svc.new_change(f"change-{track}", "Add expiring session", track=track, capabilities=["auth"], author="Alice")
    base = cdir(svc.root, report.id)
    assert report.phase == "draft"
    assert report.track == track
    assert (base / "change.json").is_file()
    assert (base / "proposal.md").is_file()
    assert (base / "tasks.md").is_file()
    assert (base / "gates.json").is_file()
    assert (base / "specs" / "auth" / "spec.md").is_file()
    assert (base / "design.md").is_file() is (track != "light")
    manifest = json.loads((base / "change.json").read_text(encoding="utf-8"))
    assert manifest["baseline"] == {"auth": None}
    assert manifest["history"][0]["event"] == "created"
    if track == "deep":
        assert "## Non-Goals" in (base / "proposal.md").read_text(encoding="utf-8")
        assert "## Rollback" in (base / "design.md").read_text(encoding="utf-8")
    assert not (base / "specs" / "auth" / "evidence").exists()


def test_new_validates_identifiers_and_duplicates(svc: SpecHelix) -> None:
    with pytest.raises(HelixError, match="kebab-case"):
        svc.new_change("Bad_ID", "title", track="light")
    with pytest.raises(HelixError, match="kebab-case"):
        svc.new_change("../escape", "title", track="light")
    with pytest.raises(HelixError, match="Title"):
        svc.new_change("valid-id", "   ", track="light")
    with pytest.raises(HelixError, match="Capability"):
        svc.new_change("valid-id", "title", track="light", capabilities=["Bad Cap"])
    with pytest.raises(HelixError, match="Track"):
        svc.new_change("valid-id", "title", track="extreme")
    svc.new_change("dup", "First", track="light", capabilities=["auth"], author="Alice")
    with pytest.raises(HelixError, match="already exists"):
        svc.new_change("dup", "Second", track="light")
    with pytest.raises(HelixError, match="between 1 and 12"):
        svc.new_change("too-many", "title", track="light", capabilities=[f"cap-{i}" for i in range(13)])


def test_new_multiple_capabilities_and_default_track(svc: SpecHelix) -> None:
    ws = svc.ws
    ws.config["default_track"] = "deep"
    report = svc.new_change("multi", "Touch auth and billing", capabilities=["auth", "billing", "auth"], author="Alice")
    assert report.track == "deep"
    assert report.requirements == ()
    base = cdir(svc.root, "multi")
    assert (base / "specs" / "auth" / "spec.md").is_file()
    assert (base / "specs" / "billing" / "spec.md").is_file()
    manifest = json.loads((base / "change.json").read_text(encoding="utf-8"))
    assert manifest["baseline"] == {"auth": None, "billing": None}


def test_new_records_existing_canonical_hash_in_baseline(svc: SpecHelix) -> None:
    canonical = svc.ws.canonical_path("auth")
    canonical.parent.mkdir(parents=True, exist_ok=True)
    canonical.write_text("# Capability: auth\n\n## Requirements\n\nNo active requirements.\n", encoding="utf-8")
    svc.new_change("baseline-test", "Title", track="light", capabilities=["auth"], author="Alice")
    manifest = json.loads((cdir(svc.root, "baseline-test") / "change.json").read_text(encoding="utf-8"))
    import hashlib

    assert manifest["baseline"]["auth"] == hashlib.sha256(canonical.read_bytes()).hexdigest()


# --------------------------------------------------------------------- lifecycle by track


def test_light_track_phases_trace_archive_and_documentation(svc: SpecHelix) -> None:
    root = svc.root
    svc.new_change("fix-copy", "Fix error copy", track="light", capabilities=["messages"], author="Alice")
    base = cdir(root, "fix-copy")
    populate_single(svc, "fix-copy", track="light", capability="messages", script="light_check.py", script_code="print('ok')\n")
    # tasks file still has empty template? populate_single wrote one open task.
    assert svc.check("fix-copy")[0].phase == "planned"

    report = svc.check("fix-copy")[0]
    assert report.canonical_ready is True
    assert {"open-tasks", "review-required", "missing-design"} & _codes(report) == {"open-tasks"}
    # no review for light, but gates still missing: gate errors and open task
    assert "gate-not-run" in _codes(report)

    set_tasks(svc, "fix-copy", ("T001",))
    report = svc.check("fix-copy")[0]
    assert report.phase == "implemented"
    assert not report.verified
    assert "review-required" not in _codes(report)

    result = svc.prove("fix-copy")
    assert result["passed"] is True
    report = svc.check("fix-copy")[0]
    assert report.phase == "verified" and report.verified and report.can_archive
    assert report.next_steps == ["All checks pass. Archive with: spechelix archive fix-copy"]

    trace = svc.trace("fix-copy")
    req = trace["requirements"][0]
    assert req["id"] == "FR-001" and req["operation"] == "ADDED"
    assert req["tasks"][0]["id"] == "T001" and req["tasks"][0]["done"] is True
    ac = req["acceptance"][0]
    assert ac["coverage"] == "passed"
    assert ac["gates"][0]["gate"] == "tests"
    assert ac["gates"][0]["state"] == "passed"
    assert ac["gates"][0]["evidence_path"].startswith("evidence/gates/tests/")

    result = svc.archive("fix-copy")
    assert result["change_id"] == "fix-copy"
    archive_dir = root / result["archive_path"]
    assert archive_dir.is_dir()
    assert not base.exists()
    canonical = svc.ws.canonical_path("messages").read_text(encoding="utf-8")
    spec, issues = parse_canonical(canonical, "messages")
    assert issues == []
    assert [r.id for r in spec.requirements] == ["FR-001"]
    manifest = json.loads((archive_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["specs_before"] == {"messages": None}
    assert manifest["specs_after"] == {"messages": result["specs_after"]["messages"]}
    assert manifest["acceptance_covered"] == ["AC-001.1"]
    assert "artifacts" in manifest and "change.json" in manifest["artifacts"]
    assert svc.status()["archived_count"] == 1
    with pytest.raises(HelixError, match="already exists"):
        svc.new_change("fix-copy", "Reuse id", track="light")


def test_standard_requires_independent_review_and_records_decisions(svc: SpecHelix) -> None:
    svc.new_change("add-login", "Session login", track="standard", capabilities=["auth"], author="Alice")
    populate_single(svc, "add-login", track="standard")
    set_tasks(svc, "add-login")
    assert svc.prove("add-login")["passed"] is True
    report = svc.check("add-login")[0]
    assert report.phase == "implemented"
    assert "review-required" in _codes(report)
    assert not report.can_archive
    with pytest.raises(ArchiveBlockedError) as excinfo:
        svc.archive("add-login")
    assert excinfo.value.report.id == "add-login"
    assert svc.ws.canonical_path("auth").exists() is False

    with pytest.raises(HelixError, match="cannot be the change author"):
        svc.record_review("add-login", reviewer="alice", mode="independent", verdict="pass", notes="self review")
    svc.record_review(
        "add-login",
        reviewer="Bob Reviewer",
        mode="independent",
        verdict="changes-requested",
        notes="Missing boundary test for an exactly-expired token.",
    )
    report = svc.check("add-login")[0]
    assert "review-changes-requested" in _codes(report)
    svc.record_review(
        "add-login",
        reviewer="Bob Reviewer",
        mode="independent",
        verdict="pass",
        notes="Boundary scenario checked; all ACs covered; residual risk is test oracle quality.",
    )
    report = svc.check("add-login")[0]
    assert report.verified and report.can_archive
    assert {r.verdict for r in report.reviews if r.fresh} == {"changes-requested", "pass"}
    svc.archive("add-login")
    assert svc.check() == []
    assert "FR-001" in svc.ws.canonical_path("auth").read_text(encoding="utf-8")


def test_deep_requires_non_goals_rollback_and_adversarial_review(svc: SpecHelix) -> None:
    svc.new_change("migrate-auth", "Migrate auth storage", track="deep", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "migrate-auth",
        track="deep",
        omit_proposal=("Non-Goals",),
        omit_design=("Rollback",),
    )
    report = svc.check("migrate-auth")[0]
    assert "missing-proposal-section" in _codes(report)
    assert "missing-design-section" in _codes(report)
    assert report.phase == "draft"

    populate_single(svc, "migrate-auth", track="deep")
    set_tasks(svc, "migrate-auth")
    assert svc.prove("migrate-auth")["passed"] is True

    # Only independent review: deep still needs adversarial.
    svc.record_review(
        "migrate-auth",
        reviewer="Bob Reviewer",
        mode="independent",
        verdict="pass",
        notes="Spec compliance and implementation checked.",
    )
    report = svc.check("migrate-auth")[0]
    assert "review-required" in _codes(report)
    assert report.phase == "implemented"

    svc.record_review(
        "migrate-auth",
        reviewer="Carol Adversary",
        mode="adversarial",
        verdict="pass",
        notes="Tried rollback loss, duplicate sessions, and boundary expiry; all handled.",
    )
    report = svc.check("migrate-auth")[0]
    assert report.verified, [issue.to_dict() for issue in report.errors]
    svc.archive("migrate-auth")
    assert svc.doctor()["ok"] is True


def test_phase_progression_draft_specified_planned_in_progress_implemented_verified(svc: SpecHelix) -> None:
    svc.new_change("phases", "Track phase transitions", track="standard", capabilities=["auth"], author="Alice")
    base = cdir(svc.root, "phases")
    assert svc.check("phases")[0].phase == "draft"
    # Fill proposal + delta only; design and tasks are still missing.
    populate_single(svc, "phases", track="standard")
    (base / "design.md").unlink()
    write_utf8(base / "tasks.md", "# Tasks\n")
    assert svc.check("phases")[0].phase == "specified"
    populate_single(svc, "phases", track="standard")
    assert svc.check("phases")[0].phase == "planned"
    svc.set_task("phases", "T001", done=True)
    assert svc.check("phases")[0].phase == "implemented"
    svc.prove("phases")
    finish_reviews(svc, "phases", track="standard")
    assert svc.check("phases")[0].phase == "verified"


def test_in_progress_phase_with_second_open_task(svc: SpecHelix) -> None:
    svc.new_change("two-steps", "Two tasks", track="standard", capabilities=["auth"], author="Alice")
    populate_single(
        svc,
        "two-steps",
        track="standard",
        tasks_text=(
            "# Tasks: two-steps\n\n"
            "- [ ] T001 [FR-001] First slice\n"
            "- [ ] T002 [FR-001] Second slice\n"
        ),
    )
    svc.set_task("two-steps", "T001", done=True)
    report = svc.check("two-steps")[0]
    assert report.phase == "in_progress"
    assert "open-tasks" in _codes(report)
    report = svc.set_task("two-steps", "T001", done=False)
    assert report.phase == "planned"
    with pytest.raises(HelixError, match="Invalid task id"):
        svc.set_task("two-steps", "bad", done=True)
    with pytest.raises(HelixError, match="exactly once"):
        svc.set_task("two-steps", "T999", done=True)
