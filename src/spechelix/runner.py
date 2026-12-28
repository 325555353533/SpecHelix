"""Run one trusted shell gate with bounded, concurrent stdout/stderr capture."""

from __future__ import annotations

import os
import select
import signal
import subprocess
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .capture import CAPTURE_VERSION, READ_SIZE, StreamCapture, StreamCaptureResult

CLEANUP_TIMEOUT_SECONDS = 10.0
READER_JOIN_SECONDS = 1.0
FINALIZE_GRACE_SECONDS = 0.5
POLL_SECONDS = 0.01
READER_WAIT_SECONDS = 0.02

_WINDOWS = os.name == "nt"

if _WINDOWS:  # pragma: no cover - exercised on Windows
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x00000004
    _CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _TH32CS_SNAPTHREAD = 0x00000004
    _THREAD_SUSPEND_RESUME = 0x0002
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    _ERROR_BROKEN_PIPE = 109
    _ERROR_NO_DATA = 232
    _ERROR_PIPE_NOT_CONNECTED = 233

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _THREADENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Thread32First.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_THREADENTRY32),
    ]
    _kernel32.Thread32First.restype = wintypes.BOOL
    _kernel32.Thread32Next.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_THREADENTRY32),
    ]
    _kernel32.Thread32Next.restype = wintypes.BOOL
    _kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenThread.restype = wintypes.HANDLE
    _kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    _kernel32.ResumeThread.restype = wintypes.DWORD
    _kernel32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
    ]
    _kernel32.PeekNamedPipe.restype = wintypes.BOOL

    def _win_error(code: int | None = None) -> OSError:
        error_code = ctypes.get_last_error() if code is None else code
        return OSError(error_code, ctypes.FormatError(error_code))

    class _WindowsJob:
        """A kill-on-close Job Object that contains a suspended process tree."""

        def __init__(self) -> None:
            self._handle: int | None = None

        def create(self) -> None:
            handle = _kernel32.CreateJobObjectW(None, None)
            if not handle:
                raise _win_error()
            self._handle = int(handle)
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not _kernel32.SetInformationJobObject(
                ctypes.c_void_p(self._handle),
                _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            ):
                error = _win_error()
                _kernel32.CloseHandle(ctypes.c_void_p(self._handle))
                self._handle = None
                raise error

        def attach(self, process_handle: int) -> None:
            if self._handle is None:
                raise RuntimeError("job object is not created")
            if not _kernel32.AssignProcessToJobObject(
                ctypes.c_void_p(self._handle),
                wintypes.HANDLE(process_handle),
            ):
                raise _win_error()

        def terminate(self) -> None:
            if self._handle is None:
                return
            if not _kernel32.TerminateJobObject(ctypes.c_void_p(self._handle), 1):
                raise _win_error()

        def close(self) -> None:
            if self._handle is None:
                return
            handle = self._handle
            self._handle = None
            if not _kernel32.CloseHandle(ctypes.c_void_p(handle)):
                raise _win_error()

    def _resume_process_threads(pid: int) -> list[int]:
        snapshot = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPTHREAD, 0)
        if not snapshot or int(snapshot) == _INVALID_HANDLE_VALUE:
            raise _win_error()
        resumed: list[int] = []
        try:
            entry = _THREADENTRY32()
            entry.dwSize = ctypes.sizeof(_THREADENTRY32)
            ok = _kernel32.Thread32First(snapshot, ctypes.byref(entry))
            while ok:
                if entry.th32OwnerProcessID == pid:
                    thread = _kernel32.OpenThread(
                        _THREAD_SUSPEND_RESUME,
                        False,
                        entry.th32ThreadID,
                    )
                    if not thread:
                        raise _win_error()
                    try:
                        previous = _kernel32.ResumeThread(thread)
                        if previous == 0xFFFFFFFF:
                            raise _win_error()
                        resumed.append(int(entry.th32ThreadID))
                    finally:
                        _kernel32.CloseHandle(thread)
                ok = _kernel32.Thread32Next(snapshot, ctypes.byref(entry))
        finally:
            _kernel32.CloseHandle(snapshot)
        if not resumed:
            raise OSError("no suspended primary thread found for the gate process")
        return resumed

    def _pipe_available_bytes(fd: int) -> int | None:
        handle = msvcrt.get_osfhandle(fd)
        available = wintypes.DWORD()
        ok = _kernel32.PeekNamedPipe(
            ctypes.c_void_p(handle),
            None,
            0,
            None,
            ctypes.byref(available),
            None,
        )
        if not ok:
            code = ctypes.get_last_error()
            if code in (_ERROR_BROKEN_PIPE, _ERROR_NO_DATA, _ERROR_PIPE_NOT_CONNECTED):
                return None
            raise _win_error(code)
        return int(available.value)


