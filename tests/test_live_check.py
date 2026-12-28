"""Regression checks for inputs that can change while a fast request verifies the tree."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import golden_fixtures as gf
import pytest
from conftest import cdir, make_verified

from spechelix import fingerprint as fp
from spechelix import fingerprint_service as fs
from spechelix import snapshot
from spechelix.errors import HelixError
from spechelix.evaluation import evaluate_change
from spechelix.fingerprint import SourceUnstableError, compute_fingerprint
from spechelix.service import SpecHelix

CID = "live-check"


@pytest.mark.parametrize("mode", ["strict", "fast"])
def test_direct_api_rejects_foreign_active_change(svc: SpecHelix, mode: str) -> None:
    other = SpecHelix.init(svc.root.parent / "other", project="other", agent="generic")
    for workspace in (other, svc):
        workspace.new_change(CID, "Active", track="light", capabilities=["auth"], author="Alice")
    (other.root / "extra.py").write_bytes(b"different source")
    foreign = cdir(other.root, CID)
    manifest = other.ws.read_manifest(foreign)
    with pytest.raises(HelixError, match="workspace"):
        fs.compute_fingerprint_service(svc.root, foreign, manifest, mode=mode)


@pytest.mark.parametrize("target", ["tasks", "evidence", "report", "review", "canonical", "config"])
def test_full_scan_cannot_publish_an_outdated_verdict(
    svc: SpecHelix, target: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = cdir(svc.root, CID)
    assert make_verified(svc, CID, track="light")["verified"]
    original = fs._verify_content
    calls = 0

    def changed_while_checking(source):
        nonlocal calls
        calls += 1
        if calls == 1:
            evidence = directory / "evidence"
            if target == "tasks":
                tasks = directory / "tasks.md"
                tasks.write_bytes(tasks.read_bytes().replace(b"[x]", b"[ ]"))
            elif target == "evidence":
                next((evidence / "gates/tests").glob("*.json")).unlink()
            elif target == "report":
                (evidence / "reports/tests.json").write_bytes(b"{}")
            elif target == "review":
                reviews = evidence / "reviews"
                reviews.mkdir(exist_ok=True)
                (reviews / "new.json").write_bytes(b"{}")
            elif target == "canonical":
                path = svc.ws.canonical_path("auth")
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"broken")
            else:
                config = svc.ws.helix_dir / "config.json"
                updated = json.loads(config.read_bytes())
                updated["sensitive_capabilities"] = ["auth"]
                config.write_text(json.dumps(updated), encoding="utf8")
        return original(source)

    monkeypatch.setattr(fs, "_verify_content", changed_while_checking)
    result = svc.check(CID, fingerprint_mode="fast")[0]
    truth = SpecHelix.load(svc.root).check(CID)[0]
    assert not truth.verified
    assert not svc.check(CID)[0].verified
    assert not result.verified and not result.can_archive
    assert calls == 2
    payload = result.to_dict()
    del payload["fingerprint"]
    assert payload == truth.to_dict()
    # These are evaluation inputs. They must never become part of the proof digest.
    assert result.gate_statuses[0].state != "stale"


def test_repeated_task_changes_fail_closed(svc: SpecHelix, monkeypatch: pytest.MonkeyPatch) -> None:
    assert make_verified(svc, CID, track="light")["verified"]
    tasks = cdir(svc.root, CID) / "tasks.md"
    original = fs._verify_content
    calls = 0

    def changing(source):
        nonlocal calls
        calls += 1
        tasks.write_bytes(tasks.read_bytes() + b"\n")
        return original(source)

    monkeypatch.setattr(fs, "_verify_content", changing)
    with pytest.raises(SourceUnstableError, match="after one retry"):
        svc.check(fingerprint_mode="fast")
    assert calls == 2


def test_pre_binding_delta_change_is_reparsed(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc.new_change(CID, "Active", track="light", capabilities=["auth"], author="Alice")
    delta = cdir(svc.root, CID) / "specs/auth/spec.md"
    original = fs.FingerprintService.compute
    calls = 0

    def change_before_binding(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            delta.write_bytes(b"not a delta\n")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(fs.FingerprintService, "compute", change_before_binding)
    result = svc.check(CID, fingerprint_mode="fast")[0].to_dict()
    del result["fingerprint"]
    assert result == svc.check(CID)[0].to_dict()
    assert calls == 2


class SilentWatcher:
    def synchronize(self) -> fs.WatchPoint:
        return fs.WatchPoint(True, 17, "", "silent")

    def changes_since(self, generation: int) -> fs.EventChanges:
        return fs.EventChanges()


def test_no_reuse_with_false_continuity_and_restored_mtime(svc: SpecHelix) -> None:
    app = svc.root / "app.py"
    app.write_bytes(b"AAAA")
    assert make_verified(svc, CID, track="light")["verified"]
    change = cdir(svc.root, CID)
    manifest = svc.ws.read_manifest(change)
    with fs.FingerprintService(svc.root, events=SilentWatcher()) as reader:
        first = reader.compute(change, manifest, mode="fast")
        before = app.stat()
        app.write_bytes(b"BBBB")
        os.utime(app, ns=(before.st_atime_ns, before.st_mtime_ns))
        current = reader.compute(change, manifest, mode="fast")
        assert current.digest != first.digest
        assert current.digest == compute_fingerprint(svc.root, change, manifest).digest
        assert current.fallback_reason == "watcher-content-unverified"
        report = evaluate_change(svc.ws, CID, fingerprint_service=reader)
        assert not report.verified and "evidence-stale" in {i.code for i in report.issues}


def test_external_ignore_change_during_collection(
    svc: SpecHelix, index_git_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    gf.init_git(svc.root)
    ignore = svc.root.parent / "outside.ignore"
    ignore.write_bytes(b"xyz.py\n")
    gf._git(svc.root, "config", "core.excludesFile", ignore.as_posix())
    (svc.root / "app.py").write_bytes(b"live")
    svc.new_change(CID, "Active", track="light", capabilities=["auth"], author="Alice")
    original = fs.collect_source
    calls = 0

    def change_ignore(*args, **kwargs):
        nonlocal calls
        calls += 1
        source = original(*args, **kwargs)
        if calls == 1:
            assert "app.py" in source.paths
            ignore.write_bytes(b"app.py\n")
        return source

    monkeypatch.setattr(fs, "collect_source", change_ignore)
    directory = cdir(svc.root, CID)
    manifest = svc.ws.read_manifest(directory)
    result = fs.compute_fingerprint_service(svc.root, directory, manifest, mode="fast")
    assert result.digest == compute_fingerprint(svc.root, directory, manifest).digest
    assert calls == 2


def test_multi_change_collects_once_per_attempt(svc: SpecHelix, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("one", "two"):
        svc.new_change(name, "Active", track="light", capabilities=["auth"], author="Alice")
    seen = []
    original = snapshot.collect_source

    def observe(*args, **kwargs):
        source = original(*args, **kwargs)
        seen.append(source)
        return source

    monkeypatch.setattr(snapshot, "collect_source", observe)
    for _ in range(2):
        assert len(svc.check(fingerprint_mode="fast")) == 2
    assert len(seen) == 2 and seen[0] is not seen[1]


def test_parallel_read_matches_independent_serial_digest_and_propagates_errors(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Cross a batch boundary with a non-divisible count, binary and multi-chunk files.
    root = svc.root
    for index in range(517):
        (root / f"source-{index}.py").write_bytes(f"{index}\r\n".encode() + b"\x1a\x00\xff")
    (root / "long.bin").write_bytes(bytes(range(256)) * 1025)
    source = fp.collect_source(root, strict_unstable=True)
    expected = tuple(hashlib.sha256((root / name).read_bytes()).hexdigest() for name in source.paths)
    assert source.file_digests == expected
    assert (source.code_digest, source.file_count) == fp.hash_source_tree(root)
    fs._verify_content(source)
    last = root / source.paths[-1]
    last.write_bytes(b"same path, changed content")
    with pytest.raises(SourceUnstableError, match="content changed"):
        fs._verify_content(source)

    def vanished(path: Path) -> str:
        if path == last:
            raise SourceUnstableError("worker lost a file")
        return hashlib.sha256(path.read_bytes()).hexdigest()

    monkeypatch.setattr(fp, "_hash_file_for_snapshot", vanished)
    with pytest.raises(SourceUnstableError, match="worker lost"):
        fp.collect_source(root, strict_unstable=True)


def test_report_hash_and_parser_use_one_read(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert make_verified(svc, CID, track="light")["verified"]
    report = cdir(svc.root, CID) / "evidence/reports/tests.json"
    original = Path.read_bytes
    reads = 0

    def observed(path):
        nonlocal reads
        if path == report:
            reads += 1
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", observed)
    assert svc.check(CID)[0].verified
    assert reads == 1


@pytest.mark.parametrize("gate_text", [None, "{"])
def test_draft_with_missing_or_invalid_gate_keeps_normal_diagnostics(
    svc: SpecHelix, gate_text: str | None
) -> None:
    svc.new_change(CID, "Draft", track="light", capabilities=["auth"], author="Alice")
    directory = cdir(svc.root, CID)
    gates = directory / "gates.json"
    if gate_text is None:
        gates.unlink()
        (directory / "specs").rename(directory / "removed-specs")
    else:
        gates.write_text(gate_text, encoding="utf-8")
        (directory / "specs/.draft").mkdir()
        (directory / "specs/unexpected").write_bytes(b"draft")
    expected = svc.check(CID)[0].to_dict()
    result = svc.check(CID, fingerprint_mode="fast")[0].to_dict()
    del result["fingerprint"]
    assert result == expected and not result["verified"]


def test_check_rejects_redirected_change_before_reading_state(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc.new_change(CID, "Active", track="light", capabilities=["auth"], author="Alice")
    original = Path.resolve
    directory = cdir(svc.root, CID)

    def redirect(path, *args, **kwargs):
        if path == directory:
            return directory.parent / "foreign"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirect)
    with pytest.raises(HelixError, match="workspace"):
        svc.check(CID, fingerprint_mode="fast")


def test_unreadable_report_fails_closed(svc: SpecHelix, monkeypatch: pytest.MonkeyPatch) -> None:
    assert make_verified(svc, CID, track="light")["verified"]
    report = cdir(svc.root, CID) / "evidence/reports/tests.json"
    original = Path.read_bytes

    def unreadable(path):
        if path == report:
            raise PermissionError("report is not readable")
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", unreadable)
    result = svc.check(CID)[0]
    assert not result.verified and result.gate_statuses[0].state == "invalid"
