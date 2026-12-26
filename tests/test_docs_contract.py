"""Deterministic release/docs consistency checks (no network, no text snapshots).

These tests only assert facts that must stay in sync at release time: package
version, required release records, raw log numbers, preserved red-team failures,
forbidden unsupported claims, and local markdown links.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from spechelix import __version__

ROOT = Path(__file__).resolve().parents[1]
MAIN_TEST_COUNT = 135
DOCS_TEST_COUNT = 5
EXPECTED_TEST_COUNT = MAIN_TEST_COUNT + DOCS_TEST_COUNT


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _markdown_targets(text: str) -> list[str]:
    targets: list[str] = []
    for match in re.finditer(r"\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", text):
        target = match.group(1).strip("<>")
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        targets.append(target.split("#", 1)[0])
    return targets


def test_versions_and_release_records_are_consistent() -> None:
    pyproject = tomllib.loads(_read("pyproject.toml"))
    assert pyproject["project"]["version"] == __version__
    readme = _read("README.md")
    assert f"当前版本：v{__version__}" in readme  # noqa: RUF001 - literal README punctuation
    changelog = _read("CHANGELOG.md")
    versions = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.M)
    assert versions[:1] == [__version__], versions[:3]
    assert all(v in versions for v in ("0.1.0", "0.2.0", "0.3.0", "0.4.0"))
    release_notes = ROOT / "docs" / "releases" / f"{__version__}.md"
    assert release_notes.is_file()
    assert f"v{__version__}" in release_notes.read_text(encoding="utf-8")
    for name in ("release-evidence.md", "roadmap.md", "final-report.md"):
        assert (ROOT / "docs" / name).is_file()
    assert (ROOT / "CONTRIBUTORS.md").is_file()


def test_raw_logs_and_documented_test_count_and_coverage_agree() -> None:
    pytest_log = _read("research/evaluation/logs/iteration3-pytest.txt")
    passed = re.search(r"(\d+) passed", pytest_log)
    coverage = re.search(r"Total coverage: (\d+\.\d+)%", pytest_log)
    assert passed is not None and int(passed.group(1)) == MAIN_TEST_COUNT, pytest_log[-400:]
    assert " failed" not in pytest_log
    assert coverage is not None and float(coverage.group(1)) >= 85.0
    coverage_text = f"{coverage.group(1)}%"
    assert "All checks passed!" in _read("research/evaluation/logs/iteration3-ruff.txt")
    build_log = _read("research/evaluation/logs/iteration3-build.txt")
    assert f"spechelix-{__version__}.tar.gz" in build_log and f"spechelix-{__version__}-py3-none-any.whl" in build_log
    wheel = ROOT / "dist" / f"spechelix-{__version__}-py3-none-any.whl"
    sdist = ROOT / "dist" / f"spechelix-{__version__}.tar.gz"
    assert wheel.is_file() and sdist.is_file()
    smoke = _read("research/evaluation/logs/iteration3-wheel-smoke.txt")
    assert f"SpecHelix {__version__}" in smoke
    example_log = _read("research/evaluation/logs/iteration3-example.txt")
    assert "Ran 13 tests" in example_log and '"ok": true' in example_log
    evidence = _read("docs/release-evidence.md")
    readme = _read("README.md")
    assert coverage_text in evidence and coverage_text in readme
    assert f"{EXPECTED_TEST_COUNT} 项" in readme or f"{EXPECTED_TEST_COUNT} passed" in readme
    assert str(EXPECTED_TEST_COUNT) in evidence
    assert f"spechelix-{__version__}-py3-none-any.whl" in evidence


def test_claim_evidence_index_names_commands_logs_and_honest_limits() -> None:
    evidence = _read("docs/release-evidence.md")
    for phrase in (
        "pytest",
        "ruff",
        "python -m build",
        "iteration3-pytest.txt",
        "iteration3-ruff.txt",
        "iteration3-build.txt",
        "iteration3-wheel-smoke.txt",
        "iteration3-example.txt",
        "Windows",
        "3.12.10",
        "未运行",
        "主控自测",
        "独立复评",
    ):
        assert phrase in evidence, phrase
    # Every core claim must point to a real test module or log.
    for test_ref in (
        "tests/test_iteration2.py",
        "tests/test_integrity_iter2.py",
        "tests/test_compatibility_iter3.py",
        "tests/test_reporting.py",
        "tests/test_docs_contract.py",
    ):
        assert (ROOT / test_ref).is_file()
        assert test_ref in evidence, test_ref
    # Prior red-team results are preserved, including failures.
    for name in (
        "baseline-red-team-review.md",
        "iteration1-red-team-review.md",
        "iteration2-red-team-review.md",
    ):
        path = ROOT / "research/evaluation" / name
        assert path.is_file()
        assert "未通过" in path.read_text(encoding="utf-8")


def test_roadmap_and_contributors_state_non_claims_and_team_roles() -> None:
    roadmap = _read("docs/roadmap.md")
    for topic in ("RED→GREEN", "变异探针", "撤销", "自动", "身份", "跨平台"):
        assert topic in roadmap
    assert "未在 v0.4.0 实现" in roadmap or "均未在 v0.4.0 实现" in roadmap
    contributors = _read("CONTRIBUTORS.md")
    for agent in (
        "scout-openspec",
        "scout-speckit",
        "scout-superpowers",
        "scout-landscape",
        "architect-a",
        "architect-b",
        "architect-c",
        "architect-d",
        "architect-e",
        "red-team",
    ):
        assert agent in contributors, agent
    assert "AI" in contributors and "不是独立人类审计" in contributors


def test_release_docs_make_no_unsupported_claims_and_local_links_resolve() -> None:
    claimed_sources = [
        "README.md",
        "docs/final-report.md",
        "docs/releases/0.4.0.md",
        "docs/release-evidence.md",
        "docs/roadmap.md",
        "CONTRIBUTORS.md",
    ]
    forbidden = (
        "世界级已达成",
        "排名行业第一",
        "已实现跨平台",
        "RED 已验证",
        "RED 已证明",
        "测试有效性已证明",
        "已通过验收",
        "已达成世界级",
    )
    for rel in claimed_sources:
        text = _read(rel)
        for phrase in forbidden:
            assert phrase not in text, (rel, phrase)
    for phase_result in ("docs/iterations/01-result.md", "docs/iterations/02-result.md"):
        assert "未通过" in _read(phase_result), phase_result
    for rel in (
        "README.md",
        "docs/final-report.md",
        "docs/release-evidence.md",
        "docs/roadmap.md",
        "CONTRIBUTORS.md",
        "docs/releases/0.4.0.md",
    ):
        for target in _markdown_targets(_read(rel)):
            if not target or target.startswith("data:"):
                continue
            resolved = (ROOT / rel).parent / target
            assert resolved.exists(), (rel, target)