@dataclass(frozen=True, slots=True)
class CommandOutcome:
    """Compact result of one gate command; raw output bytes are never retained."""

    returncode: int | None
    stdout: StreamCaptureResult
    stderr: StreamCaptureResult
    timed_out: bool
    launch_error: str | None = None
    cleanup_error: str | None = None

    @property
    def capture_complete(self) -> bool:
        return (
            self.stdout.complete
            and self.stderr.complete
            and self.cleanup_error is None
        )

    @property
    def capture_error(self) -> str | None:
        parts: list[str] = []
        for name, result in (("stdout", self.stdout), ("stderr", self.stderr)):
            if result.error:
                parts.append(f"{name}: {result.error}")
            elif not result.complete:
                parts.append(f"{name}: capture incomplete")
        if self.cleanup_error:
            parts.append(f"cleanup: {self.cleanup_error}")
        return "; ".join(parts) or None

    def output_fields(self) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        fields.update(self.stdout.output_fields("stdout"))
        fields.update(self.stderr.output_fields("stderr"))
        fields["capture_complete"] = self.capture_complete
        fields["capture_version"] = CAPTURE_VERSION
        error = self.capture_error
        if error:
            fields["capture_error"] = error
        return fields


class _StreamReader:
    """Read one pipe with a bounded block and cooperative cancellation."""

    def __init__(self, name: str, stream: Any) -> None:
        self.name = name
        self._stream = stream
        self._fd = stream.fileno()
        self.capture = StreamCapture()
        self.done = threading.Event()
        self.stop = threading.Event()
        self.result: StreamCaptureResult | None = None
        self._thread = threading.Thread(
            target=self._run,
            name=f"spechelix-{name}-reader",
            daemon=True,
        )

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self.stop.set()

    def join(self, timeout: float) -> None:
        self._thread.join(timeout)

    def abort(self) -> None:
        self.stop.set()
        with suppress(OSError, ValueError):
            self._stream.close()

    def _run(self) -> None:
        eof = False
        error: str | None = None
        try:
            while not self.stop.is_set():
                block = self._read_block()
                if block is None:
                    continue
                if not block:
                    eof = True
                    break
                self.capture.update(block)
            if not eof:
                error = "reader cancelled before end-of-stream"
        except BaseException as exc:
            error = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                result = self.capture.finish(
                    complete=bool(eof and error is None),
                    error=error,
                )
            except BaseException as exc:  # pragma: no cover - defensive last resort
                result = StreamCaptureResult.empty(
                    complete=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            self.result = result
            with suppress(OSError, ValueError):
                self._stream.close()
            self.done.set()

    def _read_block(self) -> bytes | None:
        if _WINDOWS:  # pragma: no cover - exercised on Windows
            available = _pipe_available_bytes(self._fd)
            if available is None:
                return b""
            if available == 0:
                self.stop.wait(READER_WAIT_SECONDS)
                return None
            # PeekNamedPipe says these bytes are ready, so this read cannot
            # block for more data and cancellation stays cooperative.
            return os.read(self._fd, min(READ_SIZE, available))
        ready, _, _ = select.select([self._fd], [], [], READER_WAIT_SECONDS)
        if not ready:
            return None
        return os.read(self._fd, READ_SIZE)


def _kill_process_tree(proc: subprocess.Popen[bytes], *, timeout: float = 5.0) -> None:
    """Best-effort fallback for startup/containment failures.

    This is not the normal Windows cleanup path: a live ``taskkill /T`` cannot
    reach descendants after the root exits (see PR-06 probes).  Normal cleanup
    uses a Job Object on Windows and the dedicated process group on POSIX.
    """

    if _WINDOWS:  # pragma: no cover - exercised on Windows
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=max(0.05, timeout),
                check=False,
                creationflags=_CREATE_NO_WINDOW,
            )
        with suppress(OSError):
            if proc.poll() is None:
                proc.kill()
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        with suppress(OSError):
            proc.kill()


