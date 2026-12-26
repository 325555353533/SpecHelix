from __future__ import annotations

import json
from pathlib import Path

from spechelix.reporting import (
    CheckCounts,
    counts_from_mapping,
    green_result,
    result_is_green,
    validate_report_file,
)


def test_counts_from_mapping_validates_shape_types_and_sum() -> None:
    good = {"tests_run": 3, "tests_passed": 2, "tests_failed": 1, "tests_errors": 0, "tests_skipped": 0}
    counts, error = counts_from_mapping(good)
    assert error is None and counts == CheckCounts(3, 2, 1, 0, 0)
    assert counts.to_dict() == good
    for bad in (
        None,
        [],
        {"tests_run": 1},
        {**good, "tests_passed": True},
        {**good, "tests_passed": -1},
        {**good, "tests_passed": "2"},
        {**good, "tests_passed": 99},
    ):
        parsed, problem = counts_from_mapping(bad)
        assert parsed is None and problem


def test_green_result_distinguishes_zero_skip_fail_error_and_success() -> None:
    assert green_result(None, "no report") == (False, "no report")
    assert green_result(None) == (False, "structured result report is missing or invalid")
    assert green_result(CheckCounts(0, 0))[0] is False and "0 checks" in green_result(CheckCounts(0, 0))[1]
    for counts, needle in (
        (CheckCounts(1, 0, 0, 0, 1), "skipped"),
        (CheckCounts(1, 0, 1, 0, 0), "failed"),
        (CheckCounts(1, 0, 0, 1, 0), "errored"),
        (CheckCounts(2, 1, 0, 0, 1), "skipped"),
    ):
        ok, reason = green_result(counts)
        assert ok is False and needle in (reason or ""), (counts, reason)
    ok, reason = green_result(CheckCounts(3, 3, 0, 0, 0))
    assert ok is True and reason is None


def test_spechelix_json_report_validation(tmp_path: Path) -> None:
    report = tmp_path / "report.json"

    def write(data: object) -> None:
        report.write_text(json.dumps(data), encoding="utf-8")

    valid = {"schema_version": 1, "tests_run": 2, "tests_passed": 2, "tests_failed": 0, "tests_errors": 0, "tests_skipped": 0}
    write(valid)
    counts, error = validate_report_file(report, "spechelix-json")
    assert error is None and counts == CheckCounts(2, 2)
    assert result_is_green(counts.to_dict()) == (True, None)

    for bad_data, needle in (
        ([], "must be a JSON object"),
        ({**valid, "schema_version": 2}, "schema_version must be 1"),
        ({**valid, "schema_version": True}, "schema_version must be 1"),
        ({**valid, "extra": 1}, "unexpected field"),
        ({**valid, "tests_passed": 1}, "inconsistent"),
        ({**valid, "tests_passed": True}, "non-negative integer"),
    ):
        write(bad_data)
        counts, error = validate_report_file(report, "spechelix-json")
        assert counts is None and needle in (error or ""), (bad_data, error)
    report.write_text("not json", encoding="utf-8")
    assert "cannot be parsed" in validate_report_file(report, "spechelix-json")[1]
    report.write_text("[]", encoding="utf-8")
    assert "JSON object" in validate_report_file(report, "spechelix-json")[1]
    report.unlink()
    assert "not written" in validate_report_file(report, "spechelix-json")[1]


