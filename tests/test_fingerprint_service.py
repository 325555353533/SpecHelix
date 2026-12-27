"""PR-05 service seam: labelled strict/fast results and conservative fallbacks."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import replace
from pathlib import Path

import golden_fixtures as gf
import pytest
from conftest import cdir

from spechelix import cli
from spechelix import fingerprint_service as fs
from spechelix.fingerprint import compute_fingerprint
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


def test_trusted_static_hit_reuses_mirror_without_recollect(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    original_collect = fs.collect_source
    calls = [0]

    def counted_collect(*args, **kwargs):
        calls[0] += 1
        return original_collect(*args, **kwargs)

    monkeypatch.setattr(fs, "collect_source", counted_collect)
    first = service.compute(change_dir, manifest)
    assert first.effective_mode == "strict" and calls[0] == 1
    fast = service.compute(change_dir, manifest, mode="fast")
    assert fast.effective_mode == "fast" and fast.hit_source == "mirror-reuse"
    assert fast.fallback_reason is None and calls[0] == 1
    assert fast.digest == first.digest and fast.code_digest == first.code_digest
    assert fast.watcher_generation == 1 and fast.watcher_continuous is True
    # Binding inputs are re-read on a fast hit, not taken from the old result.
    (change_dir / "proposal.md").write_text(
        (change_dir / "proposal.md").read_text(encoding="utf-8") + "\nFast update.\n",
        encoding="utf-8",
    )
    updated = service.compute(change_dir, manifest, mode="fast")
    assert updated.effective_mode == "fast" and calls[0] == 1
    assert updated.digest != fast.digest and updated.code_digest == fast.code_digest


def test_cold_fast_request_falls_back_then_warms_mirror(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    cold = service.compute(change_dir, manifest, mode="fast")
    assert cold.effective_mode == "strict" and cold.fallback_reason == "cache-cold"
    warm = service.compute(change_dir, manifest, mode="fast")
    assert warm.effective_mode == "fast" and warm.fallback_reason is None


@pytest.mark.parametrize("change_reason", ["file-changed", ""])
def test_pending_change_forces_strict_fallback(svc: SpecHelix, change_reason: str) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest)
    events.changes = fs.EventChanges(paths=("app.py",), reason=change_reason)
    result = service.compute(change_dir, manifest, mode="fast")
    assert result.effective_mode == "strict" and result.hit_source is None
    assert result.fallback_reason == (change_reason or "changes-detected")


def test_gap_and_uncertain_collection_fall_back(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest)
    events.changes = fs.EventChanges(gap=True, reason="queue-overflow")
    overflow = service.compute(change_dir, manifest, mode="fast")
    assert overflow.effective_mode == "strict" and overflow.fallback_reason == "queue-overflow"
    service.compute(change_dir, manifest)
    events.changes = fs.EventChanges(collection_uncertain=True, reason="collection-uncertain")
    uncertain = service.compute(change_dir, manifest, mode="fast")
    assert uncertain.effective_mode == "strict"
    assert uncertain.fallback_reason == "collection-uncertain"


def test_generation_change_before_and_during_bind_falls_back(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest)
    events.generation = 2
    mismatch = service.compute(change_dir, manifest, mode="fast")
    assert mismatch.effective_mode == "strict" and mismatch.fallback_reason == "generation-mismatch"

    service.compute(change_dir, manifest)
    start_generation = events.generation
    events.on_changes = lambda: setattr(events, "generation", start_generation + 1)
    concurrent = service.compute(change_dir, manifest, mode="fast")
    assert concurrent.effective_mode == "strict"
    assert concurrent.fallback_reason == "concurrent-change"


def test_untrusted_watchpoint_never_allows_fast(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    events = FakeEvents(trusted=False)
    result = fs.FingerprintService(svc.root, events=events).compute(
        change_dir, manifest, mode="fast"
    )
    assert result.effective_mode == "strict" and result.hit_source is None
    assert result.fallback_reason == "watcher-untrusted"


def test_module_level_entry_defaults_to_strict(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    result = fs.compute_fingerprint_service(svc.root, change_dir, manifest)
    assert result.requested_mode == "strict"
    assert result.effective_mode == "strict"
    assert result.digest == compute_fingerprint(svc.root, change_dir, manifest).digest


def test_incremental_rehash_replays_v2_digest_and_restored_mtime(
    svc: SpecHelix,
) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_bytes(b"alpha\n")
    original_stat = source.stat()
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    first = service.compute(change_dir, manifest)
    assert first.effective_mode == "strict"
    assert source.stat().st_size == 6

    source.write_bytes(b"bravo\n")
    os.utime(source, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    assert source.stat().st_size == original_stat.st_size
    events.changes = fs.EventChanges(paths=("app.py",))
    fast = service.compute(change_dir, manifest, mode="fast")
    strict = compute_fingerprint(svc.root, change_dir, manifest)
    assert fast.effective_mode == "fast"
    assert fast.hit_source == "incremental-rehash"
    assert fast.rehashed_files == ("app.py",)
    assert fast.code_digest == strict.code_digest
    assert fast.digest == strict.digest
    assert fast.file_count == strict.file_count == first.file_count


def test_deleted_known_path_falls_back_and_stays_strict(svc: SpecHelix) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "gone.py"
    source.write_text("x\n", encoding="utf-8")
    events = FakeEvents()
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest)
    source.unlink()
    events.changes = fs.EventChanges(paths=("gone.py",))
    result = service.compute(change_dir, manifest, mode="fast")
    assert result.effective_mode == "strict"
    assert result.hit_source is None
    assert result.fallback_reason in {"path-set-changed", "changes-detected"}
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
    result = service.compute(change_dir, manifest, mode="fast")
    assert result.effective_mode == "strict"
    assert result.fallback_reason == "manifest-unreadable"
    assert result.manifest_changed is True


def test_handle_close_and_journal_wrap_are_explicit_fallbacks(
    svc: SpecHelix,
) -> None:
    if os.name != "nt":
        pytest.skip("NTFS USN journal is Windows-only")
    change_dir, manifest = _setup(svc)
    (svc.root / "app.py").write_text("a\n", encoding="utf-8")
    events = fs.UsnJournalEventSource(svc.root)
    service = fs.FingerprintService(svc.root, events=events)
    try:
        cold = service.compute(change_dir, manifest, mode="fast")
        assert cold.effective_mode == "strict" and cold.fallback_reason == "cache-cold"
        static = service.compute(change_dir, manifest, mode="fast")
        assert static.effective_mode == "fast"
        wrapped = events.changes_since(1)
        assert wrapped.gap is True and wrapped.reason == "usn-journal-wrapped"
    finally:
        events.close()
        service.close()
    closed = service.compute(change_dir, manifest, mode="fast")
    assert closed.effective_mode == "strict"
    assert closed.hit_source is None
    assert closed.fallback_reason in {"watcher-unavailable", "watcher-untrusted"}


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_static_immediate_change_and_in_progress_writer(
    svc: SpecHelix,
) -> None:
    change_dir, manifest = _setup(svc)
    source = svc.root / "app.py"
    source.write_text("base\n", encoding="utf-8")
    events = fs.UsnJournalEventSource(svc.root)
    service = fs.FingerprintService(svc.root, events=events)
    try:
        cold = service.compute(change_dir, manifest, mode="fast")
        assert cold.effective_mode == "strict"
        static = service.compute(change_dir, manifest, mode="fast")
        assert static.effective_mode == "fast" and static.hit_source == "mirror-reuse"

        source.write_text("changed immediately\n", encoding="utf-8")
        incremental = service.compute(change_dir, manifest, mode="fast")
        strict = compute_fingerprint(svc.root, change_dir, manifest)
        assert incremental.effective_mode == "fast"
        assert incremental.hit_source == "incremental-rehash"
        assert incremental.rehashed_files == ("app.py",)
        assert incremental.code_digest == strict.code_digest
        assert incremental.digest == strict.digest

        with source.open("w", encoding="utf-8") as writer:
            writer.write("writer still open\n")
            writer.flush()
            os.fsync(writer.fileno())
            observed = service.compute(change_dir, manifest, mode="fast")
            assert observed.effective_mode == "fast"
            assert observed.hit_source == "incremental-rehash"
            assert observed.code_digest == compute_fingerprint(
                svc.root, change_dir, manifest
            ).code_digest
        after_close = service.compute(change_dir, manifest, mode="fast")
        assert after_close.effective_mode == "fast"
        assert after_close.code_digest == observed.code_digest
    finally:
        events.close()
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_structural_changes_fall_back(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    first = svc.root / "app.py"
    first.write_text("a\n", encoding="utf-8")
    events = fs.UsnJournalEventSource(svc.root)
    service = fs.FingerprintService(svc.root, events=events)
    try:
        service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        (svc.root / "new.py").write_text("n\n", encoding="utf-8")
        added = service.compute(change_dir, manifest, mode="fast")
        assert added.effective_mode == "strict"
        assert added.fallback_reason in {"path-set-changed", "changes-detected"}
        assert added.digest == compute_fingerprint(svc.root, change_dir, manifest).digest
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        first.rename(svc.root / "renamed.py")
        renamed = service.compute(change_dir, manifest, mode="fast")
        assert renamed.effective_mode == "strict"
        assert renamed.fallback_reason in {"path-set-changed", "changes-detected"}

        # A change that lands between the first read and the closing sync must
        # not publish the old mirror.  The next call rebuilds before any hit.
        original_collect = fs.collect_source
        calls = [0]

        def collect_with_window(*args, **kwargs):
            snapshot = original_collect(*args, **kwargs)
            calls[0] += 1
            if calls[0] == 1:
                (svc.root / "app.py").write_text("during-scan\n", encoding="utf-8")
            return snapshot

        monkeypatch.setattr(fs, "collect_source", collect_with_window)
        service.clear_mirror()
        first_after = service.compute(change_dir, manifest, mode="fast")
        assert first_after.effective_mode == "strict"
        assert first_after.fallback_reason in {"concurrent-change", "path-set-changed"}
        second_after = service.compute(change_dir, manifest, mode="fast")
        assert second_after.effective_mode == "strict"
        assert second_after.fallback_reason == "cache-cold"
        third_after = service.compute(change_dir, manifest, mode="fast")
        assert third_after.effective_mode == "fast"
        assert third_after.digest == compute_fingerprint(
            svc.root, change_dir, manifest
        ).digest
    finally:
        events.close()
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_real_usn_git_metadata_and_external_ignore_changes_fall_back(
    svc: SpecHelix, index_git_env: None
) -> None:
    root = svc.root
    gf.init_git(root)
    (root / "app.py").write_text("a\n", encoding="utf-8")
    gf._git(root, "add", "app.py")
    gf._git(root, "commit", "-qm", "base")
    svc.new_change("git-fast", "Git fast", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "git-fast")
    manifest = svc.ws.read_manifest(change_dir)
    events = fs.UsnJournalEventSource(root)
    service = fs.FingerprintService(root, events=events)
    env = os.environ.copy()
    try:
        cold = service.compute(change_dir, manifest, mode="fast")
        assert cold.effective_mode == "strict"
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        subprocess.run(
            ["git", "-C", str(root), "config", "user.name", "Changed"],
            check=True,
            capture_output=True,
            env=env,
        )
        metadata = service.compute(change_dir, manifest, mode="fast")
        assert metadata.effective_mode == "strict"
        assert metadata.fallback_reason == "git-metadata-changed"
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        external = root.parent / "external-ignore"
        external.write_text("*.tmp\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(root), "config", "core.excludesFile", str(external)],
            check=True,
            capture_output=True,
            env=env,
        )
        metadata = service.compute(change_dir, manifest, mode="fast")
        assert metadata.effective_mode == "strict"
        assert metadata.fallback_reason == "git-metadata-changed"
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"

        external.write_text("*.tmp\n*.newignore\n", encoding="utf-8")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-inputs-changed"
        assert changed.digest == compute_fingerprint(root, change_dir, manifest).digest
    finally:
        events.close()
        service.close()


def test_service_check_fast_reuses_in_process_mirror_only_when_requested(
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
    assert warm.fingerprint["effective_mode"] == "fast"
    assert warm.fingerprint["hit_source"] == "mirror-reuse"
    second_change = svc.check("fast-two", fingerprint_mode="fast")[0]
    assert second_change.fingerprint is not None
    assert second_change.fingerprint["effective_mode"] == "fast"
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
    assert any(item["effective_mode"] == "fast" for item in fingerprints)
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


@pytest.mark.skipif(os.name != "nt", reason="NTFS USN journal is Windows-only")
def test_usn_ignored_gitignore_still_invalidates_collection(
    svc: SpecHelix, index_git_env: None
) -> None:
    root = svc.root
    gf.init_git(root)
    (root / "app.py").write_text("a\n", encoding="utf-8")
    (root / ".git" / "info" / "exclude").write_text(".gitignore\n", encoding="utf-8")
    (root / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
    svc.new_change("ignored-rule", "Ignored rule", track="light", capabilities=["auth"], author="Alice")
    change_dir = cdir(root, "ignored-rule")
    manifest = svc.ws.read_manifest(change_dir)
    events = fs.UsnJournalEventSource(root)
    service = fs.FingerprintService(root, events=events)
    try:
        service.compute(change_dir, manifest, mode="fast")
        assert service.compute(change_dir, manifest, mode="fast").effective_mode == "fast"
        (root / ".gitignore").write_text("app.py\n", encoding="utf-8")
        changed = service.compute(change_dir, manifest, mode="fast")
        assert changed.effective_mode == "strict"
        assert changed.fallback_reason == "git-ignore-changed"
        assert changed.digest == compute_fingerprint(root, change_dir, manifest).digest
    finally:
        events.close()
        service.close()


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
    assert second.fingerprint["effective_mode"] == "fast"


@pytest.mark.parametrize("source_changed", [False, True])
def test_replay_source_tolerates_only_unrelated_volume_generation_noise(
    svc: SpecHelix,
    monkeypatch: pytest.MonkeyPatch,
    source_changed: bool,
) -> None:
    change_dir, manifest = _setup(svc)
    (svc.root / "app.py").write_text("a\n", encoding="utf-8")
    events = FakeEvents()
    events.supports_generation_replay = True  # type: ignore[attr-defined]
    service = fs.FingerprintService(svc.root, events=events)
    original_collect = fs.collect_source
    calls = [0]

    def collect_then_volume_moves(*args, **kwargs):
        snapshot = original_collect(*args, **kwargs)
        if calls[0] == 0:
            calls[0] = 1
            events.generation = 2
            events.changes = fs.EventChanges(
                paths=("app.py",) if source_changed else (),
                through_generation=2,
            )
        return snapshot

    monkeypatch.setattr(fs, "collect_source", collect_then_volume_moves)
    first = service.compute(change_dir, manifest, mode="fast")
    assert first.effective_mode == "strict"
    assert first.fallback_reason == (
        "concurrent-change" if source_changed else "cache-cold"
    )
    second = service.compute(change_dir, manifest, mode="fast")
    if source_changed:
        assert second.effective_mode == "strict"
        assert second.fallback_reason == "cache-cold"
    else:
        assert second.effective_mode == "fast"
        assert second.hit_source == "mirror-reuse"
        assert second.watcher_generation == 2


def test_fast_replay_ignores_unrelated_volume_noise_after_bind(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_dir, manifest = _setup(svc)
    (svc.root / "app.py").write_text("a\n", encoding="utf-8")
    events = FakeEvents()
    events.supports_generation_replay = True  # type: ignore[attr-defined]
    service = fs.FingerprintService(svc.root, events=events)
    service.compute(change_dir, manifest, mode="fast")
    original_bind = fs.bind_change
    armed = [False]

    def bind_then_volume_moves(*args, **kwargs):
        result = original_bind(*args, **kwargs)
        if armed[0]:
            armed[0] = False
            events.generation = 2
            events.changes = fs.EventChanges(through_generation=2)
        return result

    monkeypatch.setattr(fs, "bind_change", bind_then_volume_moves)
    armed[0] = True
    fast = service.compute(change_dir, manifest, mode="fast")
    assert fast.effective_mode == "fast"
    assert fast.hit_source == "mirror-reuse"
    assert fast.watcher_generation == 2