def _request_termination(proc: subprocess.Popen[bytes], job: Any) -> str | None:
    if _WINDOWS:  # pragma: no cover - exercised on Windows
        if job is None:
            _kill_process_tree(proc)
            return None
        try:
            job.terminate()
        except OSError as exc:
            _kill_process_tree(proc)
            return f"could not terminate gate job object: {exc}"
        return None
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return None
    except OSError as exc:
        with suppress(OSError):
            proc.kill()
        return f"could not terminate gate process group: {exc}"
    return None


def _finalize_process_tree(
    proc: subprocess.Popen[bytes],
    job: Any,
    *,
    deadline: float | None = None,
) -> str | None:
    errors: list[str] = []

    def remaining() -> float | None:
        return None if deadline is None else max(0.0, deadline - time.monotonic())

    def brief_wait(limit: float) -> None:
        wait_for = limit if remaining() is None else min(limit, remaining() or 0.0)
        if wait_for > 0:
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=wait_for)

    def kill_with_budget() -> None:
        time_left = remaining()
        _kill_process_tree(proc, timeout=time_left if time_left is not None else 5.0)

    if _WINDOWS:  # pragma: no cover - exercised on Windows
        if job is not None:
            try:
                # Closing a KILL_ON_JOB_CLOSE handle reaps any lingering
                # descendants even when the root and both pipes already ended.
                job.close()
            except OSError as exc:
                errors.append(f"could not close gate job object: {exc}")
                kill_with_budget()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError as exc:
            errors.append(f"could not clean up gate process group: {exc}")
    if proc.poll() is None:
        brief_wait(0.5)
    if proc.poll() is None:
        kill_with_budget()
        brief_wait(1.0)
        if proc.poll() is None:
            errors.append("gate process still running after cleanup")
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            with suppress(OSError, ValueError):
                stream.close()
    return "; ".join(errors) or None


def _cleanup_schedule(now: float) -> tuple[float, float, float]:
    """Reserve bounded time for reader cancellation and final handle cleanup."""

    cleanup_deadline = now + CLEANUP_TIMEOUT_SECONDS
    finalize_reserve = min(
        FINALIZE_GRACE_SECONDS,
        max(0.05, CLEANUP_TIMEOUT_SECONDS * 0.1),
    )
    join_reserve = min(
        READER_JOIN_SECONDS,
        max(0.05, CLEANUP_TIMEOUT_SECONDS * 0.2),
    )
    reader_cancel_at = max(
        now,
        cleanup_deadline - finalize_reserve - join_reserve,
    )
    reader_join_deadline = max(now, cleanup_deadline - finalize_reserve)
    return cleanup_deadline, reader_cancel_at, reader_join_deadline


def _join_readers(readers: list[_StreamReader], *, deadline: float | None = None) -> None:
    if any(not reader.done.is_set() for reader in readers):
        if deadline is None:
            deadline = time.monotonic() + READER_JOIN_SECONDS
        for reader in readers:
            reader.cancel()
        for reader in readers:
            reader.join(max(0.0, deadline - time.monotonic()))
        if any(reader.result is None for reader in readers):
            for reader in readers:
                if reader.result is None:
                    reader.abort()
            for reader in readers:
                if reader.result is None:
                    reader.join(max(0.0, deadline - time.monotonic()))


