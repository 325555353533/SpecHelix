"""Service-level evidence and failure-closed integration for PR-06."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import pytest
from conftest import cdir, make_verified, populate_single, set_tasks

from spechelix import runner
from spechelix import service as service_module
from spechelix.capture import StreamCaptureResult
from spechelix.runner import CommandOutcome
from spechelix.service import SpecHelix

CID = "capture"
GREEN_COUNTS = {
    "schema_version": 1,
    "tests_run": 1,
    "tests_passed": 1,
    "tests_failed": 0,
    "tests_errors": 0,
    "tests_skipped": 0,
}


def _evidence(svc: SpecHelix, change_id: str = CID) -> tuple[Path, dict]:
    files = sorted((cdir(svc.root, change_id) / "evidence" / "gates" / "tests").glob("*.json"))
    assert files
    return files[-1], json.loads(files[-1].read_text(encoding="utf-8"))


def test_prove_writes_bounded_capture_fields_with_legacy_shape(svc: SpecHelix) -> None:
    change_id = "capture-fields"
    svc.new_change(change_id, "Capture fields", track="light", capabilities=["auth"], author="Alice")
    script = (
        "import sys\n"
        "stdout = b'first\\r\\nsecond\\n' + ('中' * 1500).encode() + b'\\xfftail-without-newline'\n"
        "sys.stdout.buffer.write(stdout)\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stderr.buffer.write(b'err\\r\\nsecond-err\\n')\n"
        "sys.stderr.buffer.flush()\n"
    )
    populate_single(
        svc,
        change_id,
        track="light",
        script="emit.py",
        script_code=script,
    )
    set_tasks(svc, change_id)
    result = svc.prove(change_id)
    assert result["passed"] is True, result

    _, record = _evidence(svc, change_id)
    stdout = b"first\r\nsecond\n" + ("中" * 1500).encode() + b"\xfftail-without-newline"
    stderr = b"err\r\nsecond-err\n"
    stdout_text = stdout.decode("utf-8", errors="replace")
    stderr_text = stderr.decode("utf-8", errors="replace")
    output = record["output"]
    assert output["stdout_sha256"] == hashlib.sha256(stdout).hexdigest()
    assert output["stderr_sha256"] == hashlib.sha256(stderr).hexdigest()
    assert output["stdout_bytes"] == len(stdout)
    assert output["stderr_bytes"] == len(stderr)
    assert output["stdout_lines"] == len(stdout_text.splitlines())
    assert output["stderr_lines"] == len(stderr_text.splitlines())
    assert output["stdout_tail"] == stdout_text[-4000:]
    assert output["stderr_tail"] == stderr_text[-4000:]
    assert output["stdout_tail_truncated"] == (len(stdout_text) > 4000)
    assert output["stderr_tail_truncated"] == (len(stderr_text) > 4000)
    assert output["stdout_head"] == stdout_text[:4000]
    assert output["stderr_head"] == stderr_text[:4000]
    assert output["stdout_head_truncated"] == (len(stdout_text) > 4000)
    assert output["stderr_head_truncated"] == (len(stderr_text) > 4000)
    assert output["capture_complete"] is True
    assert output["capture_version"] == 1
    assert "capture_error" not in output
    assert record["launch_error"] is None
    assert svc.check(change_id)[0].gate_statuses[0].state == "passed"


def test_timeout_evidence_hashes_only_real_output_not_timeout_note(svc: SpecHelix) -> None:
    change_id = "capture-timeout"
    svc.new_change(change_id, "Timeout capture", track="light", capabilities=["auth"], author="Alice")
    script = (
        "import sys, time\n"
        "sys.stdout.buffer.write(b'before-timeout\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stderr.buffer.write(b'err-before-timeout\\n')\n"
        "sys.stderr.buffer.flush()\n"
        "time.sleep(60)\n"
    )
    populate_single(
        svc,
        change_id,
        track="light",
        script="slow-output.py",
        script_code=script,
    )
    started = time.monotonic()
    result = svc.prove(change_id, timeout=1)
    elapsed = time.monotonic() - started
    assert elapsed < 6.0, elapsed
    assert result["passed"] is False
    item = result["results"][0]
    assert item["timed_out"] is True
    assert "Timed out" in item["detail"]
    _, record = _evidence(svc, change_id)
    output = record["output"]
    assert record["timed_out"] is True and record["passed"] is False
    assert output["stdout_bytes"] == len(b"before-timeout\n")
    assert output["stderr_bytes"] == len(b"err-before-timeout\n")
    assert output["stdout_sha256"] == hashlib.sha256(b"before-timeout\n").hexdigest()
    assert output["stderr_sha256"] == hashlib.sha256(b"err-before-timeout\n").hexdigest()
    assert output["stdout_tail"] == "before-timeout\n"
    assert output["stderr_tail"] == "err-before-timeout\n"
    assert output["capture_complete"] is True
    assert "Timed out" not in output["stdout_tail"]
    assert "Timed out" not in output["stderr_tail"]


def test_launch_failure_is_separate_from_raw_output_digest(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "capture-launch"
    svc.new_change(change_id, "Launch capture", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="light")
    empty = StreamCaptureResult.empty()

    def launch_error(command: str, cwd: Path, timeout: int) -> CommandOutcome:
        return CommandOutcome(127, empty, empty, False, launch_error="launch failed")

    monkeypatch.setattr(service_module, "_run_gate_command", launch_error)
    result = svc.prove(change_id)
    assert result["passed"] is False
    item = result["results"][0]
    assert "could not start gate command: launch failed" in item["detail"]
    _, record = _evidence(svc, change_id)
    output = record["output"]
    assert record["launch_error"] == "launch failed"
    assert record["exit_code"] == 127
    assert output["stdout_sha256"] == hashlib.sha256(b"").hexdigest()
    assert output["stderr_sha256"] == hashlib.sha256(b"").hexdigest()
    assert output["stdout_bytes"] == 0 and output["stderr_bytes"] == 0
    assert output["stderr_tail"] == ""
    assert "launch failed" not in output["stderr_tail"]
    assert output["capture_complete"] is True
    report = svc.check(change_id)[0]
    assert report.gate_statuses[0].state == "failed"
    assert "launch error: launch failed" in report.gate_statuses[0].detail
    assert "output capture incomplete" not in report.gate_statuses[0].detail


@pytest.mark.parametrize("failure", ["stream", "cleanup"])
def test_incomplete_capture_fails_even_with_exit_zero_green_report(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    change_id = f"capture-incomplete-{failure}"
    svc.new_change(change_id, "Incomplete capture", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="light")

    def incomplete(command: str, cwd: Path, timeout: int) -> CommandOutcome:
        report_path = cdir(svc.root, change_id) / "evidence" / "reports" / "tests.json"
        report_path.write_text(json.dumps(GREEN_COUNTS), encoding="utf-8")
        empty = StreamCaptureResult.empty()
        if failure == "stream":
            lost = StreamCaptureResult.empty(complete=False, error="pipe reader failed")
            return CommandOutcome(0, lost, empty, False)
        return CommandOutcome(0, empty, empty, False, cleanup_error="job close failed")

    monkeypatch.setattr(service_module, "_run_gate_command", incomplete)
    result = svc.prove(change_id)
    assert result["passed"] is False
    item = result["results"][0]
    assert item["exit_code"] == 0
    assert "output capture incomplete" in item["detail"]
    expected = "pipe reader failed" if failure == "stream" else "job close failed"
    assert expected in item["detail"]
    _, record = _evidence(svc, change_id)
    assert record["passed"] is False
    assert record["result_ok"] is True
    assert record["output"]["capture_complete"] is False
    assert expected in record["output"]["capture_error"]
    report = svc.check(change_id)[0]
    assert "gate-failed" in {issue.code for issue in report.errors}
    assert report.gate_statuses[0].state == "failed"


@pytest.mark.parametrize(
    "tamper",
    ["capture_false", "capture_error", "launch_error", "capture_complete_type"],
)
def test_forged_passed_evidence_cannot_override_incomplete_capture(
    svc: SpecHelix, tamper: str
) -> None:
    change_id = "capture-forged"
    assert make_verified(svc, change_id, track="light")["verified"]
    path, data = _evidence(svc, change_id)
    if tamper == "capture_false":
        data["output"]["capture_complete"] = False
    elif tamper == "capture_error":
        data["output"]["capture_complete"] = True
        data["output"]["capture_error"] = "forged capture failure"
    elif tamper == "launch_error":
        data["launch_error"] = "forged launch failure"
    else:
        data["output"]["capture_complete"] = "false"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = svc.check(change_id)[0]
    assert report.verified is False
    assert "invalid-evidence" in {issue.code for issue in report.errors}
    assert report.gate_statuses[0].state == "invalid"
    if tamper == "capture_complete_type":
        assert "must be a boolean" in report.gate_statuses[0].detail


def test_old_evidence_without_new_capture_fields_remains_compatible(svc: SpecHelix) -> None:
    change_id = "capture-legacy"
    assert make_verified(svc, change_id, track="light")["verified"]
    path, data = _evidence(svc, change_id)
    for key in (
        "stdout_head",
        "stderr_head",
        "stdout_head_truncated",
        "stderr_head_truncated",
        "capture_complete",
        "capture_version",
        "capture_error",
    ):
        data["output"].pop(key, None)
    data.pop("launch_error", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    report = svc.check(change_id)[0]
    assert report.verified is True, [issue.to_dict() for issue in report.errors]
    assert report.gate_statuses[0].state == "passed"


def test_timeout_detail_includes_capture_incomplete_when_both_occur(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "capture-timeout-incomplete"
    svc.new_change(change_id, "Timeout incomplete", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="light")
    lost = StreamCaptureResult.empty(complete=False, error="reader cancelled")

    def timed_out_incomplete(command: str, cwd: Path, timeout: int) -> CommandOutcome:
        return CommandOutcome(None, lost, StreamCaptureResult.empty(), True)

    monkeypatch.setattr(service_module, "_run_gate_command", timed_out_incomplete)
    result = svc.prove(change_id, timeout=1)
    item = result["results"][0]
    assert item["timed_out"] is True
    assert "Timed out after 1 seconds." in item["detail"]
    assert "Output capture incomplete:" in item["detail"]
    assert "reader cancelled" in item["detail"]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object cleanup path")
def test_real_runner_job_close_failure_fails_service_even_with_green_report(
    svc: SpecHelix, monkeypatch: pytest.MonkeyPatch
) -> None:
    change_id = "capture-real-cleanup"
    original_close = runner._WindowsJob.close

    def close_then_fail(self) -> None:
        original_close(self)
        raise OSError("injected close failure")

    monkeypatch.setattr(runner._WindowsJob, "close", close_then_fail)
    svc.new_change(change_id, "Real cleanup failure", track="light", capabilities=["auth"], author="Alice")
    populate_single(svc, change_id, track="light")
    set_tasks(svc, change_id)
    result = svc.prove(change_id)
    assert result["passed"] is False
    item = result["results"][0]
    assert item["exit_code"] == 0
    assert "output capture incomplete" in item["detail"]
    assert "injected close failure" in item["detail"]
    _, record = _evidence(svc, change_id)
    assert record["result_ok"] is True
    assert record["passed"] is False
    assert record["output"]["capture_complete"] is False
    assert "injected close failure" in record["output"]["capture_error"]
    report = svc.check(change_id)[0]
    assert report.verified is False
    assert report.gate_statuses[0].state == "failed"
