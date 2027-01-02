"""Archive dates belong to the writer, not the machine running doctor."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import make_verified, run_cli

from spechelix.service import SpecHelix


def test_archive_records_its_date_offset(svc: SpecHelix) -> None:
    make_verified(svc, "offset", track="light")
    archive = svc.archive("offset")
    stamp = archive["manifest"]["archived_at"]
    assert not stamp.endswith("Z")  # reserved for legacy UTC timestamps
    assert Path(archive["archive_path"]).name.startswith(
        datetime.fromisoformat(stamp).date().isoformat()
    )
    assert archive["manifest"]["archive_reverification"]["performed_at"] == stamp
    assert svc.doctor()["ok"]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="subprocess TZ override requires tzset")
def test_archive_chain_survives_travel_across_date_line(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    for change, req, tz in (("east", "FR-001", "UTC-14"), ("west", "FR-002", "UTC+12")):
        make_verified(svc, change, track="light", req_id=req)
        # Only the child processes use the new time zone.
        monkeypatch.setenv("TZ", tz)
        archived = run_cli(svc.root, "archive", change, "--json")
        assert archived.returncode == 0, archived.stderr
    for tz in ("UTC-14", "UTC0", "UTC+12"):
        monkeypatch.setenv("TZ", tz)
        result = run_cli(svc.root, "doctor", "--json")
        assert result.returncode == 0, result.stdout
        assert json.loads(result.stdout)["ok"]


def test_doctor_checks_explicit_dates_and_legacy_utc_folders(svc: SpecHelix) -> None:
    make_verified(svc, "legacy-date", track="light")
    folder = svc.root / svc.archive("legacy-date")["archive_path"]
    manifest = json.loads((folder / "manifest.json").read_bytes())
    instant = datetime.fromisoformat(manifest["archived_at"])
    # One real local date differs from the current machine's local date.
    times = [instant.astimezone(timezone(timedelta(hours=h))) for h in (-12, 14)]
    other = next(dt for dt in times if dt.date() != instant.astimezone().date())
    folder = folder.rename(folder.with_name(f"{other.date()}-legacy-date"))

    def set_stamp(stamp: str) -> None:
        manifest["archived_at"] = manifest["archive_reverification"]["performed_at"] = stamp
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    set_stamp(other.isoformat())
    assert svc.doctor()["ok"]
    set_stamp(instant.astimezone().isoformat())
    assert not svc.doctor()["ok"]
    set_stamp(instant.astimezone(UTC).isoformat().replace("+00:00", "Z"))
    assert svc.doctor()["ok"]
    folder.rename(folder.with_name(f"{other.date() + timedelta(days=4)}-legacy-date"))
    assert any("archived_at" in error for error in svc.doctor()["errors"])
