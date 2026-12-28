"""Real-process tests for bounded dual-stream gate execution."""

from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

import pytest

from spechelix import capture, runner
from spechelix.capture import StreamCaptureResult
from spechelix.runner import CommandOutcome, run_gate_command


def _command(script: Path, *args: object) -> str:
    parts = [sys.executable, str(script), *(str(arg) for arg in args)]
    if os.name == "nt":
        return subprocess.list2cmdline(parts)
    return shlex.join(parts)


def _script(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259 and kernel32.WaitForSingleObject(handle, 0) == 0x102
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat = Path(f"/proc/{pid}/stat")
    if stat.is_file():
        try:
            if stat.read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0] == "Z":
                return False
        except (OSError, IndexError):
            pass
    return True


def _wait_dead(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _pid_alive(pid)


def _kill_pid(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        with suppress(ProcessLookupError):
            os.kill(pid, 9)


def test_empty_command_is_complete_with_empty_hashes(tmp_path: Path) -> None:
    outcome = run_gate_command(_command(_script(tmp_path, "empty.py", "")), tmp_path, 10)
    assert outcome.returncode == 0
    assert outcome.timed_out is False
    assert outcome.launch_error is None
    assert outcome.cleanup_error is None
    assert outcome.capture_complete is True
    for stream in (outcome.stdout, outcome.stderr):
        assert stream.byte_count == 0 and stream.line_count == 0
        assert stream.sha256 == hashlib.sha256(b"").hexdigest()
        assert stream.head == stream.tail == ""
        assert stream.complete is True


def test_stdout_and_stderr_are_captured_separately_with_exit_code(tmp_path: Path) -> None:
    script = _script(
        tmp_path,
        "both.py",
        "import sys\n"
        "sys.stdout.buffer.write(b'out one\\nout two\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stderr.buffer.write(b'err one\\r\\nerr two\\n')\n"
        "sys.stderr.buffer.flush()\n"
        "sys.exit(4)\n",
    )
    outcome = run_gate_command(_command(script), tmp_path, 10)
    assert outcome.returncode == 4
    assert outcome.capture_complete is True
    assert outcome.stdout.tail == "out one\nout two\n"
    assert outcome.stdout.line_count == 2
    assert outcome.stderr.tail == "err one\r\nerr two\n"
    assert outcome.stderr.line_count == 2
    assert outcome.stdout.byte_count == len(b"out one\nout two\n")
    assert outcome.stderr.byte_count == len(b"err one\r\nerr two\n")


def test_concurrent_large_dual_streams_do_not_deadlock(tmp_path: Path) -> None:
    script = _script(
        tmp_path,
        "dual.py",
        "import sys\n"
        "out_block = b'out-line-0123456789\\n' * 3276\n"
        "out_block = out_block[:65536]\n"
        "err_block = b'err-line-9876543210\\r\\n' * 3276\n"
        "err_block = err_block[:65536]\n"
        "for _ in range(64):\n"
        "    sys.stdout.buffer.write(out_block)\n"
        "    sys.stdout.buffer.flush()\n"
        "    sys.stderr.buffer.write(err_block)\n"
        "    sys.stderr.buffer.flush()\n",
    )
    started = time.monotonic()
    outcome = run_gate_command(_command(script), tmp_path, 15)
    elapsed = time.monotonic() - started
    assert elapsed < 15
    assert outcome.returncode == 0
    assert outcome.capture_complete is True
    out_block = (b"out-line-0123456789\n" * 3276)[:65536]
    err_block = (b"err-line-9876543210\r\n" * 3276)[:65536]
    out_hash = hashlib.sha256()
    err_hash = hashlib.sha256()
    for _ in range(64):
        out_hash.update(out_block)
        err_hash.update(err_block)
    assert outcome.stdout.byte_count == 64 * len(out_block)
    assert outcome.stderr.byte_count == 64 * len(err_block)
    assert outcome.stdout.sha256 == out_hash.hexdigest()
    assert outcome.stderr.sha256 == err_hash.hexdigest()
    assert len(outcome.stdout.tail) == 4000
    assert len(outcome.stderr.tail) == 4000
    assert outcome.stdout.tail_truncated and outcome.stderr.tail_truncated


def test_timeout_kills_tree_when_parent_already_exited_and_descendant_holds_pipes(
    tmp_path: Path,
) -> None:
    child_pid_file = tmp_path / "child.pid"
    child = _script(
        tmp_path,
        "child.py",
        "import time\ntime.sleep(60)\n",
    )
    parent = _script(
        tmp_path,
        "parent.py",
        "import pathlib, subprocess, sys, time\n"
        f"child = subprocess.Popen([sys.executable, {str(child)!r}])\n"
        f"pathlib.Path({str(child_pid_file)!r}).write_text(str(child.pid), encoding='ascii')\n"
        "print('parent finished', flush=True)\n",
    )
    pid = None
    try:
        started = time.monotonic()
        outcome = run_gate_command(_command(parent), tmp_path, 1)
        elapsed = time.monotonic() - started
        assert pid is not None or child_pid_file.is_file()
        pid = int(child_pid_file.read_text(encoding="ascii"))
        assert elapsed < 6.0, f"cleanup waited for the descendant: {elapsed:.2f}s"
        assert outcome.timed_out is True
        assert outcome.returncode is None
        assert outcome.capture_complete is True
        assert "parent finished" in outcome.stdout.tail
        assert _wait_dead(pid, timeout=3.0)
    finally:
        if pid is not None and _pid_alive(pid):
            _kill_pid(pid)


def test_timeout_kills_a_live_root_and_preserves_partial_output(tmp_path: Path) -> None:
    script = _script(
        tmp_path,
        "live-root.py",
        "import sys, time\n"
        "sys.stdout.write('before-timeout\\n')\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write('err-before-timeout\\n')\n"
        "sys.stderr.flush()\n"
        "time.sleep(60)\n",
    )
    started = time.monotonic()
    outcome = run_gate_command(_command(script), tmp_path, 1)
    elapsed = time.monotonic() - started
    assert elapsed < 6.0
    assert outcome.timed_out is True
    assert outcome.returncode is None
    assert outcome.capture_complete is True
    assert "before-timeout" in outcome.stdout.tail
    assert "err-before-timeout" in outcome.stderr.tail


def test_successful_parent_exit_still_cleans_a_detached_background_child(tmp_path: Path) -> None:
    child_pid_file = tmp_path / "background.pid"
    child = _script(tmp_path, "background.py", "import time\ntime.sleep(60)\n")
    parent = _script(
        tmp_path,
        "spawn-background.py",
        "import pathlib, subprocess, sys\n"
        f"child = subprocess.Popen([sys.executable, {str(child)!r}], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        f"pathlib.Path({str(child_pid_file)!r}).write_text(str(child.pid), encoding='ascii')\n"
        "print('parent done', flush=True)\n",
    )
    pid = None
    try:
        started = time.monotonic()
        outcome = run_gate_command(_command(parent), tmp_path, 10)
        elapsed = time.monotonic() - started
        assert elapsed < 6.0
        pid = int(child_pid_file.read_text(encoding="ascii"))
        assert outcome.returncode == 0
        assert outcome.timed_out is False
        assert outcome.capture_complete is True
        assert _wait_dead(pid, timeout=3.0)
    finally:
        if pid is not None and _pid_alive(pid):
            _kill_pid(pid)


def test_launch_failure_is_reported_separately_with_empty_capture(tmp_path: Path) -> None:
    missing_cwd = tmp_path / "does-not-exist"
    outcome = run_gate_command("echo should-not-run", missing_cwd, 5)
    assert outcome.returncode == 127
    assert outcome.launch_error
    assert outcome.timed_out is False
    assert outcome.stdout.byte_count == 0 and outcome.stderr.byte_count == 0
    assert outcome.stdout.sha256 == hashlib.sha256(b"").hexdigest()
    assert outcome.stderr.sha256 == hashlib.sha256(b"").hexdigest()
    assert outcome.capture_complete is True


def test_reader_exception_marks_capture_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_update(self, block: bytes) -> None:
        raise RuntimeError("capture exploded")

    monkeypatch.setattr(capture.StreamCapture, "update", broken_update)
    script = _script(
        tmp_path,
        "prints.py",
        "import sys\nsys.stdout.write('hello\\n')\nsys.stdout.flush()\n",
    )
    outcome = run_gate_command(_command(script), tmp_path, 5)
    assert outcome.capture_complete is False
    assert outcome.stdout.complete is False
    assert "capture exploded" in (outcome.stdout.error or "")
    assert "capture exploded" in (outcome.capture_error or "")
    assert outcome.launch_error is None
    assert outcome.output_fields()["capture_complete"] is False
    assert outcome.output_fields()["capture_version"] == capture.CAPTURE_VERSION


def test_output_fields_add_capture_metadata_without_dropping_old_keys(tmp_path: Path) -> None:
    outcome = run_gate_command(
        _command(_script(tmp_path, "small.py", "print('ok')\n")),
        tmp_path,
        10,
    )
    fields = outcome.output_fields()
    for key in (
        "stdout_sha256",
        "stderr_sha256",
        "stdout_bytes",
        "stderr_bytes",
        "stdout_lines",
        "stderr_lines",
        "stdout_tail",
        "stderr_tail",
        "stdout_tail_truncated",
        "stderr_tail_truncated",
        "stdout_head",
        "stderr_head",
        "stdout_head_truncated",
        "stderr_head_truncated",
        "capture_complete",
        "capture_version",
    ):
        assert key in fields, key
    assert fields["capture_complete"] is True
    assert fields["capture_version"] == 1
    assert "capture_error" not in fields


def test_outcome_reports_incomplete_stream_without_explicit_error_and_cleanup_error() -> None:
    incomplete = StreamCaptureResult.empty(complete=False)
    outcome = CommandOutcome(
        0,
        incomplete,
        StreamCaptureResult.empty(),
        False,
        cleanup_error="cleanup failed",
    )
    assert outcome.capture_complete is False
    error = outcome.capture_error or ""
    assert "stdout: capture incomplete" in error
    assert "cleanup: cleanup failed" in error
    assert outcome.output_fields()["capture_complete"] is False


def test_cleanup_deadline_cancels_readers_and_marks_capture_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "CLEANUP_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(
        runner,
        "_request_termination",
        lambda proc, job: "simulated termination failure",
    )
    script = _script(tmp_path, "never-ends.py", "import time\ntime.sleep(60)\n")
    started = time.monotonic()
    outcome = run_gate_command(_command(script), tmp_path, 1)
    elapsed = time.monotonic() - started
    assert elapsed < 6.0
    assert outcome.timed_out is True
    assert outcome.capture_complete is False
    assert "simulated termination failure" in (outcome.cleanup_error or "")
    assert "reader cancelled before end-of-stream" in (outcome.capture_error or "")
    assert not [thread for thread in threading.enumerate() if thread.name.startswith("spechelix-")]


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object containment")
def test_job_object_creation_failure_is_a_launch_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_create(self) -> None:
        raise OSError("no job objects available")

    monkeypatch.setattr(runner._WindowsJob, "create", fail_create)
    outcome = run_gate_command(_command(_script(tmp_path, "never.py", "print('ran')\n")), tmp_path, 5)
    assert outcome.returncode == 127
    assert outcome.launch_error and "no job objects available" in outcome.launch_error
    assert outcome.timed_out is False
    assert outcome.capture_complete is True


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object containment")
def test_job_attachment_failure_refuses_to_run_uncontained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "gate-ran.txt"
    script = _script(
        tmp_path,
        "writes-marker.py",
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran', encoding='utf-8')\n",
    )

    def fail_attach(self, process_handle: int) -> None:
        raise OSError("assign failed")

    monkeypatch.setattr(runner._WindowsJob, "attach", fail_attach)
    outcome = run_gate_command(_command(script), tmp_path, 5)
    assert outcome.returncode == 127
    assert outcome.launch_error and "could not contain gate process tree" in outcome.launch_error
    assert "assign failed" in outcome.launch_error
    assert outcome.capture_complete is False
    assert marker.exists() is False


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object cleanup")
def test_job_close_failure_marks_capture_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_close = runner._WindowsJob.close

    def close_then_fail(self) -> None:
        original_close(self)
        raise OSError("job close failed")

    monkeypatch.setattr(runner._WindowsJob, "close", close_then_fail)
    outcome = run_gate_command(
        _command(_script(tmp_path, "ok.py", "print('ok')\n")),
        tmp_path,
        5,
    )
    assert outcome.returncode == 0
    assert outcome.capture_complete is False
    assert "job close failed" in (outcome.cleanup_error or "")
    assert "cleanup: could not close gate job object: job close failed" in (
        outcome.capture_error or ""
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object fallback")
def test_job_termination_failure_falls_back_to_taskkill_and_fails_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_terminate(self) -> None:
        raise OSError("terminate failed")

    monkeypatch.setattr(runner._WindowsJob, "terminate", fail_terminate)
    script = _script(tmp_path, "slow.py", "import time\ntime.sleep(60)\n")
    started = time.monotonic()
    outcome = run_gate_command(_command(script), tmp_path, 1)
    elapsed = time.monotonic() - started
    assert elapsed < 6.0
    assert outcome.timed_out is True
    assert outcome.capture_complete is False
    assert "could not terminate gate job object" in (outcome.cleanup_error or "")
    assert "terminate failed" in (outcome.cleanup_error or "")


def test_join_readers_aborts_an_unresponsive_reader() -> None:
    class _NeverDoneReader:
        name = "never-done"

        def __init__(self) -> None:
            self.done = threading.Event()
            self.result = None
            self.aborted = False

        def cancel(self) -> None:
            pass

        def join(self, timeout: float) -> None:
            pass

        def abort(self) -> None:
            self.aborted = True

    fake = _NeverDoneReader()
    runner._join_readers([fake])
    assert fake.aborted is True


def test_reader_abort_sets_stop_and_closes_its_stream() -> None:
    read_fd, write_fd = os.pipe()
    stream = os.fdopen(read_fd, "rb", buffering=0)
    try:
        reader = runner._StreamReader("abort", stream)
        reader.abort()
        assert reader.stop.is_set()
        assert stream.closed
    finally:
        with suppress(OSError):
            os.close(write_fd)
