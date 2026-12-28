"""Inputs that can change a check result independently of the source digest.

Capture only files consumed by evaluation. Use this observation within one
attempt and discard it afterwards. Never store it in proof or review records.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

from .artifacts import parse_gates_document
from .errors import HelixError
from .util import sha256_file
from .workspace import Workspace


def _change_files(directory: Path) -> Iterator[Path]:
    for name in ("change.json", "proposal.md", "design.md", "tasks.md", "gates.json"):
        yield directory / name

    # Include files parsed before the fingerprint is bound, even if parsing fails.
    specs = directory / "specs"
    if specs.is_dir():
        for entry in specs.iterdir():
            if not entry.name.startswith("."):
                yield entry
                if entry.is_dir():
                    yield entry / "spec.md"

    evidence = directory / "evidence"
    yield from (evidence / "reviews").glob("*.json")
    gates_file = directory / "gates.json"
    if not gates_file.is_file():
        return
    try:
        raw = json.loads(gates_file.read_text(encoding="utf-8"))
    except ValueError:
        # The evaluator reports invalid gates. The file itself is still observed.
        return
    gates, _ = parse_gates_document(raw)
    for gate in gates:
        yield directory / gate.report_path
        folder = evidence / "gates" / gate.id
        # Evaluation selects the last record in lexical order, not the latest mtime.
        latest = max((f for f in folder.glob("*.json") if f.is_file()), default=None)
        if latest is not None:
            yield latest


def observe_check_inputs(workspace: Workspace, ids: list[str]) -> dict[str, str | None]:
    """Return a transient read set separate from the v2 evidence fingerprint."""
    observed: dict[str, str | None] = {}

    def observe(path: Path) -> None:
        name = path.relative_to(workspace.root).as_posix()
        if path.is_file():
            observed[name] = sha256_file(path)
        else:
            observed[name] = "directory" if path.is_dir() else None

    for path in workspace.canonical_spec_paths():
        observe(path)
    for cid in ids:
        directory = workspace.changes_dir / cid
        if directory.resolve() != directory:
            raise HelixError("Expected an active change in this workspace.")
        for path in _change_files(directory):
            observe(path)
    return observed
