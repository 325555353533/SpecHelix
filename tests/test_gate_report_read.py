"""Use the same report bytes for digest and count checks."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import cdir, make_verified

from spechelix.service import SpecHelix


@pytest.mark.parametrize("mode", ["strict", "fast"])
def test_check_reads_each_report_once_and_reloads_on_next_check(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    make_verified(svc, "read-once", track="light")
    path = cdir(svc.root, "read-once") / "evidence/reports/tests.json"
    original = path.read_bytes()
    real_open = Path.open
    reads = 0

    def count_reads(self: Path, *args, **kwargs):
        nonlocal reads
        if self == path:
            reads += 1
        return real_open(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", count_reads)
        assert svc.check("read-once", fingerprint_mode=mode)[0].verified
        assert reads == 1

    # A change of bytes with identical test counts still invalidates the proof.
    path.write_bytes(original + b" ")
    assert svc.check("read-once", fingerprint_mode=mode)[0].gate_statuses[0].state == "invalid"
    path.write_bytes(original)
    assert svc.check("read-once", fingerprint_mode=mode)[0].verified


def test_check_reports_unreadable_proof_without_aborting(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_verified(svc, "unreadable", track="light")
    path = cdir(svc.root, "unreadable") / "evidence/reports/tests.json"
    real_open = Path.open

    def unavailable(self: Path, *args, **kwargs):
        if self == path:
            raise PermissionError("report unavailable")
        return real_open(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", unavailable)
        report = svc.check("unreadable")[0]
        assert not report.verified
        assert report.gate_statuses[0].state == "invalid"
        assert any(
            issue.code == "invalid-evidence" and "report unavailable" in issue.message
            for issue in report.errors
        )
    assert svc.check("unreadable")[0].verified
