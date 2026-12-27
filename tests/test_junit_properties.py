"""Accept testcase metadata emitted by pytest while checking every outcome."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys

import pytest
from conftest import cdir, populate_single, set_tasks, write_utf8

from spechelix.reporting import CheckCounts, validate_report_bytes
from spechelix.service import SpecHelix


def test_pytest_record_property_round_trip(svc: SpecHelix) -> None:
    svc.new_change("metadata", "Record acceptance ids", track="light", capabilities=["auth"])
    populate_single(svc, "metadata", track="light")
    base = cdir(svc.root, "metadata")
    write_utf8(
        svc.root / "test_example.py",
        "def test_example(record_property):\n"
        "    record_property('acceptance', 'AC-001.1')\n"
        "    assert 2 + 2 == 4\n",
    )
    path = "evidence/reports/tests.xml"
    report = (base / path).relative_to(svc.root).as_posix()
    args = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-o",
        "junit_family=xunit1",
        f"--junitxml={report}",
        "test_example.py",
    ]
    gates = json.loads((base / "gates.json").read_text(encoding="utf-8"))
    gate = gates["gates"][0]
    gate["command"] = subprocess.list2cmdline(args) if sys.platform == "win32" else shlex.join(args)
    gate["report"] = {"format": "junit-xml", "path": path}
    write_utf8(base / "gates.json", json.dumps(gates))
    result = svc.prove("metadata")
    assert result["passed"], result["results"][0]["detail"]
    assert 'name="acceptance"' in (base / path).read_text(encoding="utf-8")
    set_tasks(svc, "metadata")
    assert svc.check("metadata")[0].verified
    assert svc.archive("metadata")["reverified"]
    assert svc.doctor()["ok"]


@pytest.mark.parametrize("child", ["<testcase/>", "<failure/>", "<property><skipped/></property>"])
def test_testcase_properties_reject_nested_results(child: str) -> None:
    xml = (
        '<testsuite tests="1" failures="0" errors="0"><testcase>'
        f"<properties>{child}</properties></testcase></testsuite>"
    )
    counts, error = validate_report_bytes(xml.encode(), "junit-xml")
    assert counts is None and error


def test_testcase_properties_do_not_mask_failure() -> None:
    xml = (
        b'<testsuite tests="1" failures="1" errors="0"><testcase>'
        b'<properties><property name="id" value="A"/></properties>'
        b"<failure>assertion failed</failure></testcase></testsuite>"
    )
    counts, error = validate_report_bytes(xml, "junit-xml")
    assert error is None and counts == CheckCounts(1, 0, tests_failed=1)
