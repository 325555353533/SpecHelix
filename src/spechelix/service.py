"""High-level SpecHelix operations behind a small, testable facade."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import LOCK_SCHEMA_VERSION, SCHEMA_VERSION, __version__
from .artifacts import parse_gates_document, set_task_checkbox
from .errors import ArchiveBlockedError, HelixError
from .evaluation import evaluate_change
from .findings import (
    BLOCKING_SEVERITIES,
    fold_finding_records,
    load_review_records,
    normalize_new_findings,
    normalize_resolves,
)
from .fingerprint import (
    POLICY_VERSION,
    Fingerprint,
    SourceUnstableError,
    compute_fingerprint,
    fingerprint_diagnostics_active,
    record_diagnostic_timing,
)
from .fingerprint_service import FingerprintService
from .models import (
    REVIEW_MODES,
    VERDICTS,
    ChangeManifest,
    ChangeReport,
    Gate,
)
from .policy import TRACK_RANK, validate_track_history
from .reporting import (
    green_result,
    result_is_green,
    validate_report_bytes,
)
from .snapshot import ReadScope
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
    atomic_write_bytes,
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
from .workspace import Workspace, validate_manifest_data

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


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


_ARCHIVE_REQUIRED_FIELDS = frozenset(
    {
        "schema_version",
        "change_id",
        "title",
        "track",
        "author",
        "created_at",
        "archived_at",
        "policy_version",
        "operations",
        "acceptance_covered",
        "specs_before",
        "specs_after",
        "evidence_digest",
        "artifacts",
        "archive_reverification",
    }
)
_ARCHIVE_LEGACY_FIELDS = _ARCHIVE_REQUIRED_FIELDS - {"archive_reverification"}


@dataclass(frozen=True, slots=True)
class _StrictChangeState:
    """One fresh strict read of the manifest, gates document and fingerprint."""

    manifest: ChangeManifest
    gates: tuple[Gate, ...]
    gates_sha256: str
    fingerprint: Fingerprint


@dataclass(frozen=True, slots=True)
class _GatePlan:
    """The selected gates and binding inputs captured when prove/archive starts."""

    change_id: str
    manifest: ChangeManifest
    gates: tuple[Gate, ...]
    gates_sha256: str
    selected: tuple[Gate, ...]

    def matches(self, state: _StrictChangeState) -> bool:
        return (
            state.manifest == self.manifest
            and state.gates == self.gates
            and state.gates_sha256 == self.gates_sha256
        )


class SpecHelix:
    """Facade used by the CLI and integration tests.

    Construction loads an existing workspace; ``init`` creates or refreshes one.
    All state changes go through this facade so there is a single write surface.
    """

    def __init__(self, workspace: Workspace) -> None:
        self.ws = workspace

    def close(self) -> None:
        """Compatibility hook. Check no longer retains any watcher handles."""

    def __enter__(self) -> SpecHelix:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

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

    @contextmanager
    def _change_lock(self, change_id: str, operation: str) -> Iterator[None]:
        """Acquire a local single-writer lock for one change.

        The lock is an O_EXCL file under ``.spechelix/locks``. It prevents
        concurrent SpecHelix operations on the same change in this checkout
        from interleaving. It is not a cross-host or crash-proof lease; stale
        locks are reported by doctor and must be removed explicitly.
        """

        locks_dir = self.ws.helix_dir / "locks"
        locks_dir.mkdir(parents=True, exist_ok=True)
        lock_path = locks_dir / f"{change_id}.lock"
        payload = {
            "schema_version": LOCK_SCHEMA_VERSION,
            "change_id": change_id,
            "operation": operation,
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "acquired_at": utc_now(),
            "nonce": secrets.token_hex(8),
        }
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                raw_holder = lock_path.read_text(encoding="utf-8").strip()
                try:
                    json.loads(raw_holder)
                    holder = raw_holder
                except json.JSONDecodeError:
                    holder = f"unreadable lock metadata: {raw_holder[:200]}"
            except OSError:
                holder = "(lock file is unreadable)"
            rel_lock = lock_path.relative_to(self.ws.root).as_posix()
            raise HelixError(
                f"Change '{change_id}' is locked by another SpecHelix operation. "
                f"Holder: {holder}. If no operation is running (for example after a crash), "
                f"inspect and remove the stale lock manually: {rel_lock}",
                exit_code=2,
            ) from None
        except OSError as exc:
            raise HelixError(f"Could not acquire lock for change '{change_id}': {exc}") from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except Exception as exc:
            lock_path.unlink(missing_ok=True)
            raise HelixError(f"Could not write lock for change '{change_id}': {exc}") from exc
        try:
            yield
        finally:
            try:
                raw = json.loads(lock_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("nonce") == payload["nonce"]:
                    lock_path.unlink(missing_ok=True)
            except (OSError, json.JSONDecodeError):
                pass

    @contextmanager
    def _project_archive_lock(self, change_id: str) -> Iterator[None]:
        """Serialize archive operations across the whole workspace.

        Per-change locks do not protect two different changes that touch the same
        capability. Every archive therefore also takes this workspace-scoped lock
        before reading/merging canonical specs. Lock order is always per-change
        lock then archive lock. Conflicts are explicit (exit 2); callers must wait
        and re-check because the winning archive may have changed their baseline.
        """

        locks_dir = self.ws.helix_dir / "locks"
        locks_dir.mkdir(parents=True, exist_ok=True)
        lock_path = locks_dir / "archive.lock"
        payload = {
            "schema_version": LOCK_SCHEMA_VERSION,
            "change_id": change_id,
            "operation": "archive",
            "scope": "workspace",
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "acquired_at": utc_now(),
            "nonce": secrets.token_hex(8),
        }
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                raw_holder = lock_path.read_text(encoding="utf-8").strip()
                try:
                    holder_meta = json.loads(raw_holder)
                    holder = (
                        f"change={holder_meta.get('change_id')}, pid={holder_meta.get('pid')}, "
                        f"host={holder_meta.get('host')}, acquired_at={holder_meta.get('acquired_at')}"
                        if isinstance(holder_meta, dict)
                        else raw_holder
                    )
                except json.JSONDecodeError:
                    holder = f"unreadable lock metadata: {raw_holder[:200]}"
            except OSError:
                holder = "(lock file is unreadable)"
            rel_lock = lock_path.relative_to(self.ws.root).as_posix()
            raise HelixError(
                "Another archive is already in progress for this workspace; archives are serialized "
                f"across changes that may touch the same canonical specs. Holder: {holder}. "
                "Wait for it to finish, then run 'spechelix check <change>' again because your "
                f"baseline may now be stale. If no archive is running, inspect and remove: {rel_lock}",
                exit_code=2,
            ) from None
        except OSError as exc:
            raise HelixError(f"Could not acquire workspace archive lock: {exc}") from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except Exception as exc:
            lock_path.unlink(missing_ok=True)
            raise HelixError(f"Could not write workspace archive lock: {exc}") from exc
        try:
            yield
        finally:
            try:
                raw = json.loads(lock_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("nonce") == payload["nonce"]:
                    lock_path.unlink(missing_ok=True)
            except (OSError, json.JSONDecodeError):
                pass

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
        baseline_bytes: dict[str, bytes] = {}
        for cap in caps:
            path = self.ws.canonical_path(cap)
            if path.is_file():
                data = path.read_bytes()
                baseline[cap] = _sha256_bytes(data)
                baseline_bytes[cap] = data
            else:
                baseline[cap] = None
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
            for cap, data in baseline_bytes.items():
                snapshot = temp_dir / "baseline" / f"{cap}.md"
                snapshot.parent.mkdir(parents=True, exist_ok=True)
                snapshot.write_bytes(data)
            if final_dir.exists():
                raise HelixError(f"Change id '{change_id}' already exists.", exit_code=2)
            os.replace(temp_dir, final_dir)
        except Exception as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            if isinstance(exc, HelixError):
                raise
            raise HelixError(f"Could not create change '{change_id}': {exc}") from exc
        return evaluate_change(self.ws, change_id)

    def check(
        self,
        change_id: str | None = None,
        *,
        scope: ReadScope | None = None,
        fingerprint_mode: str = "strict",
    ) -> list[ChangeReport]:
        """Evaluate one active change, or all active changes when omitted.

        All evaluations in this call share one lazily collected source
        snapshot.  Per-change artifacts, evidence, reviews and findings are
        still re-read for every change. A fast request is diagnostic only.
        It uses a fresh strict scope per attempt and verifies it before return.
        """

        if fingerprint_mode not in ("strict", "fast"):
            raise ValueError("unknown fingerprint mode")
        if fingerprint_mode == "fast" and scope is not None:
            raise ValueError("a ReadScope cannot be combined with fingerprint_mode='fast'")
        if fingerprint_mode == "fast":
            return self._check_fast_request(change_id)
        ids = self._check_ids(change_id)
        if not ids:
            return []
        read_scope = scope if scope is not None else ReadScope(self.ws, mode="strict")
        # A caller-provided scope is single-use and bound to this workspace.
        read_scope.claim(self.ws)
        diagnostics_active = fingerprint_diagnostics_active()
        started_ns = time.perf_counter_ns() if diagnostics_active else 0
        try:
            reports = [evaluate_change(self.ws, cid, scope=read_scope) for cid in ids]
        finally:
            read_scope.close()
        if diagnostics_active:
            record_diagnostic_timing("total", started_ns)
        return reports

    def _check_ids(self, change_id: str | None) -> list[str]:
        if change_id is not None:
            return [self.ws.change_dir(change_id).name]
        return self.ws.active_change_ids()

    def _check_fast_request(self, change_id: str | None) -> list[ChangeReport]:
        """Discard all reports and refresh membership on the single retry."""
        diagnostics_active = fingerprint_diagnostics_active()
        started_ns = time.perf_counter_ns() if diagnostics_active else 0
        try:
            for attempt in range(2):
                try:
                    with FingerprintService._for_check(self.ws) as reader:
                        ids = self._check_ids(change_id)
                        reports = [
                            evaluate_change(self.ws, cid, fingerprint_service=reader)
                            for cid in ids
                        ]
                    if change_id is None and self.ws.active_change_ids() != ids:
                        raise SourceUnstableError("active changes changed during verification")
                    return reports
                except (SourceUnstableError, OSError) as exc:
                    if attempt:
                        raise SourceUnstableError(
                            f"unstable check after one retry: {exc}. Retry the command."
                        ) from exc
            raise AssertionError("unreachable")  # pragma: no cover
        finally:
            if diagnostics_active:
                record_diagnostic_timing("total", started_ns)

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
            "findings": [dict(finding) for finding in report.findings],
            "issues": [issue.to_dict() for issue in report.issues],
        }

    # ------------------------------------------------------------------ tasks

    def set_task(self, change_id: str, task_id: str, *, done: bool = True) -> ChangeReport:
        cdir = self.ws.change_dir(change_id)
        with self._change_lock(change_id, "task"):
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
        findings: list[dict[str, str]] | None = None,
        resolves: list[str] | None = None,
    ) -> dict[str, Any]:
        """Record an independent review bound to the current workspace fingerprint."""

        cdir = self.ws.change_dir(change_id)
        with self._change_lock(change_id, "review"):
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

            strict_state = self._strict_change_state(cdir)
            if strict_state.manifest != manifest:
                raise HelixError(
                    "Change inputs changed while recording a review; retry the operation."
                )
            fp = strict_state.fingerprint
            now = datetime.now(UTC)
            recorded_at = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
            stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
            normalized_findings, finding_error = normalize_new_findings(findings)
            if finding_error:
                raise HelixError(f"Invalid finding: {finding_error}")
            normalized_resolves, resolve_error = normalize_resolves(resolves)
            if resolve_error:
                raise HelixError(f"Invalid resolve: {resolve_error}")
            if verdict == "pass" and any(
                finding["severity"] in BLOCKING_SEVERITIES for finding in normalized_findings
            ):
                raise HelixError(
                    "A pass review cannot introduce blocker/major findings; "
                    "record verdict 'changes-requested' to raise them."
                )

            existing_records, load_issues = load_review_records(
                cdir / "evidence" / "reviews", manifest.id
            )
            if load_issues:
                raise HelixError(
                    "Existing review records are inconsistent; repair them before recording another review:\n- "
                    + "\n- ".join(load_issues)
                )
            _existing_state, existing_finding_issues = fold_finding_records(existing_records)
            if existing_finding_issues:
                raise HelixError(
                    "Existing finding records are inconsistent; repair them before recording another review:\n- "
                    + "\n- ".join(existing_finding_issues)
                )
            candidate_for_fold = {
                "reviewer": clean_reviewer,
                "mode": mode,
                "verdict": verdict,
                "notes": clean_notes,
                "recorded_at": recorded_at,
                "fingerprint": fp.digest,
                "findings": normalized_findings,
                "resolves": normalized_resolves,
            }
            combined_records = sorted(
                [*existing_records, candidate_for_fold],
                key=lambda item: (
                    item["recorded_at"],
                    item["reviewer"].strip().casefold(),
                    item["fingerprint"],
                ),
            )
            new_state, candidate_issues = fold_finding_records(combined_records)
            if candidate_issues:
                raise HelixError("Review findings are invalid:\n- " + "\n- ".join(candidate_issues))
            open_blocking = sorted(
                (finding.id for finding in new_state.values() if finding.blocking),
                key=lambda finding_id: int(finding_id[1:]),
            )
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
                "findings": normalized_findings,
                "resolves": normalized_resolves,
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
                "findings": normalized_findings,
                "resolves": normalized_resolves,
                "open_blocking_findings": open_blocking,
            }

    # ------------------------------------------------------------------ rebase

    def rebase(
        self,
        change_id: str,
        *,
        reason: str,
        accept_overlap: list[str] | None = None,
    ) -> ChangeReport:
        """Accept the current canonical baseline after reviewing concurrent changes.

        Requirements that this delta MODIFIES or REMOVES are compared with the
        baseline snapshot captured at creation. If another change altered the
        same requirement, the caller must merge the current text into the delta
        and name every overlapping requirement explicitly in ``accept_overlap``.
        Updating the baseline snapshot also changes the input fingerprint, so
        evidence and reviews produced against the old baseline become stale.
        """

        cdir = self.ws.change_dir(change_id)
        with self._change_lock(change_id, "rebase"):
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

            accepted: list[str] = []
            for raw_id in accept_overlap or []:
                rid = raw_id.strip()
                if rid and rid not in accepted:
                    accepted.append(rid)
            accepted_set = set(accepted)

            def read_canonical(cap: str) -> bytes | None:
                path = self.ws.canonical_path(cap)
                try:
                    if path.exists() and not path.is_file():
                        raise OSError("expected a regular file")
                    return path.read_bytes()
                except FileNotFoundError:
                    return None
                except OSError as exc:
                    raise HelixError(
                        f"Cannot rebase: failed to read canonical spec '{cap}': {exc}", exit_code=1
                    ) from exc

            overlap_ids: list[str] = []
            canonical_snapshots: dict[str, bytes | None] = {}
            for cap in caps:
                delta_path = cdir / "specs" / cap / "spec.md"
                delta, delta_issues = parse_delta(delta_path.read_text(encoding="utf-8"), cap)
                if delta_issues:
                    raise HelixError(
                        f"Cannot rebase while delta '{cap}' is invalid: {'; '.join(delta_issues)}",
                        exit_code=1,
                    )
                # The overlap decision, new hash and saved snapshot must describe
                # exactly the same revision, even if another change is archiving.
                current_bytes = read_canonical(cap)
                canonical_snapshots[cap] = current_bytes
                touched = [req.id for req in (*delta.modified, *delta.removed)]
                if not touched:
                    continue
                snapshot_path = cdir / "baseline" / f"{cap}.md"
                base_spec: CanonicalSpec | None = None
                current_spec: CanonicalSpec | None = None
                if snapshot_path.is_file():
                    base_spec, base_issues = parse_canonical(
                        snapshot_path.read_text(encoding="utf-8"), cap
                    )
                    if base_issues:
                        raise HelixError(
                            f"Cannot rebase safely: baseline snapshot for '{cap}' is invalid: {'; '.join(base_issues)}",
                            exit_code=1,
                        )
                if current_bytes is not None:
                    current_spec, current_issues = parse_canonical(
                        current_bytes.decode("utf-8"), cap
                    )
                    if current_issues:
                        raise HelixError(
                            f"Cannot rebase safely: current canonical spec '{cap}' is invalid: {'; '.join(current_issues)}",
                            exit_code=1,
                        )
                if base_spec is None:
                    # Legacy change without a snapshot, or a capability that did
                    # not exist at creation: every touched existing requirement
                    # is conservatively treated as overlapping.
                    overlap_ids.extend(touched)
                elif current_spec is None:
                    base_ids = {req.id for req in base_spec.requirements}
                    overlap_ids.extend(rid for rid in touched if rid in base_ids)
                else:
                    base_by_id = {req.id: req for req in base_spec.requirements}
                    current_by_id = {req.id: req for req in current_spec.requirements}
                    for rid in touched:
                        base_req = base_by_id.get(rid)
                        current_req = current_by_id.get(rid)
                        if base_req is None or current_req is None or current_req != base_req:
                            overlap_ids.append(rid)

            overlap_set = set(overlap_ids)
            unknown = sorted(accepted_set - overlap_set)
            if unknown:
                raise HelixError(
                    "--accept-overlap names requirement(s) with no detected overlap: "
                    f"{', '.join(unknown)}. Run 'spechelix check {change_id}' to inspect conflicts.",
                    exit_code=1,
                )
            missing = sorted(overlap_set - accepted_set)
            if missing:
                flags = " ".join(f"--accept-overlap {rid}" for rid in missing)
                raise HelixError(
                    "Rebase blocked by overlapping requirement(s): "
                    f"{', '.join(missing)}. Another change modified or removed them since this "
                    "change's baseline. Review the current canonical text, merge it into your "
                    "delta, then re-run explicitly:\n"
                    f'  spechelix rebase {change_id} --reason "..." {flags}',
                    exit_code=1,
                )

            old_manifest_bytes = (cdir / "change.json").read_bytes()
            old_snapshots: dict[str, bytes | None] = {}
            new_baseline: dict[str, str | None] = {}
            for cap, data in canonical_snapshots.items():
                snapshot_path = cdir / "baseline" / f"{cap}.md"
                old_snapshots[cap] = snapshot_path.read_bytes() if snapshot_path.is_file() else None
                new_baseline[cap] = _sha256_bytes(data) if data is not None else None

            now = utc_now()
            history = (
                *manifest.history,
                {
                    "at": now,
                    "event": "rebased",
                    "reason": clean_reason,
                    "baseline": new_baseline,
                    "accepted_overlaps": sorted(accepted_set & overlap_set),
                },
            )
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
            # Check all capabilities before writing any snapshots. Later edits
            # still leave a stale baseline, never an unchecked accepted revision.
            for cap, data in canonical_snapshots.items():
                if read_canonical(cap) != data:
                    raise HelixError(
                        f"Cannot rebase: canonical spec '{cap}' changed during rebase. "
                        "Review the latest spec and retry. No baseline files were written.",
                        exit_code=1,
                    )
            try:
                for cap, data in canonical_snapshots.items():
                    snapshot_path = cdir / "baseline" / f"{cap}.md"
                    if data is not None:
                        atomic_write_bytes(snapshot_path, data)
                    else:
                        snapshot_path.unlink(missing_ok=True)
                self.ws.write_manifest(cdir, updated)
            except Exception as exc:
                rollback_problems: list[str] = []
                try:
                    atomic_write_bytes(cdir / "change.json", old_manifest_bytes)
                except OSError as rollback_exc:
                    rollback_problems.append(f"manifest: {rollback_exc}")
                for cap, old_bytes in old_snapshots.items():
                    try:
                        snapshot_path = cdir / "baseline" / f"{cap}.md"
                        if old_bytes is None:
                            snapshot_path.unlink(missing_ok=True)
                        else:
                            atomic_write_bytes(snapshot_path, old_bytes)
                    except OSError as rollback_exc:
                        rollback_problems.append(f"{cap} snapshot: {rollback_exc}")
                if rollback_problems:
                    raise HelixError(
                        f"Rebase failed: {exc}. Rollback problems: {'; '.join(rollback_problems)}",
                        exit_code=1,
                    ) from exc
                raise HelixError(f"Rebase failed and was rolled back: {exc}", exit_code=1) from exc
            return evaluate_change(self.ws, change_id)

    def retrack_change(self, change_id: str, *, track: str, reason: str) -> ChangeReport:
        """Raise a change's track (light -> standard -> deep) with an audit trail.

        Tracks can never be lowered. Raising the track changes the input
        fingerprint, so prior evidence and reviews become stale and must be
        refreshed under the stronger policy.
        """

        cdir = self.ws.change_dir(change_id)
        with self._change_lock(change_id, "retrack"):
            manifest = self.ws.read_manifest(cdir)
            target_track = validate_track(track)
            clean_reason = (reason or "").strip()
            if not clean_reason or len(clean_reason) > 500:
                raise HelixError("Retrack requires a non-empty --reason (at most 500 characters).")
            effective, history_problems = validate_track_history(manifest.history)
            if history_problems or effective is None:
                raise HelixError(
                    "Cannot retrack: track history is invalid: "
                    + "; ".join(history_problems or ["no effective track"]),
                    exit_code=1,
                )
            if effective != manifest.track:
                raise HelixError(
                    f"Cannot retrack: manifest track '{manifest.track}' does not match the effective "
                    f"track '{effective}' derived from history. Restore change.json first.",
                    exit_code=1,
                )
            if TRACK_RANK[target_track] <= TRACK_RANK[manifest.track]:
                raise HelixError(
                    f"Track can only be raised (light -> standard -> deep); current track is "
                    f"'{manifest.track}' and requested track is '{target_track}'.",
                    exit_code=1,
                )
            now = utc_now()
            history = (
                *manifest.history,
                {
                    "at": now,
                    "event": "retracked",
                    "from": manifest.track,
                    "to": target_track,
                    "reason": clean_reason,
                    "by": manifest.author,
                },
            )
            updated = ChangeManifest(
                id=manifest.id,
                title=manifest.title,
                track=target_track,
                author=manifest.author,
                created_at=manifest.created_at,
                baseline=manifest.baseline,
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
        with self._change_lock(change_id, "prove"):
            return self._prove_locked(cdir, gate_ids=gate_ids, timeout=timeout, purpose="prove")

    def _strict_change_state(self, cdir: Path) -> _StrictChangeState:
        """Fresh strict read of the manifest, gates and fingerprint inputs.

        Write paths (review, prove, archive) never use a PR-02 read scope or
        reuse a previously parsed manifest/gate object. If a small binding
        document changes while the source tree is being fingerprinted, fail
        instead of returning a mixed view.
        """

        manifest = self.ws.read_manifest(cdir)
        gates_path = cdir / "gates.json"
        try:
            gates_bytes = gates_path.read_bytes()
            raw_gates = json.loads(gates_bytes.decode("utf-8"))
        except OSError as exc:
            raise HelixError(f"Cannot read gates.json: {exc}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HelixError(f"Cannot parse gates.json: {exc}") from exc
        gates, gate_problems = parse_gates_document(raw_gates)
        if gate_problems:
            raise HelixError("Fix gates.json before running proof:\n- " + "\n- ".join(gate_problems))
        matches_sha = _sha256_bytes(gates_bytes)
        fingerprint = compute_fingerprint(self.ws.root, cdir, manifest)
        # The small binding documents must not change while the source is read.
        try:
            manifest_after = self.ws.read_manifest(cdir)
            gates_bytes_after = gates_path.read_bytes()
        except (OSError, HelixError) as exc:
            raise HelixError(f"Cannot confirm change inputs after fingerprinting: {exc}") from exc
        if manifest_after != manifest or gates_bytes_after != gates_bytes:
            raise HelixError("Change inputs changed while fingerprinting; retry the operation.")
        return _StrictChangeState(
            manifest=manifest,
            gates=tuple(gates),
            gates_sha256=matches_sha,
            fingerprint=fingerprint,
        )

    def _prove_locked(
        self,
        cdir: Path,
        *,
        gate_ids: list[str] | None = None,
        timeout: int | None = None,
        purpose: str = "prove",
    ) -> dict[str, Any]:
        """Run gates while the caller already holds the change lock."""

        manifest = self.ws.read_manifest(cdir)
        gates_path = cdir / "gates.json"
        if not gates_path.is_file():
            raise HelixError("gates.json is missing. Configure at least one real verification gate.")
        try:
            gates_bytes = gates_path.read_bytes()
            raw_gates = json.loads(gates_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HelixError(f"Cannot parse gates.json: {exc}") from exc
        gates_sha256 = _sha256_bytes(gates_bytes)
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

        plan = _GatePlan(
            change_id=manifest.id,
            manifest=manifest,
            gates=tuple(gates),
            gates_sha256=gates_sha256,
            selected=tuple(selected),
        )
        results: list[dict[str, Any]] = []
        baseline_fingerprint: str | None = None
        for gate in selected:
            effective_timeout = timeout if timeout is not None else gate.timeout
            result = self._prove_one(
                cdir,
                plan,
                gate,
                effective_timeout,
                purpose=purpose,
                expected_fingerprint=baseline_fingerprint,
            )
            if baseline_fingerprint is None:
                baseline_fingerprint = result["fingerprint"]
            stop_remaining = bool(result.pop("_stop_remaining", False))
            results.append(result)
            if stop_remaining:
                break
        return {
            "change": manifest.id,
            "passed": all(item["passed"] for item in results),
            "purpose": purpose,
            "results": results,
        }

    def _prove_one(
        self,
        cdir: Path,
        plan: _GatePlan,
        gate: Gate,
        timeout: int,
        *,
        purpose: str = "prove",
        expected_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        before_state = self._strict_change_state(cdir)
        if not plan.matches(before_state):
            raise HelixError(
                f"Gate plan changed before gate '{gate.id}' started; refusing to reuse stale configuration."
            )
        if expected_fingerprint is not None and before_state.fingerprint.digest != expected_fingerprint:
            raise HelixError(
                f"Fingerprint changed between gates before gate '{gate.id}' started; refusing to continue with a different binding baseline."
            )
        before = before_state.fingerprint
        manifest = before_state.manifest
        cdir_resolved = cdir.resolve()
        report_path = (cdir / gate.report_path).resolve()
        try:
            report_path.relative_to(cdir_resolved)
        except ValueError as exc:  # pragma: no cover - defense in depth; parser validates
            raise HelixError(
                f"Gate '{gate.id}' report path escapes the change directory: {gate.report_path}"
            ) from exc
        report_path.parent.mkdir(parents=True, exist_ok=True)
        # Remove any previous report so a gate cannot pass on a stale artifact.
        try:
            report_path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise HelixError(
                f"Could not remove the previous report for gate '{gate.id}': {exc}"
            ) from exc

        now = datetime.now(UTC)
        started_at = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        started_monotonic = time.monotonic()
        timed_out_message = ""
        timed_out = False
        stdout_bytes = b""
        stderr_bytes = b""
        returncode: int | None = None
        counts: Any = None
        result_error: str | None = None
        result_ok = False
        report_sha: str | None = None
        unexpected: str | None = None
        duration_ms = 0
        outcome: _CommandOutcome | None = None
        after_state: _StrictChangeState | None = None
        after_error: str | None = None

        try:
            outcome = _run_gate_command(gate.command, self.ws.root, timeout)
            timed_out = outcome.timed_out
            stdout_bytes = outcome.stdout
            stderr_bytes = outcome.stderr
            returncode = outcome.returncode
            if outcome.launch_error:
                stderr_bytes = (
                    stderr_bytes
                    + f"\nCould not start gate command: {outcome.launch_error}".encode()
                ).strip()
            if timed_out:
                timed_out_message = f"Timed out after {timeout} seconds."
                stderr_bytes = (stderr_bytes + b"\n" + timed_out_message.encode("utf-8")).strip()
            duration_ms = int((time.monotonic() - started_monotonic) * 1000)

            report_bytes: bytes | None = (
                report_path.read_bytes() if report_path.is_file() else None
            )
            report_sha = _sha256_bytes(report_bytes) if report_bytes is not None else None
            counts, result_error = validate_report_bytes(report_bytes, gate.report_format)
            result_ok, result_error = green_result(counts, result_error)
        except Exception as exc:
            # A launch/report-validation error is a failed gate, not a reason to
            # skip the mandatory after-state verification.
            unexpected = f"gate execution raised: {exc}"
            if result_error is None:
                result_error = unexpected
            result_ok = False
        finally:
            try:
                after_state = self._strict_change_state(cdir)
            except Exception as exc:
                after_error = str(exc)

        after_fp = after_state.fingerprint if after_state is not None else None
        fingerprint_changed = after_fp is None or before.digest != after_fp.digest
        config_changed = after_state is None or not plan.matches(after_state)
        # Re-read the report bytes after the after-state strict read. If the
        # report changed between validation and digesting, this gate is invalid.
        report_after_sha: str | None = None
        if report_path.is_file():
            try:
                report_after_sha = _sha256_bytes(report_path.read_bytes())
            except OSError:
                report_after_sha = None
        report_changed = report_after_sha != report_sha
        # Keep the v0.4 evidence key set stable: config/plan drift is reported
        # through the existing fingerprint_changed flag, not a new field.
        input_state_changed = fingerprint_changed or config_changed or report_changed
        passed = (
            returncode == 0
            and not timed_out
            and not input_state_changed
            and outcome is not None
            and outcome.launch_error is None
            and result_ok
            and unexpected is None
            and report_sha is not None
        )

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
            "purpose": purpose,
            "command": gate.command,
            "acceptance": list(gate.acceptance),
            "started_at": started_at,
            "recorded_at": started_at,
            "duration_ms": duration_ms,
            "timeout_seconds": timeout,
            "exit_code": returncode,
            "timed_out": timed_out,
            "passed": passed,
            "result": counts.to_dict() if counts is not None else None,
            "result_ok": result_ok,
            "result_error": result_error,
            "report": {
                "format": gate.report_format,
                "path": gate.report_path,
                "sha256": report_sha,
            },
            "fingerprint": before.digest,
            "fingerprint_after": after_fp.digest if after_fp is not None else None,
            "fingerprint_changed": input_state_changed,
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
        elif unexpected is not None:
            detail = unexpected
        elif input_state_changed:
            detail = after_error or "workspace changed while the gate ran; evidence is invalid"
        elif outcome is not None and outcome.launch_error:
            detail = f"could not start gate command: {outcome.launch_error}"
        elif returncode != 0:
            detail = f"exit code {returncode}"
        elif not result_ok:
            detail = result_error or "structured result report is not green"
        return {
            "gate": gate.id,
            "purpose": purpose,
            "passed": passed,
            "exit_code": returncode,
            "timed_out": timed_out,
            "fingerprint_changed": input_state_changed,
            "fingerprint": before.digest,
            "duration_ms": duration_ms,
            "recorded_at": started_at,
            "evidence_path": relative_to_root,
            "detail": detail,
            "command": gate.command,
            "result": counts.to_dict() if counts is not None else None,
            "result_error": result_error,
            "report_path": (cdir / gate.report_path).relative_to(self.ws.root).as_posix(),
            "report_sha256": report_sha,
            "_stop_remaining": input_state_changed,
        }

    # ------------------------------------------------------------------ archive

    def archive(self, change_id: str) -> dict[str, Any]:
        """Re-verify gates on the current tree, then merge and archive atomically.

        Existing passing evidence is a precondition, never the final proof: the
        configured gates are executed again while holding the change lock. Any
        failure, timeout, or workspace change during re-verification refuses the
        archive before any canonical file is written.
        """

        cdir = self.ws.change_dir(change_id)
        with self._change_lock(change_id, "archive"), self._project_archive_lock(change_id):
            return self._archive_locked(cdir, change_id)

    def _archive_locked(self, cdir: Path, change_id: str) -> dict[str, Any]:
        report = evaluate_change(self.ws, change_id)
        if not report.can_archive or report.errors:
            raise ArchiveBlockedError(change_id, report)

        rerun = self._prove_locked(cdir, gate_ids=None, timeout=None, purpose="archive")
        report = evaluate_change(self.ws, change_id)
        if not rerun["passed"] or not report.can_archive or report.errors:
            raise ArchiveBlockedError(change_id, report)

        # The final evaluation must use exactly the evidence produced by this
        # rerun. Otherwise deleting the fresh evidence (or restoring an older
        # gates definition) could make the archive pass on stale green proof.
        final_statuses = {status.id: status for status in report.gate_statuses}
        rerun_results = rerun["results"]
        rerun_ids = [item["gate"] for item in rerun_results]
        configured_ids = [gate.id for gate in report.gates]
        if (
            len(final_statuses) != len(report.gate_statuses)
            or rerun_ids != configured_ids
            or len(rerun_results) != len(report.gates)
            or set(final_statuses) != set(configured_ids)
        ):
            raise HelixError(
                "Cannot archive: final gate evaluation does not match the gates re-verified by this run.",
                exit_code=1,
            )
        for item in rerun_results:
            status = final_statuses.get(item["gate"])
            expected_rel = item["evidence_path"].removeprefix(
                f".spechelix/changes/{change_id}/"
            )
            if (
                item.get("passed") is not True
                or status is None
                or status.state != "passed"
                or status.evidence_path != expected_rel
                or status.recorded_at != item.get("recorded_at")
            ):
                raise HelixError(
                    f"Cannot archive: final evaluation for gate '{item['gate']}' is not using the evidence produced by this rerun.",
                    exit_code=1,
                )
        if len({item["fingerprint"] for item in rerun_results}) != 1:
            raise HelixError(
                "Cannot archive: re-verification results do not share one binding fingerprint.",
                exit_code=1,
            )

        manifest = self.ws.read_manifest(cdir)

        # Snapshot canonical specs once. Merge, specs_before and the pre-write CAS
        # all use these same bytes so a concurrent/manual edit cannot be lost.
        canonical_snapshots: dict[str, bytes | None] = {}
        project_specs: dict[str, CanonicalSpec] = {}
        for path in self.ws.canonical_spec_paths():
            cap = path.parent.name
            if cap.startswith("."):
                continue
            try:
                validate_capability(cap)
            except HelixError as exc:
                raise HelixError(f"Cannot archive safely: {exc.message}", exit_code=1) from exc
            snapshot_bytes = path.read_bytes() if path.is_file() else None
            canonical_snapshots[cap] = snapshot_bytes
            spec, spec_issues = parse_canonical(
                snapshot_bytes.decode("utf-8") if snapshot_bytes is not None else "", cap
            )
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

        specs_before: dict[str, str | None] = {}
        specs_after: dict[str, str] = {}
        originals: dict[str, bytes | None] = {}
        for cap, rendered in rendered_by_cap.items():
            old_bytes: bytes | None = canonical_snapshots.get(cap)
            originals[cap] = old_bytes
            if old_bytes is not None:
                specs_before[cap] = _sha256_bytes(old_bytes)
            else:
                specs_before[cap] = None
            specs_after[cap] = sha256_text(rendered)

        now_dt = datetime.now(UTC)
        archived_at = now_dt.isoformat(timespec="microseconds").replace("+00:00", "Z")
        local_date = now_dt.astimezone().strftime("%Y-%m-%d")
        final_dir = self.ws.archive_dir / f"{local_date}-{manifest.id}"
        if final_dir.exists():
            raise HelixError(f"Archive destination already exists: {final_dir}", exit_code=1)

        artifacts = _dir_hashes(cdir)
        reverified_evidences = [
            item["evidence_path"].removeprefix(f".spechelix/changes/{change_id}/")
            for item in rerun["results"]
        ]
        if any(path not in artifacts for path in reverified_evidences):
            raise HelixError(
                "Cannot archive: re-verification evidence is missing from the artifact snapshot.",
                exit_code=1,
            )
        # Paths alone are not enough: verify that the actual bytes at each
        # reverification path are archive-purpose records for this run, and
        # that their report still exists with the recorded, green content.
        gates_by_id = {gate.id: gate for gate in report.gates}
        for item in rerun["results"]:
            evidence_rel = item["evidence_path"].removeprefix(
                f".spechelix/changes/{change_id}/"
            )
            evidence_bytes = (cdir / evidence_rel).read_bytes()
            if artifacts.get(evidence_rel) != _sha256_bytes(evidence_bytes):
                raise HelixError(
                    f"Cannot archive: re-verification evidence changed after the artifact snapshot for gate '{item['gate']}'.",
                    exit_code=1,
                )
            try:
                record = json.loads(evidence_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise HelixError(
                    f"Cannot archive: re-verification evidence for gate '{item['gate']}' cannot be parsed.",
                    exit_code=1,
                ) from exc
            gate_def = gates_by_id.get(item["gate"])
            report_meta = record.get("report") if isinstance(record, dict) else None
            report_rel = report_meta.get("path") if isinstance(report_meta, dict) else None
            if not isinstance(record, dict) or gate_def is None or not isinstance(report_rel, str):
                raise HelixError(
                    f"Cannot archive: re-verification evidence for gate '{item['gate']}' has an invalid shape.",
                    exit_code=1,
                )
            if (
                record.get("purpose") != "archive"
                or record.get("gate_id") != item["gate"]
                or record.get("passed") is not True
                or record.get("result_ok") is not True
                or record.get("timed_out") is not False
                or record.get("exit_code") != 0
                or record.get("recorded_at") != item["recorded_at"]
                or record.get("fingerprint") != item["fingerprint"]
                or record.get("command") != gate_def.command
                or record.get("acceptance") != list(gate_def.acceptance)
                or report_meta.get("format") != gate_def.report_format
                or report_rel != gate_def.report_path
                or report_meta.get("sha256") != item.get("report_sha256")
            ):
                raise HelixError(
                    f"Cannot archive: re-verification evidence for gate '{item['gate']}' does not describe this run's archive-purpose record.",
                    exit_code=1,
                )
            if report_rel not in artifacts:
                raise HelixError(
                    f"Cannot archive: structured report for gate '{item['gate']}' is missing from the artifact snapshot.",
                    exit_code=1,
                )
            try:
                report_bytes = (cdir / report_rel).read_bytes()
            except OSError as exc:
                raise HelixError(
                    f"Cannot archive: structured report for gate '{item['gate']}' cannot be read.",
                    exit_code=1,
                ) from exc
            if _sha256_bytes(report_bytes) != report_meta.get("sha256"):
                raise HelixError(
                    f"Cannot archive: structured report for gate '{item['gate']}' no longer matches its re-verification evidence.",
                    exit_code=1,
                )
            counts, report_error = validate_report_bytes(report_bytes, gate_def.report_format)
            report_ok, report_error = green_result(counts, report_error)
            if (
                not report_ok
                or counts is None
                or counts.to_dict() != record.get("result")
                or report_error is not None
            ):
                raise HelixError(
                    f"Cannot archive: structured report for gate '{item['gate']}' is not the green result recorded by this rerun.",
                    exit_code=1,
                )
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
            "archive_reverification": {
                "performed_at": archived_at,
                "fingerprint": rerun["results"][0]["fingerprint"] if rerun["results"] else None,
                "results": [
                    {
                        "gate": item["gate"],
                        "passed": item["passed"],
                        "exit_code": item["exit_code"],
                        "recorded_at": item["recorded_at"],
                        "evidence_path": item["evidence_path"].removeprefix(
                            f".spechelix/changes/{manifest.id}/"
                        ),
                    }
                    for item in rerun["results"]
                ],
            },
        }

        # CAS: canonical files must still equal the bytes this merge was computed
        # from. SpecHelix archives serialize on the workspace archive lock; this
        # extra check also refuses to overwrite an out-of-band manual edit.
        for cap in sorted(rendered_by_cap):
            path = self.ws.canonical_path(cap)
            current_bytes = path.read_bytes() if path.is_file() else None
            if current_bytes != canonical_snapshots.get(cap):
                raise HelixError(
                    f"Cannot archive: canonical spec '{cap}' changed after the merge snapshot was read "
                    "(CAS mismatch). No files were written. Re-run 'spechelix check' and rebase.",
                    exit_code=1,
                )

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
                        atomic_write_bytes(target, original)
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
            "reverified": True,
            "reverification": archive_manifest["archive_reverification"]["results"],
        }

    # ------------------------------------------------------------------ doctor

    def _compatibility_summary(self, active_reports: list[ChangeReport]) -> dict[str, Any]:
        """Read-only compatibility/upgrade hints for doctor (never writes files).

        This is intentionally informational: ``doctor.ok`` and the existing
        check/prove/archive behaviour are unchanged. Unknown/future schemas are
        reported as unsupported (fail-closed) with a manual upgrade action.
        """

        cli_version = __version__
        project_generator = self.ws.config.get("generator_version")
        recommended_actions: list[str] = []
        unsupported_items: list[str] = []
        notes: list[str] = []
        active_gates_schemas: dict[str, int] = {}
        legacy_reviews = 0
        for report in active_reports:
            cdir = self.ws.changes_dir / report.id
            gates_path = cdir / "gates.json"
            schema: Any = None
            try:
                raw_gates = json.loads(gates_path.read_text(encoding="utf-8"))
                if isinstance(raw_gates, dict):
                    schema = raw_gates.get("schema_version")
            except (OSError, json.JSONDecodeError):
                schema = None
            schema_key = (
                str(schema)
                if isinstance(schema, int) and not isinstance(schema, bool)
                else "unknown"
            )
            active_gates_schemas[schema_key] = active_gates_schemas.get(schema_key, 0) + 1
            if schema != 2:
                unsupported_items.append(
                    f"Active change '{report.id}' uses gates schema {schema_key}; this CLI supports gates schema 2 only."
                )
                recommended_actions.append(
                    f"Upgrade '{report.id}' manually per docs/usage.md (gates schema 1 -> 2 with structured reports), "
                    "then re-prove and re-review; no automatic migration is performed."
                )
            review_dir = cdir / "evidence" / "reviews"
            if review_dir.is_dir():
                for path in sorted(file for file in review_dir.glob("*.json") if file.is_file()):
                    try:
                        raw_review = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    if (
                        isinstance(raw_review, dict)
                        and "findings" not in raw_review
                        and "resolves" not in raw_review
                    ):
                        legacy_reviews += 1

        archive_policy_versions: dict[str, int] = {}
        legacy_archives = 0
        if self.ws.archive_dir.is_dir():
            for folder in sorted(
                item for item in self.ws.archive_dir.iterdir() if item.is_dir() and not item.name.startswith(".")
            ):
                manifest_path = folder / "manifest.json"
                if not manifest_path.is_file():
                    continue
                try:
                    raw_archive = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                policy = raw_archive.get("policy_version") if isinstance(raw_archive, dict) else None
                policy_key = (
                    str(policy)
                    if isinstance(policy, int) and not isinstance(policy, bool)
                    else "unknown"
                )
                archive_policy_versions[policy_key] = archive_policy_versions.get(policy_key, 0) + 1
                if not isinstance(raw_archive, dict) or raw_archive.get("archive_reverification") is None:
                    legacy_archives += 1
                if policy not in (1, POLICY_VERSION):
                    unsupported_items.append(
                        f"Archive '{folder.name}' uses policy_version {policy_key}; this CLI supports "
                        f"1 (legacy read-only) and {POLICY_VERSION}."
                    )

        if project_generator != cli_version:
            recommended_actions.append(
                f"Project generator is {project_generator or 'unknown'}; CLI is {cli_version}. "
                "Review docs/compatibility.md; refresh managed agent files explicitly with "
                "'spechelix init --force' if appropriate (does not migrate gates or evidence)."
            )
        if legacy_archives:
            notes.append(
                f"{legacy_archives} archive(s) use the legacy v0.1 read-only format without archive_reverification; "
                "they remain verifiable by doctor and are never migrated automatically."
            )
        status = "unsupported" if unsupported_items else ("update-available" if recommended_actions else "current")
        return {
            "status": status,
            "cli_version": cli_version,
            "project_generator_version": project_generator,
            "generator_matches_cli": project_generator == cli_version,
            "fingerprint_policy_version": POLICY_VERSION,
            "active_changes": len(active_reports),
            "active_gates_schemas": dict(sorted(active_gates_schemas.items())),
            "legacy_reviews_without_findings": legacy_reviews,
            "archived_changes": sum(archive_policy_versions.values()),
            "archive_policy_versions": dict(sorted(archive_policy_versions.items())),
            "legacy_archives_without_reverification": legacy_archives,
            "unsupported_items": unsupported_items,
            "recommended_actions": recommended_actions,
            "notes": notes,
        }

    def doctor(self) -> dict[str, Any]:
        """Check workspace, canonical specs, archives, and adapter integrity."""

        errors: list[str] = []
        warnings: list[str] = []
        # specs/changes/archive are created lazily; an empty directory is not
        # representable in Git, so fresh clones must still pass doctor.
        for label, path, _is_dir in (
            ("constitution", self.ws.constitution_path, False),
            ("skill", self.ws.helix_dir / "skills" / "spechelix" / "SKILL.md", False),
        ):
            if not path.exists():
                errors.append(f"Missing required {label}: {path.relative_to(self.ws.root).as_posix()}")
            elif not path.is_file() or path.stat().st_size == 0:
                errors.append(f"{label} is empty or not a file: {path.relative_to(self.ws.root).as_posix()}")
        for label, path in (
            ("specs directory", self.ws.specs_dir),
            ("changes directory", self.ws.changes_dir),
            ("archive directory", self.ws.archive_dir),
        ):
            if path.exists() and not path.is_dir():
                errors.append(f"{label} is not a directory: {path.relative_to(self.ws.root).as_posix()}")

        agents_path = self.ws.root / "AGENTS.md"
        agents_text = agents_path.read_text(encoding="utf-8") if agents_path.is_file() else ""
        if "<!-- spechelix:begin" not in agents_text or "<!-- spechelix:end -->" not in agents_text:
            warnings.append("AGENTS.md has no SpecHelix managed block; run 'spechelix init --force'.")

        locks_dir = self.ws.helix_dir / "locks"
        if locks_dir.is_dir():
            for lock_path in sorted(locks_dir.glob("*.lock")):
                rel_lock = lock_path.relative_to(self.ws.root).as_posix()
                try:
                    holder = json.loads(lock_path.read_text(encoding="utf-8"))
                    summary = (
                        f"operation={holder.get('operation')}, pid={holder.get('pid')}, "
                        f"host={holder.get('host')}, acquired_at={holder.get('acquired_at')}"
                        if isinstance(holder, dict)
                        else "unreadable holder metadata"
                    )
                except (OSError, json.JSONDecodeError):
                    summary = "unreadable holder metadata"
                warnings.append(
                    f"Lock file present: {rel_lock} ({summary}). If no SpecHelix operation is "
                    "still running (for example after a crash), remove it manually."
                )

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
        archive_entries: list[dict[str, Any]] = []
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
                declared_policy = raw.get("policy_version")
                if isinstance(declared_policy, bool) or not isinstance(declared_policy, int):
                    errors.append(f"Archive '{folder.name}' manifest has no valid policy_version.")
                    continue
                if declared_policy not in (1, POLICY_VERSION):
                    errors.append(
                        f"Archive '{folder.name}' manifest policy_version {declared_policy} is not supported."
                    )
                    continue
                reverify_pre = raw.get("archive_reverification")
                legacy_prefix = (
                    f".spechelix/changes/{raw.get('change_id')}/"
                    if isinstance(raw.get("change_id"), str)
                    else ".spechelix/changes/"
                )
                legacy_v02_layout = False
                legacy_marker = raw.get("generator_version")
                if (
                    declared_policy == POLICY_VERSION
                    and isinstance(raw.get("change_id"), str)
                    and isinstance(legacy_marker, str)
                    and re.fullmatch(r"0\.2\.\d+", legacy_marker.strip()) is not None
                    and isinstance(reverify_pre, dict)
                ):
                    pre_results = reverify_pre.get("results")
                    if isinstance(pre_results, list) and pre_results:
                        all_legacy_paths = True
                        for pre_item in pre_results:
                            pre_path = (
                                pre_item.get("evidence_path") if isinstance(pre_item, dict) else None
                            )
                            if not isinstance(pre_path, str) or not pre_path.startswith(legacy_prefix):
                                all_legacy_paths = False
                                break
                        if all_legacy_paths:
                            legacy_v02_layout = True
                required_fields = (
                    _ARCHIVE_LEGACY_FIELDS if declared_policy == 1 else _ARCHIVE_REQUIRED_FIELDS
                )
                # v0.2 policy-2 archives wrote generator_version "0.2.x" and
                # stored ALL re-verification evidence paths root-relative.
                # Both old-version traits must hold together; a current archive
                # with only a rewritten path, only a generator_version field,
                # or an arbitrary/non-0.2 generator marker is not legacy.
                # (A full-weight rewrite that forges every old trait is
                # indistinguishable from a real unsigned v0.2 archive; that is
                # the disclosed local-integrity boundary, not a guaranteed
                # rejection.)
                allowed_fields = required_fields | ({"generator_version"} if legacy_v02_layout else set())
                unknown_fields = sorted(set(raw) - allowed_fields)
                missing_fields = sorted(required_fields - set(raw))
                if unknown_fields or missing_fields:
                    parts = []
                    if missing_fields:
                        parts.append("missing=" + ",".join(missing_fields))
                    if unknown_fields:
                        parts.append("unexpected=" + ",".join(unknown_fields))
                    errors.append(
                        f"Archive '{folder.name}' manifest has invalid field set ({'; '.join(parts)})."
                    )
                    continue
                if "generator_version" in raw:
                    legacy_generator = raw.get("generator_version")
                    if not isinstance(legacy_generator, str) or not legacy_generator.strip():
                        errors.append(
                            f"Archive '{folder.name}' has an invalid legacy generator_version."
                        )
                    else:
                        warnings.append(
                            f"Archive '{folder.name}' carries the legacy v0.2 informational generator_version "
                            f"{legacy_generator!r}; it is tolerated for backward compatibility and is not independently verifiable."
                        )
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
                    continue
                expected_evidence_digest = _digest_mapping(
                    {rel: digest for rel, digest in artifacts.items() if rel.startswith("evidence/")}
                )
                if raw.get("evidence_digest") != expected_evidence_digest:
                    errors.append(
                        f"Archive '{folder.name}' evidence_digest does not match its archived evidence artifacts."
                    )

                # Manifest metadata must agree with the archived change.json,
                # which is itself covered by the artifact hashes above.
                try:
                    archived_change = validate_manifest_data(
                        read_json(folder / "change.json", what="archived change manifest"),
                        expected_id=raw.get("change_id") if isinstance(raw.get("change_id"), str) else None,
                    )
                except HelixError as exc:
                    errors.append(f"Archive '{folder.name}' change.json is invalid: {exc.message}")
                    archived_change = None
                if archived_change is not None:
                    expected_meta = {
                        "change_id": archived_change.id,
                        "title": archived_change.title,
                        "track": archived_change.track,
                        "author": archived_change.author,
                        "created_at": archived_change.created_at,
                    }
                    for key, expected_value in expected_meta.items():
                        if raw.get(key) != expected_value:
                            errors.append(
                                f"Archive '{folder.name}' manifest field '{key}' does not match its archived change.json."
                            )

                archived_at_raw = raw.get("archived_at")
                archived_dt: datetime | None = None
                if not isinstance(archived_at_raw, str) or not archived_at_raw.strip():
                    errors.append(f"Archive '{folder.name}' manifest has no valid archived_at.")
                else:
                    try:
                        parsed_archived_dt = datetime.fromisoformat(archived_at_raw.replace("Z", "+00:00"))
                        if parsed_archived_dt.tzinfo is None:
                            raise ValueError("missing timezone")
                        archived_dt = parsed_archived_dt
                        expected_date = archived_dt.astimezone().strftime("%Y-%m-%d")
                        if not folder.name.startswith(expected_date + "-"):
                            errors.append(
                                f"Archive '{folder.name}' manifest archived_at {archived_at_raw} does not match "
                                f"its local archive date {expected_date}."
                            )
                    except ValueError:
                        errors.append(
                            f"Archive '{folder.name}' manifest archived_at is not a valid ISO-8601 timestamp with timezone."
                        )
                for field in ("specs_before", "specs_after"):
                    mapping = raw.get(field)
                    if not isinstance(mapping, dict) or not all(
                        isinstance(cap, str) and (value is None or _is_sha256(value))
                        for cap, value in mapping.items()
                    ):
                        errors.append(f"Archive '{folder.name}' manifest has invalid {field}.")

                # Recompute delta operations from the archived delta specs.
                recomputed_ops: dict[str, list[str]] = {"added": [], "modified": [], "removed": []}
                active_acceptance_ids: set[str] = set()
                specs_root = folder / "specs"
                if specs_root.is_dir():
                    for entry in sorted(p for p in specs_root.iterdir() if p.is_dir()):
                        delta_file = entry / "spec.md"
                        if not delta_file.is_file():
                            continue
                        try:
                            delta, delta_issues = parse_delta(
                                delta_file.read_text(encoding="utf-8"), entry.name
                            )
                        except (OSError, HelixError):
                            delta_issues = ["unreadable delta"]
                            delta = None
                        if delta_issues or delta is None:
                            errors.append(
                                f"Archive '{folder.name}' contains an invalid delta spec for '{entry.name}'."
                            )
                            continue
                        recomputed_ops["added"].extend(req.id for req in delta.added)
                        recomputed_ops["modified"].extend(req.id for req in delta.modified)
                        recomputed_ops["removed"].extend(req.id for req in delta.removed)
                        active_acceptance_ids.update(delta.acceptance_ids())
                declared_ops = raw.get("operations")
                if declared_ops != {key: sorted(value) for key, value in recomputed_ops.items()} and declared_ops != recomputed_ops:
                    errors.append(
                        f"Archive '{folder.name}' manifest operations do not match its archived delta specs."
                    )
                declared_acceptance = raw.get("acceptance_covered")
                if (
                    not isinstance(declared_acceptance, list)
                    or not all(isinstance(item, str) for item in declared_acceptance)
                    or declared_acceptance != sorted(set(declared_acceptance))
                ):
                    errors.append(
                        f"Archive '{folder.name}' acceptance_covered must be a sorted list of unique acceptance ids."
                    )
                    acceptance_covered_valid = False
                else:
                    acceptance_covered_valid = True
                    if declared_acceptance != sorted(active_acceptance_ids):
                        errors.append(
                            f"Archive '{folder.name}' acceptance_covered does not match the active acceptance criteria in its archived delta specs."
                        )

                # Evidence must agree with the manifest's recorded policy version.
                declared_policy = raw.get("policy_version")
                evidence_policies: set[int] = set()
                evidence_root = folder / "evidence" / "gates"
                if evidence_root.is_dir():
                    for evidence_file in sorted(evidence_root.rglob("*.json")):
                        try:
                            evidence_raw = json.loads(evidence_file.read_text(encoding="utf-8"))
                        except (OSError, json.JSONDecodeError):
                            errors.append(
                                f"Archive '{folder.name}' has unreadable evidence file "
                                f"{evidence_file.relative_to(folder).as_posix()}."
                            )
                            continue
                        if isinstance(evidence_raw, dict) and isinstance(evidence_raw.get("policy_version"), int):
                            evidence_policies.add(evidence_raw["policy_version"])
                if evidence_policies and declared_policy not in evidence_policies:
                    errors.append(
                        f"Archive '{folder.name}' manifest policy_version {declared_policy} "
                        f"does not match evidence policy_version(s) {sorted(evidence_policies)}."
                    )

                reverify = raw.get("archive_reverification")
                if reverify is None:
                    if declared_policy != 1:
                        errors.append(
                            f"Archive '{folder.name}' manifest with policy_version {declared_policy} "
                            "is missing archive_reverification."
                        )
                else:
                    if declared_policy != POLICY_VERSION:
                        errors.append(
                            f"Archive '{folder.name}' archive_reverification requires policy_version "
                            f"{POLICY_VERSION} (found {declared_policy})."
                        )
                    if not isinstance(reverify, dict) or set(reverify) != {"performed_at", "fingerprint", "results"}:
                        errors.append(f"Archive '{folder.name}' archive_reverification has an invalid shape.")
                    else:
                        if reverify.get("performed_at") != archived_at_raw:
                            errors.append(
                                f"Archive '{folder.name}' archive_reverification.performed_at does not match archived_at."
                            )
                        if not _is_sha256(reverify.get("fingerprint")):
                            errors.append(
                                f"Archive '{folder.name}' archive_reverification.fingerprint is invalid."
                            )
                        results = reverify.get("results")
                        if not isinstance(results, list) or not results:
                            errors.append(
                                f"Archive '{folder.name}' archive_reverification.results must be a non-empty list."
                            )
                        else:
                            gates_data: Any = None
                            try:
                                gates_data = json.loads((folder / "gates.json").read_text(encoding="utf-8"))
                            except (OSError, json.JSONDecodeError) as exc:
                                errors.append(
                                    f"Archive '{folder.name}' gates.json cannot be read for re-verification audit: {exc}"
                                )
                            gates_valid: list[Gate] = []
                            if gates_data is not None:
                                gates_valid, gate_issues = parse_gates_document(gates_data)
                                if gate_issues or not gates_valid:
                                    gates_valid = []
                            if not gates_valid:
                                errors.append(
                                    f"Archive '{folder.name}' has no valid schema-2 gate configuration for re-verification audit."
                                )
                            else:
                                gate_by_id = {gate.id: gate for gate in gates_valid}
                                seen_gate_ids: set[str] = set()
                                reverified_acceptance: set[str] = set()
                                reverify_ok = True
                                for index, item in enumerate(results):
                                    label = f"Archive '{folder.name}' archive_reverification.results[{index}]"
                                    if not isinstance(item, dict) or set(item) != {
                                        "gate",
                                        "passed",
                                        "exit_code",
                                        "recorded_at",
                                        "evidence_path",
                                    }:
                                        errors.append(f"{label} has an invalid shape.")
                                        reverify_ok = False
                                        continue
                                    gate_id = item.get("gate")
                                    if gate_id not in gate_by_id:
                                        errors.append(f"{label} references unknown gate {gate_id!r}.")
                                        reverify_ok = False
                                        continue
                                    if gate_id in seen_gate_ids:
                                        errors.append(f"{label} duplicates gate '{gate_id}'.")
                                        reverify_ok = False
                                        continue
                                    seen_gate_ids.add(gate_id)
                                    if item.get("passed") is not True or item.get("exit_code") != 0:
                                        errors.append(f"{label} is not a passing re-verification result.")
                                        reverify_ok = False
                                    raw_rel_evidence = item.get("evidence_path")
                                    if not isinstance(raw_rel_evidence, str):
                                        raw_rel_evidence = None
                                    rel_evidence = raw_rel_evidence
                                    if raw_rel_evidence is not None and raw_rel_evidence.startswith(
                                        ".spechelix/changes/"
                                    ):
                                        if not (
                                            legacy_v02_layout
                                            and raw_rel_evidence.startswith(legacy_prefix)
                                        ):
                                            errors.append(
                                                f"{label} uses a root-relative evidence_path that is only accepted "
                                                "for legacy v0.2 archives."
                                            )
                                            reverify_ok = False
                                            continue
                                        rel_evidence = raw_rel_evidence[len(legacy_prefix) :]
                                    if (
                                        not isinstance(rel_evidence, str)
                                        or rel_evidence not in artifacts
                                        or not rel_evidence.startswith("evidence/gates/")
                                        or ".." in rel_evidence.split("/")
                                    ):
                                        errors.append(f"{label} evidence_path is missing from archived artifacts.")
                                        reverify_ok = False
                                        continue
                                    try:
                                        evidence_raw = json.loads(
                                            (folder / rel_evidence).read_text(encoding="utf-8")
                                        )
                                    except (OSError, json.JSONDecodeError):
                                        errors.append(f"{label} evidence record cannot be parsed.")
                                        reverify_ok = False
                                        continue
                                    if (
                                        not isinstance(evidence_raw, dict)
                                        or evidence_raw.get("change_id") != raw.get("change_id")
                                        or evidence_raw.get("gate_id") != gate_id
                                        or evidence_raw.get("purpose") != "archive"
                                        or evidence_raw.get("passed") is not True
                                        or evidence_raw.get("exit_code") != 0
                                        or evidence_raw.get("fingerprint") != reverify.get("fingerprint")
                                        or evidence_raw.get("recorded_at") != item.get("recorded_at")
                                    ):
                                        errors.append(
                                            f"{label} does not agree with its archived archive-purpose evidence record."
                                        )
                                        reverify_ok = False
                                        continue
                                    green_ok, green_error = result_is_green(evidence_raw.get("result"))
                                    if not green_ok:
                                        errors.append(
                                            f"{label} evidence has no green structured result: {green_error}."
                                        )
                                        reverify_ok = False
                                        continue
                                    recorded_at_raw = item.get("recorded_at")
                                    try:
                                        if not isinstance(recorded_at_raw, str) or archived_dt is None:
                                            raise ValueError("missing timestamp")
                                        recorded_dt = datetime.fromisoformat(
                                            recorded_at_raw.replace("Z", "+00:00")
                                        )
                                        if recorded_dt.tzinfo is None:
                                            raise ValueError("missing timezone")
                                        age_seconds = (archived_dt - recorded_dt).total_seconds()
                                        if age_seconds < 0:
                                            errors.append(
                                                f"{label} recorded_at is later than the archive archived_at timestamp."
                                            )
                                            reverify_ok = False
                                        elif age_seconds > 300:
                                            errors.append(
                                                f"{label} recorded_at is more than 300 seconds before archived_at; "
                                                "the archive timestamps are inconsistent with the re-verification evidence."
                                            )
                                            reverify_ok = False
                                    except ValueError:
                                        errors.append(
                                            f"{label} recorded_at is not a valid ISO-8601 timestamp with timezone."
                                        )
                                        reverify_ok = False
                                        continue
                                    reverified_acceptance.update(gate_by_id[gate_id].acceptance)
                                missing_gates = sorted(set(gate_by_id) - seen_gate_ids)
                                if missing_gates:
                                    errors.append(
                                        f"Archive '{folder.name}' archive_reverification does not cover gate(s): "
                                        + ", ".join(missing_gates)
                                        + "."
                                    )
                                    reverify_ok = False
                                if (
                                    reverify_ok
                                    and acceptance_covered_valid
                                    and declared_acceptance != sorted(reverified_acceptance)
                                ):
                                    errors.append(
                                        f"Archive '{folder.name}' acceptance_covered does not match the acceptance ids "
                                        "mapped to its re-verified gates."
                                    )
                archive_entries.append({"folder": folder, "name": folder.name, "manifest": raw})

        # Verify that archive transitions form one chain per capability and
        # that the current canonical specs equal the chain's final state.
        prior_state: dict[str, str] = {}
        for entry in sorted(
            archive_entries,
            key=lambda item: (str(item["manifest"].get("archived_at", "")), item["name"]),
        ):
            raw = entry["manifest"]
            folder = entry["folder"]
            name = entry["name"]
            before = raw.get("specs_before")
            after = raw.get("specs_after")
            if not isinstance(before, dict) or not isinstance(after, dict):
                continue
            extra_after = sorted(set(after) - set(before))
            if extra_after:
                errors.append(
                    f"Archive '{name}' specs_after mentions capability not in specs_before: {', '.join(extra_after)}."
                )
            for cap, before_hash in before.items():
                if cap not in after:
                    errors.append(f"Archive '{name}' specs_before mentions '{cap}' without specs_after.")
                    continue
                after_hash = after[cap]
                if before_hash is None:
                    if cap in prior_state:
                        errors.append(
                            f"Archive '{name}' claims capability '{cap}' was new, but earlier archives already established it."
                        )
                elif cap in prior_state:
                    if prior_state[cap] != before_hash:
                        errors.append(
                            f"Archive '{name}' breaks the canonical chain for '{cap}': specs_before does not match the previous specs_after."
                        )
                else:
                    snapshot = folder / "baseline" / f"{cap}.md"
                    if snapshot.is_file() and sha256_file(snapshot) != before_hash:
                        errors.append(
                            f"Archive '{name}' specs_before for '{cap}' does not match its archived baseline snapshot."
                        )
                if not _is_sha256(after_hash):
                    errors.append(f"Archive '{name}' has invalid specs_after hash for '{cap}'.")
                    continue
                prior_state[cap] = after_hash

        for cap, expected_hash in sorted(prior_state.items()):
            path = self.ws.canonical_path(cap)
            actual_hash = sha256_file(path) if path.is_file() else None
            if actual_hash != expected_hash:
                errors.append(
                    f"Canonical spec '{cap}' does not match the latest archive manifest (drift or manual edit)."
                )
        for cap in sorted(project_specs):
            if cap not in prior_state:
                errors.append(
                    f"Canonical capability '{cap}' has no archive provenance; canonical specs may only change through archive."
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

        compatibility = self._compatibility_summary(active_reports)
        return {
            "ok": not errors,
            "project": self.ws.project,
            "generator_version": __version__,
            "canonical_capabilities": sorted(project_specs),
            "active_changes": len(active_reports),
            "archived_changes": archived_count,
            "errors": errors,
            "warnings": warnings,
            "compatibility": compatibility,
        }


@dataclass(frozen=True, slots=True)
class _CommandOutcome:
    returncode: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool
    launch_error: str | None = None


def _kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Best-effort termination of the gate's whole process tree.

    On Windows ``proc.kill`` only terminates cmd.exe; the real test process may
    survive and keep the pipes open. ``taskkill /T`` terminates the tree. On
    POSIX the gate is started in its own session so the process group can be
    killed as a unit. This is a best-effort local safeguard, not a sandbox.
    """

    if os.name == "nt":
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        with suppress(OSError):
            proc.kill()
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        with suppress(OSError):
            proc.kill()


def _run_gate_command(command: str, cwd: Path, timeout: int) -> _CommandOutcome:
    """Execute a trusted gate command with a timeout and process-tree cleanup."""

    popen_kwargs: dict[str, Any] = {
        "cwd": cwd,
        "shell": True,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(command, **popen_kwargs)
    except OSError as exc:
        return _CommandOutcome(127, b"", b"", False, str(exc))
    try:
        stdout_bytes, stderr_bytes = proc.communicate(timeout=timeout)
        return _CommandOutcome(proc.returncode, stdout_bytes or b"", stderr_bytes or b"", False)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        stdout_bytes = b""
        stderr_bytes = b""
        try:
            stdout_bytes, stderr_bytes = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            with suppress(OSError):
                proc.kill()
            try:
                stdout_bytes, stderr_bytes = proc.communicate(timeout=2)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        with suppress(OSError):
                            stream.close()
        except (OSError, ValueError):
            pass
        return _CommandOutcome(None, stdout_bytes or b"", stderr_bytes or b"", True)


def _sha256_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()
