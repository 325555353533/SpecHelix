"""Malformed archive metadata should produce diagnostics and leave files alone."""

from __future__ import annotations

import json

import pytest
from conftest import make_verified, run_cli

from spechelix.service import SpecHelix


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("gate", ["tests"], "references unknown gate"),
        ("gate", {"name": "tests"}, "references unknown gate"),
        ("exit_code", False, "not a passing re-verification result"),
        ("exit_code", 0.0, "not a passing re-verification result"),
        ("schema_version", True, "unsupported manifest schema"),
        ("capability", "Unknown Capability", "Unknown Capability"),
    ],
)
def test_doctor_reports_malformed_manifest_fields(
    svc: SpecHelix, field: str, value: object, expected: str
) -> None:
    make_verified(svc, "bad-fields", track="light")
    folder = svc.root / svc.archive("bad-fields")["archive_path"]
    path = folder / "manifest.json"
    original = path.read_bytes()
    data = json.loads(original)
    if field == "capability":
        for key in ("specs_before", "specs_after"):
            data[key][value] = data[key].pop("auth")
    elif field == "schema_version":
        data[field] = value
    else:
        data["archive_reverification"]["results"][0][field] = value
    changed = json.dumps(data).encode()
    path.write_bytes(changed)
    result = run_cli(svc.root, "doctor", "--json")
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert any(folder.name in error and expected in error for error in report["errors"])
    assert path.read_bytes() == changed
    path.write_bytes(original)
    assert svc.doctor()["ok"]
