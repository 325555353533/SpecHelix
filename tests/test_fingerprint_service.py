"""PR-05 service seam: labelled strict/fast results and conservative fallbacks."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import cdir

from spechelix import cli
from spechelix import fingerprint as fp_module
from spechelix import fingerprint_service as fs
from spechelix.fingerprint import SourceUnstableError, compute_fingerprint
from spechelix.service import SpecHelix


class FakeEvents:
    def __init__(self, generation: int = 1, *, trusted: bool = True) -> None:
        self.generation = generation
        self.trusted = trusted
        self.instance = "fake-watcher"
        self.changes = fs.EventChanges()
        self.on_changes = None

    def synchronize(self) -> fs.WatchPoint:
        return fs.WatchPoint(self.trusted, self.generation, "", self.instance)

    def changes_since(self, generation: int) -> fs.EventChanges:
        if self.on_changes is not None:
            self.on_changes()
        return self.changes


def _setup(svc: SpecHelix, change_id: str = "fp-service"):
    svc.new_change(change_id, "Fingerprint service", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(svc.root, change_id)
    manifest = svc.ws.read_manifest(change_dir)
    return change_dir, manifest


def test_strict_result_matches_legacy_fingerprint(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    final = compute_fingerprint(svc.root, change_dir, manifest)
    events = FakeEvents()
    result = fs.FingerprintService(svc.root, events=events).compute(
        change_dir, manifest
    )
    assert result.fingerprint == final
    assert result.digest == final.digest
    assert result.code_digest == final.code_digest
    assert result.file_count == final.file_count
    assert result.requested_mode == "strict"
    assert result.effective_mode == "strict"
    assert result.hit_source is None and result.fallback_reason is None
    payload = result.to_dict()
    assert payload["requested_mode"] == "strict"
    assert payload["schema_version"] == 2
    assert payload["digest"] == final.digest


def test_unknown_mode_is_rejected(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    with pytest.raises(ValueError, match="unknown mode"):
        fs.FingerprintService(svc.root).compute(change_dir, manifest, mode="turbo")


def test_unavailable_watcher_falls_back_to_strict(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    result = fs.FingerprintService(svc.root).compute(change_dir, manifest, mode="fast")
    assert result.requested_mode == "fast"
    assert result.effective_mode == "strict"
    assert result.hit_source is None and result.fallback_reason == "watcher-unavailable"
    assert result.digest == compute_fingerprint(svc.root, change_dir, manifest).digest


def test_module_level_entry_defaults_to_strict(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    result = fs.compute_fingerprint_service(svc.root, change_dir, manifest)
    assert result.requested_mode == "strict"
    assert result.effective_mode == "strict"
    assert result.digest == compute_fingerprint(svc.root, change_dir, manifest).digest


def test_service_rejects_stale_manifest_and_binds_fresh_one(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest)
    stale = replace(manifest, track="deep")
    result = service.compute(change_dir, stale, mode="fast")
    assert result.effective_mode == "strict"
    assert result.fallback_reason == "manifest-changed"
    assert result.manifest_changed is True
    assert result.track == manifest.track
    assert result.digest == compute_fingerprint(svc.root, change_dir, manifest).digest


def test_service_reports_unreadable_manifest_instead_of_trusting_old_one(
    svc: SpecHelix,
) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest)
    (change_dir / "change.json").unlink()
    with pytest.raises(SourceUnstableError, match="manifest"):
        service.compute(change_dir, manifest, mode="fast")


def test_service_check_fast_reports_strict_for_every_request(
    svc: SpecHelix,
) -> None:
    svc.new_change("fast-one", "Fast one", track="light", capabilities=["auth"], author="Alice")
    svc.new_change("fast-two", "Fast two", track="light", capabilities=["auth"], author="Alice")
    cold = svc.check("fast-one", fingerprint_mode="fast")[0]
    assert cold.fingerprint is not None
    assert cold.fingerprint["requested_mode"] == "fast"
    assert cold.fingerprint["effective_mode"] == "strict"
    warm = svc.check("fast-one", fingerprint_mode="fast")[0]
    assert warm.fingerprint is not None
    assert warm.fingerprint["effective_mode"] == "strict"
    assert warm.fingerprint["hit_source"] is None and warm.fingerprint["fallback_reason"]
    assert warm.fingerprint["watcher_continuous"] is False
    second_change = svc.check("fast-two", fingerprint_mode="fast")[0]
    assert second_change.fingerprint is not None
    assert second_change.fingerprint["effective_mode"] == "strict"
    default = svc.check("fast-one")[0]
    assert default.fingerprint is None
    assert "fingerprint" not in default.to_dict()


def _invoke_cli(
    capsys: pytest.CaptureFixture[str], root: Path, *args: str
) -> tuple[int, str, str]:
    try:
        code = cli.main(["-C", str(root), *args])
    except SystemExit as exc:
        code = int(exc.code) if isinstance(exc.code, int) else 2
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_cli_fast_is_explicit_labelled_and_conflicts_with_strict(
    svc: SpecHelix, capsys: pytest.CaptureFixture[str]
) -> None:
    svc.new_change("cli-one", "CLI one", track="light", capabilities=["auth"], author="Alice")
    svc.new_change("cli-two", "CLI two", track="light", capabilities=["auth"], author="Alice")
    code, out, _err = _invoke_cli(
        capsys, svc.root, "check", "--fingerprint-mode", "fast", "--json"
    )
    assert code in (0, 1)
    payload = json.loads(out)
    assert payload["fingerprint_mode"] == "fast"
    assert len(payload["changes"]) == 2
    fingerprints = [change["fingerprint"] for change in payload["changes"]]
    assert all(item["requested_mode"] == "fast" for item in fingerprints)
    assert all(item["effective_mode"] == "strict" for item in fingerprints)
    assert all(item["fallback_reason"] and item["hit_source"] is None for item in fingerprints)
    assert all(item["full_read_files"] == item["file_count"] for item in fingerprints)
    assert all(not item["git_audit_stale"] and not item["watcher_continuous"] for item in fingerprints)
    assert all("fallback_reason" in item and "watcher_instance" in item for item in fingerprints)

    code, out, err = _invoke_cli(capsys, svc.root, "check", "--strict", "--fingerprint-mode", "fast")
    assert code == 2 and not out
    assert "cannot be combined" in err

    code, out, _err = _invoke_cli(capsys, svc.root, "check", "--json")
    assert code in (0, 1)
    default_payload = json.loads(out)
    assert "fingerprint_mode" not in default_payload
    assert all("fingerprint" not in change for change in default_payload["changes"])


@pytest.mark.parametrize("command", ["prove", "archive", "review"])
def test_write_commands_do_not_accept_fast_mode(command: str) -> None:
    parser = cli.build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args([command, "some-change", "--fingerprint-mode", "fast"])
    assert exc.value.code == 2


def test_check_fast_retries_when_manifest_changes_during_evaluation(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc.new_change(
        "manifest-race",
        "Original title",
        track="light",
        capabilities=["auth"],
        author="Alice",
    )
    original = fs.FingerprintService.compute
    calls = [0]

    def racing_compute(self, change_dir, manifest, *, mode="strict"):
        if calls[0] == 0:
            calls[0] += 1
            svc.ws.write_manifest(
                Path(change_dir), replace(manifest, title="Racy title")
            )
        return original(self, change_dir, manifest, mode=mode)

    monkeypatch.setattr(fs.FingerprintService, "compute", racing_compute)
    report = svc.check("manifest-race", fingerprint_mode="fast")[0]
    assert calls[0] == 1
    assert report.title == "Racy title"
    assert report.fingerprint is not None
    assert report.fingerprint["manifest_changed"] is False


def _racing_fast_check(
    svc: SpecHelix,
    monkeypatch: pytest.MonkeyPatch,
    change_id: str,
    on_first_return,
):
    svc.new_change(change_id, "Racy source", track="light", capabilities=["auth"], author="Alice")
    original = fs.FingerprintService.compute
    calls = [0]

    def racing_compute(self, change_dir, manifest, *, mode="strict"):
        result = original(self, change_dir, manifest, mode=mode)
        calls[0] += 1
        if calls[0] == 1:
            on_first_return()
        return result

    monkeypatch.setattr(fs.FingerprintService, "compute", racing_compute)
    return calls


def test_check_fast_retries_when_source_changes_after_compute(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = svc.root / "app.py"
    app.write_bytes(b"AAAA\n")
    calls = _racing_fast_check(
        svc, monkeypatch, "post-source", lambda: app.write_bytes(b"BBBB\n")
    )
    report = svc.check("post-source", fingerprint_mode="fast")[0]
    change_dir = cdir(svc.root, "post-source")
    expected = compute_fingerprint(svc.root, change_dir, svc.ws.read_manifest(change_dir))
    assert calls[0] == 2
    assert report.fingerprint is not None
    assert report.fingerprint["digest"] == expected.digest


def test_check_fast_retries_when_source_file_is_added_after_compute(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _racing_fast_check(
        svc,
        monkeypatch,
        "post-file",
        lambda: (svc.root / "extra.py").write_bytes(b"extra\n"),
    )
    report = svc.check("post-file", fingerprint_mode="fast")[0]
    change_dir = cdir(svc.root, "post-file")
    expected = compute_fingerprint(svc.root, change_dir, svc.ws.read_manifest(change_dir))
    assert calls[0] == 2
    assert report.fingerprint is not None
    assert report.fingerprint["digest"] == expected.digest
    assert report.fingerprint["file_count"] == expected.file_count


def test_check_fast_retries_when_proposal_changes_after_compute(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    def edit_proposal() -> None:
        proposal = cdir(svc.root, "post-proposal") / "proposal.md"
        proposal.write_bytes(proposal.read_bytes() + b"\nchanged after compute\n")

    calls = _racing_fast_check(
        svc, monkeypatch, "post-proposal", edit_proposal
    )
    report = svc.check("post-proposal", fingerprint_mode="fast")[0]
    change_dir = cdir(svc.root, "post-proposal")
    assert calls[0] == 2
    assert report.fingerprint is not None
    assert report.fingerprint["digest"] == compute_fingerprint(
        svc.root, change_dir, svc.ws.read_manifest(change_dir)
    ).digest


def test_check_fast_retries_when_manifest_changes_after_compute(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    def edit_manifest() -> None:
        directory = cdir(svc.root, "post-manifest")
        manifest = svc.ws.read_manifest(directory)
        svc.ws.write_manifest(directory, replace(manifest, title="New title"))

    calls = _racing_fast_check(
        svc, monkeypatch, "post-manifest", edit_manifest
    )
    report = svc.check("post-manifest", fingerprint_mode="fast")[0]
    change_dir = cdir(svc.root, "post-manifest")
    assert calls[0] == 2
    assert report.title == "New title"
    assert report.fingerprint is not None
    assert report.fingerprint["digest"] == compute_fingerprint(
        svc.root, change_dir, svc.ws.read_manifest(change_dir)
    ).digest


def test_check_fast_fails_after_one_retry_when_source_keeps_changing(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc.new_change("always-racing", "Always racy", track="light", capabilities=["auth"], author="Alice")
    calls = [0]
    original = fs.FingerprintService.compute

    def racing_compute(self, change_dir, manifest, *, mode="strict"):
        result = original(self, change_dir, manifest, mode=mode)
        calls[0] += 1
        (svc.root / "app.py").write_bytes(f"value-{calls[0]}\n".encode("ascii"))
        return result

    monkeypatch.setattr(fs.FingerprintService, "compute", racing_compute)
    with pytest.raises(SourceUnstableError, match="after one retry"):
        svc.check("always-racing", fingerprint_mode="fast")
    assert calls[0] == 2


def test_check_fast_retries_when_active_change_set_changes(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    added = [False]

    def add_late_change() -> None:
        if not added[0]:
            added[0] = True
            svc.new_change("late-change", "Late", track="light", capabilities=["auth"], author="Alice")

    calls = _racing_fast_check(
        svc, monkeypatch, "main-change", add_late_change
    )
    reports = svc.check(fingerprint_mode="fast")
    assert {report.id for report in reports} == {"main-change", "late-change"}
    assert all(report.fingerprint is not None for report in reports)
    assert calls[0] == 3


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_fast_path_does_not_depend_on_persistent_source_index(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spechelix import source_index

    def broken(*_args, **_kwargs):
        raise RuntimeError("persistent source index is broken")

    monkeypatch.setattr(source_index, "run_shadow", broken)
    monkeypatch.setattr(source_index, "open_source_index", broken)
    svc.new_change("index-broken", "Index broken", track="light", capabilities=["auth"], author="Alice")
    first = svc.check("index-broken", fingerprint_mode="fast")[0]
    assert first.fingerprint is not None
    second = svc.check("index-broken", fingerprint_mode="fast")[0]
    assert second.fingerprint is not None
    assert second.fingerprint["effective_mode"] == "strict"
    assert second.fingerprint["hit_source"] is None


def test_service_close_releases_fast_resources(svc: SpecHelix) -> None:
    svc.new_change("close-fast", "Close fast", track="light", capabilities=["auth"], author="Alice")
    svc.check("close-fast", fingerprint_mode="fast")
    assert not hasattr(svc, "_fast_fingerprint_service")
    svc.close()
    events = fs.UsnJournalEventSource(svc.root)
    with fs.FingerprintService(svc.root, events=events):
        assert not events.synchronize().trusted
    assert events._handle is None


def test_binding_change_during_bind_retries_to_current_fingerprint(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    (svc.root / "app.py").write_bytes(b"a\n")
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest, mode="fast")
    original = fp_module._file_sha
    armed = [True]

    def read_then_change(path):
        digest = original(path)
        if armed[0] and path == change_dir / "proposal.md":
            armed[0] = False
            path.write_bytes(path.read_bytes() + b"\nchanged during bind\n")
        return digest

    monkeypatch.setattr(fp_module, "_file_sha", read_then_change)
    result = service.compute(change_dir, manifest, mode="fast")
    assert armed[0] is False
    assert result.effective_mode == "strict"
    assert result.binding_changed is True
    assert result.digest == compute_fingerprint(svc.root, change_dir, manifest).digest
