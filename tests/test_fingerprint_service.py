"""PR-05 service seam: labelled strict/fast results and conservative fallbacks."""

from __future__ import annotations

import pytest
from conftest import cdir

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