def test_junit_xml_report_classifies_error_failure_skipped_passed_and_namespaces(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    report.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuites xmlns:ns="urn:test">
  <testsuite name="suite" tests="5" failures="1" errors="2" skipped="1">
    <testcase classname="c" name="passed"/>
    <ns:testcase classname="c" name="failure"><failure message="bad"/></ns:testcase>
    <testcase classname="c" name="error"><error message="boom"/></testcase>
    <testcase classname="c" name="skipped"><skipped/></testcase>
    <testcase classname="c" name="both"><failure/><error/></testcase>
  </testsuite>
</testsuites>
""",
        encoding="utf-8",
    )
    counts, error = validate_report_file(report, "junit-xml")
    assert error is None and counts == CheckCounts(5, 1, 1, 2, 1)
    ok, reason = green_result(counts)
    assert not ok and "skipped" in (reason or "")

    report.write_text('<testsuite name="empty" tests="0" failures="0" errors="0"></testsuite>', encoding="utf-8")
    counts, error = validate_report_file(report, "junit-xml")
    assert error is None and counts == CheckCounts(0, 0)
    assert green_result(counts)[0] is False

    report.write_text('<testsuite name="green" tests="2" failures="0" errors="0"><testcase name="a"/><testcase name="b"/></testsuite>', encoding="utf-8")
    counts, error = validate_report_file(report, "junit-xml")
    assert error is None and counts == CheckCounts(2, 2) and green_result(counts) == (True, None)

    report.write_text("<not-closed", encoding="utf-8")
    assert "cannot be parsed" in (validate_report_file(report, "junit-xml")[1] or "")
    report.unlink()
    assert "not written" in (validate_report_file(report, "junit-xml")[1] or "")
    assert "unsupported report format" in (validate_report_file(report, "other")[1] or "")


def test_result_is_green_rejects_missing_or_malformed_recorded_counts() -> None:
    assert result_is_green(None)[0] is False
    assert result_is_green({"tests_run": 1})[0] is False
    assert result_is_green({"tests_run": 1, "tests_passed": 1, "tests_failed": 0, "tests_errors": 0, "tests_skipped": 0}) == (True, None)
    assert result_is_green({"tests_run": 1, "tests_passed": 0, "tests_failed": 0, "tests_errors": 0, "tests_skipped": 1})[0] is False


def test_validate_report_unknown_format_before_existence_check(tmp_path: Path) -> None:
    counts, error = validate_report_file(tmp_path, "csv")
    assert counts is None and "unsupported report format" in (error or "")


def test_junit_rejects_inconsistent_summaries_wrong_roots_and_hidden_testcases(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    attacks = [
        (
            '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="1"><testcase name="a"/></testsuite></testsuites>',
            "summary 'skipped' declares 1",
        ),
        (
            '<testsuite tests="1" failures="1" errors="1"><testcase name="a"/></testsuite>',
            "summary 'failures' declares 1",
        ),
        (
            '<report><testcase name="a"/></report>',
            "root must be <testsuite> or <testsuites>",
        ),
        (
            '<testsuites><testcase name="a"/></testsuites>',
            "may only contain <testsuite>",
        ),
        (
            '<testsuite tests="1" failures="0" errors="0"><nested><testcase name="a"/></nested></testsuite>',
            "unexpected element <nested>",
        ),
        (
            '<testsuite failures="0" errors="0"><testcase name="a"/></testsuite>',
            "missing required summary attribute 'tests'",
        ),
        (
            '<testsuite tests="x" failures="0" errors="0"><testcase name="a"/></testsuite>',
            "must be a non-negative integer",
        ),
        (
            '<testsuite tests="-1" failures="0" errors="0"/>',
            "must be a non-negative integer",
        ),
        (
            '<testsuite tests="2" failures="0" errors="0"><testcase name="a"/></testsuite>',
            "declares 2",
        ),
        (
            "<testsuites></testsuites>",
            "contains no <testsuite>",
        ),
        (
            '<testsuite tests="1" failures="0" errors="0"><testcase name="a"><error/><failure/></testcase></testsuite>',
            "declares",
        ),
        (
            '<testsuite tests="1" failures="0" errors="0"><properties><testcase name="hidden"><failure/></testcase></properties><testcase name="a"/></testsuite>',
            "<properties> may only contain <property>",
        ),
        (
            '<testsuite tests="1" failures="0" errors="0"><system-out><testcase name="hidden"><failure/></testcase></system-out><testcase name="a"/></testsuite>',
            "<system-out> must contain text only",
        ),
        (
            '<testsuite tests="1" failures="0" errors="0"><testcase name="a"><testcase name="hidden"><failure/></testcase></testcase></testsuite>',
            "unexpected element <testcase>",
        ),
        (
            '<testsuites tests="5" failures="4" errors="3"><testsuite tests="1" failures="0" errors="0"><testcase name="a"/></testsuite></testsuites>',
            "<testsuites> summary 'tests' declares 5",
        ),
        (
            '<testsuite tests="1" failures="0" errors="0"><properties><property name="k"><nested/></property></properties><testcase name="a"/></testsuite>',
            "<property> must contain attributes/text only",
        ),
        (
            '<testsuite tests="1" failures="1" errors="0"><testcase name="a"><failure><nested/></failure></testcase></testsuite>',
            "inside <testcase> must contain text only",
        ),
    ]
    for xml, needle in attacks:
        report.write_text(xml, encoding="utf-8")
        counts, error = validate_report_file(report, "junit-xml")
        assert counts is None and needle in (error or ""), (xml, error)


def test_junit_accepts_multiple_consistent_suites_and_metadata_children(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    report.write_text(
        """<testsuites tests="3" failures="1" errors="0" skipped="0">
  <testsuite name="a" tests="2" failures="0" errors="0" skipped="0">
    <properties><property name="k" value="v"/></properties>
    <testcase name="t1"/><testcase name="t2"><system-out>noise</system-out></testcase>
  </testsuite>
  <testsuite name="b" tests="1" failures="1" errors="0" skipped="0">
    <testcase name="t3"><failure message="bad"/></testcase>
  </testsuite>
</testsuites>""",
        encoding="utf-8",
    )
    counts, error = validate_report_file(report, "junit-xml")
    assert error is None and counts == CheckCounts(3, 2, 1, 0, 0)
    ok, reason = green_result(counts)
    assert ok is False and "failed" in (reason or "")
