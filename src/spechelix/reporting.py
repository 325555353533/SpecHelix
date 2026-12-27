"""Structured check-result contract for verification gates.

A zero exit code alone cannot distinguish "all tests passed" from "no tests
ran" or "every test was skipped". Every gate in gates schema v2 must write a
machine-readable report in one of two formats:

* ``spechelix-json`` — a small explicit count envelope:
  ``{"schema_version":1,"tests_run":N,"tests_passed":N,"tests_failed":N,
  "tests_errors":N,"tests_skipped":N}``
* ``junit-xml`` — standard JUnit XML produced by many runners; testcase nodes
  are classified as error, failure, skipped, or passed.

Only a report with at least one executed check, zero skipped/failed/errors and
consistent counts is green.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import REPORT_FORMATS, RESULT_SCHEMA_VERSION

_COUNT_KEYS = ("tests_run", "tests_passed", "tests_failed", "tests_errors", "tests_skipped")


@dataclass(frozen=True, slots=True)
class CheckCounts:
    tests_run: int
    tests_passed: int
    tests_failed: int = 0
    tests_errors: int = 0
    tests_skipped: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "tests_run": self.tests_run,
            "tests_passed": self.tests_passed,
            "tests_failed": self.tests_failed,
            "tests_errors": self.tests_errors,
            "tests_skipped": self.tests_skipped,
        }


def counts_from_mapping(raw: Any) -> tuple[CheckCounts | None, str | None]:
    """Validate a count envelope and return ``(counts, error)``."""

    if not isinstance(raw, dict):
        return None, "result counts must be an object"
    values: dict[str, int] = {}
    for key in _COUNT_KEYS:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None, f"result count '{key}' must be a non-negative integer"
        values[key] = value
    if values["tests_run"] != (
        values["tests_passed"] + values["tests_failed"] + values["tests_errors"] + values["tests_skipped"]
    ):
        return None, "result counts are inconsistent: tests_run must equal passed + failed + errors + skipped"
    return CheckCounts(**values), None


def green_result(counts: CheckCounts | None, error: str | None = None) -> tuple[bool, str | None]:
    """Return ``(is_green, reason)`` for validated counts."""

    if error is not None or counts is None:
        return False, error or "structured result report is missing or invalid"
    if counts.tests_run == 0:
        return False, "structured report executed 0 checks"
    if counts.tests_skipped:
        return False, f"structured report has {counts.tests_skipped} skipped check(s)"
    if counts.tests_failed:
        return False, f"structured report has {counts.tests_failed} failed check(s)"
    if counts.tests_errors:
        return False, f"structured report has {counts.tests_errors} errored check(s)"
    return True, None


def _load_spechelix_json(path: Path) -> tuple[CheckCounts | None, str | None]:
    """Path-based compatibility wrapper; reads the bytes exactly once."""

    try:
        data = path.read_bytes()
    except OSError as exc:
        return None, f"structured result report cannot be parsed: {exc}"
    return _load_spechelix_json_bytes(data)


def _load_spechelix_json_bytes(data: bytes) -> tuple[CheckCounts | None, str | None]:
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"structured result report cannot be parsed: {exc}"
    if not isinstance(raw, dict):
        return None, "structured result report must be a JSON object"
    if raw.get("schema_version") != RESULT_SCHEMA_VERSION or isinstance(raw.get("schema_version"), bool):
        return None, f"structured result report schema_version must be {RESULT_SCHEMA_VERSION}"
    unexpected = sorted(set(raw) - {"schema_version", *_COUNT_KEYS})
    if unexpected:
        return None, "structured result report has unexpected field(s): " + ", ".join(unexpected)
    counts, error = counts_from_mapping(raw)
    if counts is not None:
        counts, error = _validated_counts(counts)
    return counts, error


def _load_junit_xml(path: Path) -> tuple[CheckCounts | None, str | None]:
    """Path-based compatibility wrapper; reads the bytes exactly once."""

    try:
        data = path.read_bytes()
    except OSError as exc:
        return None, f"JUnit XML report cannot be parsed: {exc}"
    return _load_junit_xml_bytes(data)


def _properties_error(properties: ET.Element) -> str | None:
    """Allow flat JUnit metadata at suite or testcase level only."""
    for prop in properties:
        prop_name = _local_name(prop.tag)
        if prop_name != "property":
            return f"JUnit <properties> may only contain <property> elements; found <{prop_name}>"
        if len(prop):
            return "JUnit <property> must contain attributes/text only, not child elements"
    return None


def _load_junit_xml_bytes(data: bytes) -> tuple[CheckCounts | None, str | None]:
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError) as exc:
        return None, f"JUnit XML report cannot be parsed: {exc}"
    root_name = _local_name(root.tag)
    if root_name == "testsuite":
        suites = [root]
    elif root_name == "testsuites":
        suites = []
        for child in root:
            child_name = _local_name(child.tag)
            if child_name != "testsuite":
                return None, (
                    f"JUnit XML <testsuites> may only contain <testsuite> elements; found <{child_name}>"
                )
            suites.append(child)
        if not suites:
            return None, "JUnit XML <testsuites> contains no <testsuite>"
    else:
        return None, (
            f"JUnit XML root must be <testsuite> or <testsuites>; found <{root_name}>"
        )

    total_run = total_passed = total_failed = total_errors = total_skipped = 0
    allowed_suite_children = {"testcase", "properties", "system-out", "system-err"}
    for suite in suites:
        for child in suite:
            child_name = _local_name(child.tag)
            if child_name not in allowed_suite_children:
                return None, (
                    f"JUnit <testsuite> contains unexpected element <{child_name}> "
                    "(nested suites and unknown containers are not accepted)"
                )
            if child_name == "properties":
                if problem := _properties_error(child):
                    return None, problem
            elif child_name in ("system-out", "system-err") and len(child):
                return None, (
                    f"JUnit <{child_name}> must contain text only; "
                    f"found child <{_local_name(child[0].tag)}>"
                )
        cases = [child for child in suite if _local_name(child.tag) == "testcase"]
        passed = failed = errors = skipped = 0
        allowed_case_children = {"error", "failure", "skipped", "system-out", "system-err"}
        for case in cases:
            has_error = has_failure = has_skipped = False
            for child in case:
                local = _local_name(child.tag)
                if local == "properties":
                    if problem := _properties_error(child):
                        return None, problem
                    continue
                if local not in allowed_case_children:
                    return None, (
                        f"JUnit <testcase> contains unexpected element <{local}> "
                        "(nested testcases/containers are not accepted)"
                    )
                if len(child):
                    return None, (
                        f"JUnit <{local}> inside <testcase> must contain text only, not child elements"
                    )
                if local == "error":
                    has_error = True
                elif local == "failure":
                    has_failure = True
                elif local == "skipped":
                    has_skipped = True
            if has_error:
                errors += 1
            elif has_failure:
                failed += 1
            elif has_skipped:
                skipped += 1
            else:
                passed += 1
        # JUnit summaries must agree with the actual <testcase> children. A
        # summary of skipped/failed/errors cannot be hidden by empty testcase
        # bodies, and missing required summary attributes are rejected.
        for attr in ("tests", "failures", "errors"):
            if attr not in suite.attrib:
                return None, f"JUnit <testsuite> is missing required summary attribute '{attr}'"
        actual_by_attr = {
            "tests": len(cases),
            "failures": failed,
            "errors": errors,
            "skipped": skipped,
        }
        for attr, actual in actual_by_attr.items():
            if attr not in suite.attrib:
                continue
            raw_value = suite.attrib[attr]
            try:
                declared = int(raw_value)
            except (TypeError, ValueError):
                return None, f"JUnit testsuite attribute '{attr}' must be a non-negative integer"
            if declared < 0:
                return None, f"JUnit testsuite attribute '{attr}' must be a non-negative integer"
            if declared != actual:
                return None, (
                    f"JUnit testsuite summary '{attr}' declares {declared} but its <testcase> "
                    f"children yield {actual}"
                )
        total_run += len(cases)
        total_passed += passed
        total_failed += failed
        total_errors += errors
        total_skipped += skipped
    if root_name == "testsuites":
        actual_root = {
            "tests": total_run,
            "failures": total_failed,
            "errors": total_errors,
            "skipped": total_skipped,
        }
        for attr, actual in actual_root.items():
            if attr not in root.attrib:
                continue
            raw_value = root.attrib[attr]
            try:
                declared = int(raw_value)
            except (TypeError, ValueError):
                return None, f"JUnit <testsuites> attribute '{attr}' must be a non-negative integer"
            if declared < 0:
                return None, f"JUnit <testsuites> attribute '{attr}' must be a non-negative integer"
            if declared != actual:
                return None, (
                    f"JUnit <testsuites> summary '{attr}' declares {declared} but its child "
                    f"<testsuite> elements yield {actual}"
                )
    counts = CheckCounts(
        tests_run=total_run,
        tests_passed=total_passed,
        tests_failed=total_failed,
        tests_errors=total_errors,
        tests_skipped=total_skipped,
    )
    return _validated_counts(counts)


def _validated_counts(counts: CheckCounts) -> tuple[CheckCounts | None, str | None]:
    mapped = {"tests_run": counts.tests_run, "tests_passed": counts.tests_passed, "tests_failed": counts.tests_failed, "tests_errors": counts.tests_errors, "tests_skipped": counts.tests_skipped}
    return counts_from_mapping(mapped)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def validate_report_bytes(
    data: bytes | None, report_format: str
) -> tuple[CheckCounts | None, str | None]:
    """Parse one already-read report byte string and validate its counts."""

    if report_format not in REPORT_FORMATS:
        return None, f"unsupported report format: {report_format}"
    if data is None:
        if report_format == "junit-xml":
            return None, "JUnit XML report was not written"
        return None, "structured result report was not written"
    if report_format == "spechelix-json":
        return _load_spechelix_json_bytes(data)
    return _load_junit_xml_bytes(data)


def validate_report_file(path: Path, report_format: str) -> tuple[CheckCounts | None, str | None]:
    """Parse *path* according to *report_format* and validate counts.

    The file bytes are read once, then the same bytes are parsed and hashed by
    callers (see ``validate_report_bytes``), so a concurrent replacement cannot
    mix validation of one version with the digest of another.
    """

    if report_format not in REPORT_FORMATS:
        return None, f"unsupported report format: {report_format}"
    if not path.is_file():
        return validate_report_bytes(None, report_format)
    try:
        data = path.read_bytes()
    except OSError as exc:
        label = "JUnit XML" if report_format == "junit-xml" else "structured result"
        return None, f"{label} report cannot be parsed: {exc}"
    return validate_report_bytes(data, report_format)


def result_is_green(counts: Any) -> tuple[bool, str | None]:
    """Check raw recorded counts (from evidence JSON) for a green result."""

    parsed, error = counts_from_mapping(counts)
    return green_result(parsed, error)