def run_gate_command(command: str, cwd: Path, timeout: int) -> CommandOutcome:
    """Execute one gate command and return bounded, incremental statistics."""

    empty = StreamCaptureResult.empty()
    job: Any = None
    if _WINDOWS:  # pragma: no cover - exercised on Windows
        job = _WindowsJob()
        try:
            job.create()
        except OSError as exc:
            return CommandOutcome(
                127,
                empty,
                empty,
                False,
                launch_error=f"could not create gate job object: {exc}",
            )

    popen_kwargs: dict[str, Any] = {
        "cwd": cwd,
        "shell": True,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if _WINDOWS:  # pragma: no cover - exercised on Windows
        popen_kwargs["creationflags"] = _CREATE_SUSPENDED | _CREATE_NO_WINDOW
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(command, **popen_kwargs)
    except OSError as exc:
        close_error: str | None = None
        if job is not None:
            try:
                job.close()
            except OSError as job_exc:
                close_error = f"could not close unused gate job object: {job_exc}"
        return CommandOutcome(
            127,
            empty,
            empty,
            False,
            launch_error=str(exc),
            cleanup_error=close_error,
        )

    if _WINDOWS:  # pragma: no cover - exercised on Windows
        try:
            job.attach(proc._handle)
            _resume_process_threads(proc.pid)
        except BaseException as exc:
            # A process outside the job could leak descendants that taskkill
            # cannot reach.  Refuse the gate rather than run uncontained.
            message = f"could not contain gate process tree: {exc}"
            _kill_process_tree(proc)
            close_error = None
            if job is not None:
                try:
                    job.close()
                except OSError as job_exc:
                    close_error = f"could not close failed gate job object: {job_exc}"
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    with suppress(OSError, ValueError):
                        stream.close()
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=2)
            failed = StreamCaptureResult.empty(
                complete=False,
                error=message,
            )
            return CommandOutcome(
                127,
                failed,
                failed,
                False,
                launch_error=message,
                cleanup_error=close_error,
            )

    stdout_reader = _StreamReader("stdout", proc.stdout)
    stderr_reader = _StreamReader("stderr", proc.stderr)
    readers = [stdout_reader, stderr_reader]
    for reader in readers:
        reader.start()

    started = time.monotonic()
    deadline = started + timeout
    reason = "completed"
    timed_out = False
    cleanup_error: str | None = None
    cleanup_deadline: float | None = None
    reader_cancel_at: float | None = None
    reader_join_deadline: float | None = None
    while True:
        now = time.monotonic()
        if reason == "completed":
            reader_failed = any(
                reader.done.is_set()
                and (reader.result is None or not reader.result.complete)
                for reader in readers
            )
            if reader_failed:
                reason = "capture"
                (
                    cleanup_deadline,
                    reader_cancel_at,
                    reader_join_deadline,
                ) = _cleanup_schedule(now)
                cleanup_error = _request_termination(proc, job) or cleanup_error
                continue
            if proc.poll() is not None and all(reader.done.is_set() for reader in readers):
                break
            if now >= deadline:
                reason = "timeout"
                timed_out = True
                (
                    cleanup_deadline,
                    reader_cancel_at,
                    reader_join_deadline,
                ) = _cleanup_schedule(now)
                cleanup_error = _request_termination(proc, job) or cleanup_error
                continue
            remaining = deadline - now
            if proc.poll() is None:
                with suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=max(0.001, min(POLL_SECONDS, remaining)))
            else:
                time.sleep(max(0.001, min(POLL_SECONDS, remaining)))
            continue

        if all(reader.done.is_set() for reader in readers) and proc.poll() is not None:
            break
        if reader_cancel_at is not None and now >= reader_cancel_at:
            for reader in readers:
                reader.cancel()
            break
        step = min(POLL_SECONDS, max(0.001, (cleanup_deadline or now) - now))
        if proc.poll() is None:
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=step)
        else:
            time.sleep(step)

    _join_readers(readers, deadline=reader_join_deadline)
    results: list[StreamCaptureResult] = []
    for reader in readers:
        if reader.result is None:
            results.append(
                reader.capture.finish(
                    complete=False,
                    error=f"{reader.name} reader did not stop after cancellation",
                )
            )
        else:
            results.append(reader.result)
    final_cleanup_error = _finalize_process_tree(proc, job, deadline=cleanup_deadline)
    if final_cleanup_error:
        cleanup_error = (
            f"{cleanup_error}; {final_cleanup_error}"
            if cleanup_error
            else final_cleanup_error
        )
    return CommandOutcome(
        returncode=None if timed_out else proc.returncode,
        stdout=results[0],
        stderr=results[1],
        timed_out=timed_out,
        launch_error=None,
        cleanup_error=cleanup_error,
    )


__all__ = [
    "CLEANUP_TIMEOUT_SECONDS",
    "CommandOutcome",
    "run_gate_command",
]
