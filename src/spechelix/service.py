"""High-level SpecHelix operations behind a small, testable facade."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION, __version__
from .artifacts import parse_gates_document, set_task_checkbox
from .errors import ArchiveBlockedError, HelixError
from .evaluation import evaluate_change
from .fingerprint import POLICY_VERSION, compute_fingerprint
from .models import (
    REVIEW_MODES,
    VERDICTS,
    ChangeManifest,
    ChangeReport,
    Gate,
)
from .specs import (
    CanonicalSpec,
    merge_delta,
    parse_canonical,
    parse_delta,
    render_canonical,
)
from .templates import delta as delta_template
from .templates import design as design_template
from .templates import gates_json
from .templates import proposal as proposal_template
from .templates import tasks as tasks_template
from .util import (
    atomic_write_text,
    detect_author,
    read_json,
    sha256_file,
    sha256_text,
    utc_now,
    validate_capability,
    validate_change_id,
    validate_track,
    write_json,
)
from .workspace import Workspace

_SLUG_INVALID = re.compile(r"[^a-z0-9]+")


def _safe_slug(value: str, fallback: str = "reviewer", limit: int = 24) -> str:
    slug = _SLUG_INVALID.sub("-", value.lower()).strip("-")[:limit].strip("-")
    return slug or fallback


def _dir_hashes(directory: Path, *, exclude: set[str] | None = None) -> dict[str, str]:
    excluded = exclude or set()
    hashes: dict[str, str] = {}
    if not directory.is_dir():
        return hashes
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = path.relative_to(directory).as_posix()
        if rel in excluded:
            continue
        hashes[rel] = sha256_file(path)
    return hashes


def _digest_mapping(mapping: dict[str, str]) -> str:
    canonical = json.dumps(sorted(mapping.items()), separators=(",", ":"), ensure_ascii=True)
    return sha256_text(canonical)


class SpecHelix:
    """Facade used by the CLI and integration tests.

    Construction loads an existing workspace; ``init`` creates or refreshes one.
    All state changes go through this facade so there is a single write surface.
    """

    def __init__(self, workspace: Workspace) -> None:
        self.ws = workspace

    @classmethod
    def load(cls, root: Path | str = ".") -> SpecHelix:
        return cls(Workspace.load(Path(root)))

    @classmethod
    def init(
        cls,
        root: Path | str = ".",
        *,
        project: str | None = None,
        default_track: str | None = None,
        agent: str = "generic",
        force: bool = False,
    ) -> SpecHelix:
        return cls(
            Workspace.init(
                Path(root), project=project, default_track=default_track, agent=agent, force=force
            )
        )

    @property
    def root(self) -> Path:
        return self.ws.root

    # ------------------------------------------------------------------ changes

    def new_change(
        self,
        change_id: str,
        title: str,
        *,
        track: str | None = None,
        capabilities: list[str] | None = None,
        author: str | None = None,
    ) -> ChangeReport:
        """Create a new active change with track-appropriate templates."""

        validate_change_id(change_id)
        selected_track = validate_track(track or self.ws.default_track)
        clean_title = " ".join(title.split()) if isinstance(title, str) else ""
        if not clean_title or len(clean_title) > 200:
            raise HelixError("Title must be a non-empty single line of at most 200 characters.")
        caps: list[str] = []
        for raw in capabilities or ["core"]:
            cap = validate_capability(raw)
            if cap not in caps:
                caps.append(cap)
        if not caps or len(caps) > 12:
            raise HelixError("A change must touch between 1 and 12 capabilities.")
        if change_id in self.ws.active_change_ids() or self.ws.is_archived_id(change_id):
            raise HelixError(
                f"Change id '{change_id}' already exists (active or archived). Choose a new id.",
                exit_code=2,
            )
        clean_author = (author or detect_author(self.ws.root)).strip()
        if not clean_author or len(clean_author) > 80 or "\n" in clean_author:
            raise HelixError("Author must be a single non-empty line of at most 80 characters.")

        now = utc_now()
        baseline: dict[str, str | None] = {}
        for cap in caps:
            path = self.ws.canonical_path(cap)
            baseline[cap] = sha256_file(path) if path.is_file() else None
        manifest = ChangeManifest(
            id=change_id,
            title=clean_title,
            track=selected_track,
            author=clean_author,
            created_at=now,
            baseline=dict(sorted(baseline.items())),
            history=({"at": now, "event": "created", "track": selected_track, "author": clean_author},),
        )

        self.ws.changes_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = self.ws.changes_dir / f".tmp-{change_id}-{os.getpid()}-{secrets.token_hex(4)}"
        final_dir = self.ws.changes_dir / change_id
        try:
            temp_dir.mkdir(parents=False, exist_ok=False)
            write_json(temp_dir / "change.json", manifest.to_dict())
            atomic_write_text(temp_dir / "proposal.md", proposal_template(clean_title, selected_track))
            if selected_track != "light":
                atomic_write_text(temp_dir / "design.md", design_template(clean_title, selected_track))
            atomic_write_text(temp_dir / "tasks.md", tasks_template(clean_title))
            atomic_write_text(temp_dir / "gates.json", gates_json())
            for cap in caps:
                atomic_write_text(temp_dir / "specs" / cap / "spec.md", delta_template(cap))
            if final_dir.exists():
                raise HelixError(f"Change id '{change_id}' already exists.", exit_code=2)
            os.replace(temp_dir, final_dir)
        except Exception as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            if isinstance(exc, HelixError):
                raise
            raise HelixError(f"Could not create change '{change_id}': {exc}") from exc
        return evaluate_change(self.ws, change_id)

    def check(self, change_id: str | None = None) -> list[ChangeReport]:
        """Evaluate one active change, or all active changes when omitted."""

        if change_id is not None:
            path = self.ws.change_dir(change_id)
            return [evaluate_change(self.ws, path.name)]
        return [evaluate_change(self.ws, cid) for cid in self.ws.active_change_ids()]

    def status(self) -> dict[str, Any]:
        active = self.check()
        archived: list[dict[str, Any]] = []
        if self.ws.archive_dir.is_dir():
            for folder in sorted(p for p in self.ws.archive_dir.iterdir() if p.is_dir()):
                if folder.name.startswith("."):
                    continue
                entry: dict[str, Any] = {"folder": folder.name}
                manifest_path = folder / "manifest.json"
                if manifest_path.is_file():
                    try:
                        raw = read_json(manifest_path)
                        if isinstance(raw, dict):
                            for key in ("change_id", "title", "track", "archived_at"):
                                entry[key] = raw.get(key)
                    except HelixError:
                        entry["manifest"] = "invalid"
                else:
                    entry["manifest"] = "missing"
                archived.append(entry)
        return {
            "project": self.ws.project,
            "root": str(self.ws.root),
            "schema_version": SCHEMA_VERSION,
            "default_track": self.ws.default_track,
            "capabilities": sorted(path.parent.name for path in self.ws.canonical_spec_paths()),
            "active_changes": [report.to_dict() for report in active],
            "archived_changes": archived,
            "archived_count": len(archived),
        }

    def trace(self, change_id: str) -> dict[str, Any]:
        """Build a requirement → acceptance → tasks → gates → evidence view."""

        report = self.check(change_id)[0]
        requirements: list[dict[str, Any]] = []
        for cap in sorted(report.deltas):
            delta = report.deltas[cap]
            for operation, items in (
                ("ADDED", delta.added),
                ("MODIFIED", delta.modified),
                ("REMOVED", delta.removed),
            ):
                for req in items:
                    linked_tasks = [
                        {"id": task.id, "done": task.done, "description": task.description}
                        for task in report.tasks
                        if req.id in task.requirements
                    ]
                    acceptance_rows: list[dict[str, Any]] = []
                    for acceptance in req.acceptance:
                        covering = []
                        for gate in report.gates:
                            if acceptance.id not in gate.acceptance:
                                continue
                            status = next((s for s in report.gate_statuses if s.id == gate.id), None)
                            covering.append(
                                {
                                    "gate": gate.id,
                                    "command": gate.command,
                                    "state": status.state if status else "missing",
                                    "recorded_at": status.recorded_at if status else None,
                                    "exit_code": status.exit_code if status else None,
                                    "evidence_path": status.evidence_path if status else None,
                                }
                            )
                        acceptance_rows.append(
                            {
                                "id": acceptance.id,
                                "title": acceptance.title,
                                "coverage": report.coverage.get(acceptance.id, "uncovered"),
                                "gates": covering,
                            }
                        )
                    requirements.append(
                        {
                            "id": req.id,
                            "title": req.title,
                            "operation": operation,
                            "capability": cap,
                            "statement": req.statement,
                            "acceptance": acceptance_rows,
                            "tasks": linked_tasks,
                        }
                    )
        return {
            "change": {
                "id": report.id,
                "title": report.title,
                "track": report.track,
                "author": report.author,
                "phase": report.phase,
                "verified": report.verified,
                "baseline_stale": report.baseline_stale,
            },
            "requirements": requirements,
            "reviews": [review.to_dict() for review in report.reviews],
            "issues": [issue.to_dict() for issue in report.issues],
        }

    # ------------------------------------------------------------------ tasks

    def set_task(self, change_id: str, task_id: str, *, done: bool = True) -> ChangeReport:
        cdir = self.ws.change_dir(change_id)
        self.ws.read_manifest(cdir)
        tasks_path = cdir / "tasks.md"
        if not tasks_path.is_file():
            raise HelixError(f"tasks.md is missing in change '{change_id}'.")
        text = tasks_path.read_text(encoding="utf-8")
        updated = set_task_checkbox(text, task_id, done)
        atomic_write_text(tasks_path, updated)
        return evaluate_change(self.ws, change_id)

    # ------------------------------------------------------------------ reviews

    def record_review(
        self,
        change_id: str,
        *,
        reviewer: str,
        mode: str,
        verdict: str,
        notes: str,
    ) -> dict[str, Any]:
        """Record an independent review bound to the current workspace fingerprint."""

        cdir = self.ws.change_dir(change_id)
        manifest = self.ws.read_manifest(cdir)
        clean_reviewer = (reviewer or "").strip()
        if not clean_reviewer or len(clean_reviewer) > 80 or "\n" in clean_reviewer:
            raise HelixError("Reviewer must be a single non-empty line of at most 80 characters.")
        if clean_reviewer.casefold() == manifest.author.strip().casefold():
            raise HelixError(
                "A reviewer cannot be the change author. Independent review is the whole point; ask another person or agent."
            )
        if mode not in REVIEW_MODES:
            raise HelixError(f"Review mode must be one of: {', '.join(REVIEW_MODES)}.")
        if verdict not in VERDICTS:
            raise HelixError(f"Review verdict must be one of: {', '.join(VERDICTS)}.")
        clean_notes = (notes or "").strip()
        if not clean_notes:
            raise HelixError("Review notes must be non-empty: state what was checked and any residual risk.")
        if len(clean_notes) > 12000:
            raise HelixError("Review notes are too long (limit 12000 characters).")

        fp = compute_fingerprint(self.ws.root, cdir, manifest)
        now = datetime.now(UTC)
        recorded_at = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        record = {
            "schema_version": SCHEMA_VERSION,
            "change_id": manifest.id,
            "reviewer": clean_reviewer,
            "mode": mode,
            "verdict": verdict,
            "notes": clean_notes,
            "recorded_at": recorded_at,
            "fingerprint": fp.digest,
            "git": fp.git,
        }
        reviews_dir = cdir / "evidence" / "reviews"
        path = reviews_dir / f"{stamp}-{_safe_slug(clean_reviewer)}-{secrets.token_hex(2)}.json"
        write_json(path, record)
        return {
            "change": manifest.id,
            "reviewer": clean_reviewer,
            "mode": mode,
            "verdict": verdict,
            "fresh": True,
            "recorded_at": recorded_at,
            "evidence_path": path.relative_to(self.ws.root).as_posix(),
            "fingerprint": fp.digest,
        }

    # ------------------------------------------------------------------ rebase

    def rebase(self, change_id: str, *, reason: str) -> ChangeReport:
        """Explicitly accept the current canonical baseline after concurrent spec changes."""

        cdir = self.ws.change_dir(change_id)
        manifest = self.ws.read_manifest(cdir)
        clean_reason = (reason or "").strip()
        if not clean_reason or len(clean_reason) > 500:
            raise HelixError("Rebase requires a non-empty --reason (at most 500 characters).")
        caps: list[str] = []
        specs_dir = cdir / "specs"
        if specs_dir.is_dir():
            for entry in sorted(specs_dir.iterdir(), key=lambda p: p.name):
                if entry.is_dir() and not entry.name.startswith(".") and (entry / "spec.md").is_file():
                    validate_capability(entry.name)
                    caps.append(entry.name)
        if not caps:
            raise HelixError("No delta specs found to rebase.")
        new_baseline: dict[str, str | None] = {}
        for cap in caps:
            path = self.ws.canonical_path(cap)
            new_baseline[cap] = sha256_file(path) if path.is_file() else None
        now = utc_now()
        history = (*manifest.history, {"at": now, "event": "rebased", "reason": clean_reason, "baseline": new_baseline})
        updated = ChangeManifest(
            id=manifest.id,
            title=manifest.title,
            track=manifest.track,
            author=manifest.author,
            created_at=manifest.created_at,
            baseline=dict(sorted(new_baseline.items())),
            history=history,
            schema_version=manifest.schema_version,
        )
        self.ws.write_manifest(cdir, updated)
        return evaluate_change(self.ws, change_id)

    # ------------------------------------------------------------------ proof

    def prove(
        self,
        change_id: str,
        *,
        gate_ids: list[str] | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Execute configured verification gates and persist fingerprinted evidence.

        Returns a structured summary. Command failures are recorded as failing
        evidence and reported via ``passed: false`` rather than raised.
        """

        cdir = self.ws.change_dir(change_id)
        manifest = self.ws.read_manifest(cdir)
        gates_path = cdir / "gates.json"
        if not gates_path.is_file():
            raise HelixError("gates.json is missing. Configure at least one real verification gate.")
        try:
            raw_gates = json.loads(gates_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HelixError(f"Cannot parse gates.json: {exc}") from exc
        gates, gate_problems = parse_gates_document(raw_gates)
        if gate_problems:
            raise HelixError("Fix gates.json before running proof:\n- " + "\n- ".join(gate_problems))
        if not gates:
            raise HelixError("No verification gates are configured in gates.json.")

        active_acs: set[str] = set()
        specs_dir = cdir / "specs"
        if specs_dir.is_dir():
            for entry in sorted(specs_dir.iterdir(), key=lambda p: p.name):
                path = entry / "spec.md"
                if entry.is_dir() and path.is_file():
                    try:
                        validate_capability(entry.name)
                    except HelixError:
                        continue
                    delta, _issues = parse_delta(path.read_text(encoding="utf-8"), entry.name)
                    active_acs.update(delta.acceptance_ids())
        for gate in gates:
            unknown = [ac for ac in gate.acceptance if ac not in active_acs]
            if unknown:
                raise HelixError(
                    f"Gate '{gate.id}' maps to acceptance ids not in this change: {', '.join(unknown)}. "
                    "Fix gates.json before running proof."
                )

        by_id = {gate.id: gate for gate in gates}
        if gate_ids:
            selected: list[Gate] = []
            for gate_id in gate_ids:
                if gate_id not in by_id:
                    raise HelixError(
                        f"Unknown gate '{gate_id}'. Configured gates: {', '.join(by_id)}."
                    )
                if by_id[gate_id] not in selected:
                    selected.append(by_id[gate_id])
        else:
            selected = list(gates)
        if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 3600):
            raise HelixError("--timeout must be an integer between 1 and 3600 seconds.")

        results: list[dict[str, Any]] = []
        for gate in selected:
            effective_timeout = timeout if timeout is not None else gate.timeout
            results.append(self._prove_one(cdir, manifest, gate, effective_timeout))
        return {"change": manifest.id, "passed": all(item["passed"] for item in results), "results": results}

    def _prove_one(
        self, cdir: Path, manifest: ChangeManifest, gate: Gate, timeout: int
    ) -> dict[str, Any]:
        before = compute_fingerprint(self.ws.root, cdir, manifest)
        now = datetime.now(UTC)
        started_at = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        started_monotonic = time.monotonic()
        timed_out = False
        timed_out_message = ""
        stdout_bytes = b""
        stderr_bytes = b""
        returncode: int | None = None
        try:
            completed = subprocess.run(
                gate.command,
                cwd=self.ws.root,
                shell=True,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
            stdout_bytes = completed.stdout or b""
            stderr_bytes = completed.stderr or b""
            returncode = completed.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout_bytes = _as_bytes(exc.stdout)
            stderr_bytes = _as_bytes(exc.stderr)
            timed_out_message = f"Timed out after {timeout} seconds."
            stderr_bytes = (stderr_bytes + b"\n" + timed_out_message.encode("utf-8")).strip()
        except OSError as exc:
            stderr_bytes = f"Could not start gate command: {exc}".encode()
            returncode = 127
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        after = compute_fingerprint(self.ws.root, cdir, manifest)
        fingerprint_changed = before.digest != after.digest
        passed = returncode == 0 and not timed_out and not fingerprint_changed

        stdout_text = stdout_bytes.decode("utf-8", errors="replace")
        stderr_text = stderr_bytes.decode("utf-8", errors="replace")
        tail_limit = 4000
        evidence_dir = cdir / "evidence" / "gates" / gate.id
        evidence_path = evidence_dir / f"{stamp}-{before.digest[:8]}-{secrets.token_hex(2)}.json"
        relative_to_root = evidence_path.relative_to(self.ws.root).as_posix()
        record: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "change_id": manifest.id,
            "gate_id": gate.id,
            "command": gate.command,
            "acceptance": list(gate.acceptance),
            "started_at": started_at,
            "recorded_at": started_at,
            "duration_ms": duration_ms,
            "timeout_seconds": timeout,
            "exit_code": returncode,
            "timed_out": timed_out,
            "passed": passed,
            "fingerprint": before.digest,
            "fingerprint_after": after.digest,
            "fingerprint_changed": fingerprint_changed,
            "track": manifest.track,
            "policy_version": POLICY_VERSION,
            "code_digest": before.code_digest,
            "git": before.git,
            "output": {
                "stdout_sha256": _sha256_bytes(stdout_bytes),
                "stderr_sha256": _sha256_bytes(stderr_bytes),
                "stdout_bytes": len(stdout_bytes),
                "stderr_bytes": len(stderr_bytes),
                "stdout_lines": len(stdout_text.splitlines()),
                "stderr_lines": len(stderr_text.splitlines()),
                "stdout_tail": stdout_text[-tail_limit:],
                "stderr_tail": stderr_text[-tail_limit:],
                "stdout_tail_truncated": len(stdout_text) > tail_limit,
                "stderr_tail_truncated": len(stderr_text) > tail_limit,
            },
        }
        write_json(evidence_path, record)
        detail = "passed"
        if timed_out:
            detail = timed_out_message
        elif fingerprint_changed:
            detail = "workspace changed while the gate ran; evidence is invalid"
        elif returncode != 0:
            detail = f"exit code {returncode}"
        return {
            "gate": gate.id,
            "passed": passed,
            "exit_code": returncode,
            "timed_out": timed_out,
            "fingerprint_changed": fingerprint_changed,
            "fingerprint": before.digest,
            "duration_ms": duration_ms,
            "recorded_at": started_at,
            "evidence_path": relative_to_root,
            "detail": detail,
            "command": gate.command,
        }

    # ------------------------------------------------------------------ archive

    def archive(self, change_id: str) -> dict[str, Any]:
        """Merge a verified change into canonical specs and archive it atomically."""

        cdir = self.ws.change_dir(change_id)
        report = evaluate_change(self.ws, change_id)
        if not report.can_archive or report.errors:
            raise ArchiveBlockedError(change_id, report)
        manifest = self.ws.read_manifest(cdir)

        project_specs: dict[str, CanonicalSpec] = {}
        for path in self.ws.canonical_spec_paths():
            cap = path.parent.name
            if cap.startswith("."):
                continue
            try:
                validate_capability(cap)
            except HelixError as exc:
                raise HelixError(f"Cannot archive safely: {exc.message}", exit_code=1) from exc
            spec, spec_issues = parse_canonical(path.read_text(encoding="utf-8"), cap)
            if spec_issues:
                raise HelixError(
                    f"Cannot archive safely: canonical spec '{cap}' is invalid: {'; '.join(spec_issues)}",
                    exit_code=1,
                )
            project_specs[cap] = spec

        rendered_by_cap: dict[str, str] = {}
        for cap, delta in sorted(report.deltas.items()):
            merged, merge_issues = merge_delta(project_specs.get(cap), delta)
            if merge_issues or merged is None:
                raise HelixError(
                    "Delta merge failed unexpectedly: " + "; ".join(merge_issues), exit_code=1
                )
            project_specs[cap] = merged
            rendered_by_cap[cap] = render_canonical(merged)

        # Global uniqueness is enforced again on the effective project before any write.
        req_seen: dict[str, str] = {}
        ac_seen: dict[str, str] = {}
        for cap, spec in sorted(project_specs.items()):
            for requirement in spec.requirements:
                if requirement.id in req_seen and req_seen[requirement.id] != cap:
                    raise HelixError(
                        f"Cannot archive: requirement id {requirement.id} would exist in both "
                        f"'{req_seen[requirement.id]}' and '{cap}'.",
                        exit_code=1,
                    )
                req_seen[requirement.id] = cap
                for acceptance in requirement.acceptance:
                    if acceptance.id in ac_seen and ac_seen[acceptance.id] != cap:
                        raise HelixError(
                            f"Cannot archive: acceptance id {acceptance.id} would exist in both "
                            f"'{ac_seen[acceptance.id]}' and '{cap}'.",
                            exit_code=1,
                        )
                    ac_seen[acceptance.id] = cap

        originals: dict[str, bytes | None] = {}
        specs_before: dict[str, str | None] = {}
        specs_after: dict[str, str] = {}
        for cap, rendered in rendered_by_cap.items():
            path = self.ws.canonical_path(cap)
            if path.is_file():
                old_bytes: bytes | None = path.read_bytes()
                specs_before[cap] = _sha256_bytes(old_bytes)
            else:
                old_bytes = None
                specs_before[cap] = None
            originals[cap] = old_bytes
            specs_after[cap] = sha256_text(rendered)

        now_dt = datetime.now(UTC)
        archived_at = now_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        local_date = now_dt.astimezone().strftime("%Y-%m-%d")
        final_dir = self.ws.archive_dir / f"{local_date}-{manifest.id}"
        if final_dir.exists():
            raise HelixError(f"Archive destination already exists: {final_dir}", exit_code=1)

        artifacts = _dir_hashes(cdir)
        evidence_artifacts = {
            rel: digest for rel, digest in artifacts.items() if rel.startswith("evidence/")
        }
        operations: dict[str, list[str]] = {"added": [], "modified": [], "removed": []}
        for delta in report.deltas.values():
            operations["added"].extend(req.id for req in delta.added)
            operations["modified"].extend(req.id for req in delta.modified)
            operations["removed"].extend(req.id for req in delta.removed)
        archive_manifest: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "change_id": manifest.id,
            "title": manifest.title,
            "track": manifest.track,
            "author": manifest.author,
            "created_at": manifest.created_at,
            "archived_at": archived_at,
            "policy_version": POLICY_VERSION,
            "operations": operations,
            "acceptance_covered": sorted(
                ac for ac, state in report.coverage.items() if state == "passed"
            ),
            "specs_before": dict(sorted(specs_before.items())),
            "specs_after": dict(sorted(specs_after.items())),
            "evidence_digest": _digest_mapping(evidence_artifacts),
            "artifacts": artifacts,
        }

        moved = False
        written_caps: list[str] = []
        try:
            self.ws.archive_dir.mkdir(parents=True, exist_ok=True)
            for cap, rendered in sorted(rendered_by_cap.items()):
                atomic_write_text(self.ws.canonical_path(cap), rendered)
                written_caps.append(cap)
            if final_dir.exists():
                raise HelixError(f"Archive destination already exists: {final_dir}", exit_code=1)
            os.replace(cdir, final_dir)
            moved = True
            write_json(final_dir / "manifest.json", archive_manifest)
        except Exception as exc:
            rollback_problems: list[str] = []
            if moved:
                try:
                    stray_manifest = final_dir / "manifest.json"
                    if stray_manifest.exists():
                        stray_manifest.unlink()
                    os.replace(final_dir, cdir)
                except OSError as rollback_exc:
                    rollback_problems.append(f"could not restore change directory: {rollback_exc}")
            for cap in written_caps:
                try:
                    target = self.ws.canonical_path(cap)
                    original = originals[cap]
                    if original is None:
                        target.unlink(missing_ok=True)
                        parent = target.parent
                        if parent.is_dir() and not any(parent.iterdir()):
                            parent.rmdir()
                    else:
                        atomic_write_text(target, original.decode("utf-8"))
                except OSError as rollback_exc:
                    rollback_problems.append(f"could not restore spec '{cap}': {rollback_exc}")
            suffix = ""
            if rollback_problems:
                suffix = " ROLLBACK PROBLEMS: " + "; ".join(rollback_problems)
            if isinstance(exc, HelixError) and not suffix:
                raise
            raise HelixError(f"Archive failed and was rolled back: {exc}.{suffix}", exit_code=1) from exc

        return {
            "change_id": manifest.id,
            "archive_path": final_dir.relative_to(self.ws.root).as_posix(),
            "merged_capabilities": sorted(rendered_by_cap),
            "specs_before": dict(sorted(specs_before.items())),
            "specs_after": dict(sorted(specs_after.items())),
            "manifest": archive_manifest,
        }

    # ------------------------------------------------------------------ doctor

    def doctor(self) -> dict[str, Any]:
        """Check workspace, canonical specs, archives, and adapter integrity."""

        errors: list[str] = []
        warnings: list[str] = []
        for label, path, is_dir in (
            ("specs directory", self.ws.specs_dir, True),
            ("changes directory", self.ws.changes_dir, True),
            ("archive directory", self.ws.archive_dir, True),
            ("constitution", self.ws.constitution_path, False),
            ("skill", self.ws.helix_dir / "skills" / "spechelix" / "SKILL.md", False),
        ):
            if not path.exists():
                errors.append(f"Missing required {label}: {path.relative_to(self.ws.root).as_posix()}")
            elif is_dir and not path.is_dir():
                errors.append(f"{label} is not a directory: {path.relative_to(self.ws.root).as_posix()}")
            elif not is_dir and (not path.is_file() or path.stat().st_size == 0):
                errors.append(f"{label} is empty or not a file: {path.relative_to(self.ws.root).as_posix()}")

        agents_path = self.ws.root / "AGENTS.md"
        agents_text = agents_path.read_text(encoding="utf-8") if agents_path.is_file() else ""
        if "<!-- spechelix:begin" not in agents_text or "<!-- spechelix:end -->" not in agents_text:
            warnings.append("AGENTS.md has no SpecHelix managed block; run 'spechelix init --force'.")

        project_specs: dict[str, CanonicalSpec] = {}
        for path in self.ws.canonical_spec_paths():
            cap = path.parent.name
            try:
                validate_capability(cap)
            except HelixError as exc:
                errors.append(f"Canonical spec directory '{cap}': {exc.message}")
                continue
            if not path.is_file():
                errors.append(f"Canonical capability '{cap}' has no spec.md.")
                continue
            spec, problems = parse_canonical(path.read_text(encoding="utf-8"), cap)
            for problem in problems:
                errors.append(f"Canonical spec '{cap}': {problem}")
            project_specs[cap] = spec

        req_seen: dict[str, str] = {}
        ac_seen: dict[str, str] = {}
        for cap, spec in sorted(project_specs.items()):
            for requirement in spec.requirements:
                if requirement.id in req_seen and req_seen[requirement.id] != cap:
                    errors.append(
                        f"Duplicate canonical requirement id {requirement.id} in '{req_seen[requirement.id]}' and '{cap}'."
                    )
                req_seen[requirement.id] = cap
                for acceptance in requirement.acceptance:
                    if acceptance.id in ac_seen and ac_seen[acceptance.id] != cap:
                        errors.append(
                            f"Duplicate canonical acceptance id {acceptance.id} in '{ac_seen[acceptance.id]}' and '{cap}'."
                        )
                    ac_seen[acceptance.id] = cap

        archived_count = 0
        if self.ws.archive_dir.is_dir():
            for folder in sorted(p for p in self.ws.archive_dir.iterdir() if p.is_dir()):
                if folder.name.startswith("."):
                    continue
                archived_count += 1
                manifest_path = folder / "manifest.json"
                if not manifest_path.is_file():
                    errors.append(f"Archive '{folder.name}' has no manifest.json.")
                    continue
                try:
                    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    errors.append(f"Archive '{folder.name}' manifest.json is invalid JSON: {exc}")
                    continue
                if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
                    errors.append(f"Archive '{folder.name}' has an unsupported manifest schema.")
                    continue
                artifacts = raw.get("artifacts")
                if not isinstance(artifacts, dict) or not all(
                    isinstance(key, str) and isinstance(value, str)
                    for key, value in artifacts.items()
                ):
                    errors.append(f"Archive '{folder.name}' manifest has invalid artifacts.")
                    continue
                actual = _dir_hashes(folder, exclude={"manifest.json"})
                if actual != artifacts:
                    missing = sorted(set(artifacts) - set(actual))
                    extra = sorted(set(actual) - set(artifacts))
                    changed = sorted(
                        key for key in set(actual) & set(artifacts) if actual[key] != artifacts[key]
                    )
                    detail = []
                    if missing:
                        detail.append(f"missing={missing[:5]}")
                    if extra:
                        detail.append(f"unexpected={extra[:5]}")
                    if changed:
                        detail.append(f"modified={changed[:5]}")
                    errors.append(
                        f"Archive '{folder.name}' integrity check failed ({'; '.join(detail)})."
                    )

        active_reports = self.check()
        for report in active_reports:
            if report.phase == "draft" and any(
                issue.code == "invalid-manifest" for issue in report.errors
            ):
                errors.append(f"Active change '{report.id}' has an invalid manifest.")
            elif report.errors:
                warnings.append(
                    f"Active change '{report.id}' is {report.phase} with {len(report.errors)} open check issue(s)."
                )

        return {
            "ok": not errors,
            "project": self.ws.project,
            "generator_version": __version__,
            "canonical_capabilities": sorted(project_specs),
            "active_changes": len(active_reports),
            "archived_changes": archived_count,
            "errors": errors,
            "warnings": warnings,
        }


def _as_bytes(value: str | bytes | None) -> bytes:
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    return value.encode("utf-8", errors="replace")


def _sha256_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()
