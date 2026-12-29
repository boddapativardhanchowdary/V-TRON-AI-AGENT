"""Windows Job Object & PID-verified process-tree guard preventing orphan Chromium trees."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_KERNEL32: Any = None

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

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
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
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

    class _FILETIME(ctypes.Structure):
        _fields_ = [
            ("dwLowDateTime", wintypes.DWORD),
            ("dwHighDateTime", wintypes.DWORD),
        ]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    _k32.GetProcessTimes.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _KERNEL32 = _k32


def _resolve_system_taskkill() -> str | None:
    """Resolve taskkill.exe strictly from %SystemRoot%\\System32 (never untrusted PATH)."""
    sys_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR")
    if not sys_root:
        return None
    candidate = Path(sys_root) / "System32" / "taskkill.exe"
    return str(candidate) if candidate.is_file() else None


def _read_create_time_from_handle(proc_handle: Any) -> int | None:
    if sys.platform != "win32" or _KERNEL32 is None or not proc_handle:
        return None
    creation = _FILETIME()
    exit_t = _FILETIME()
    kernel_t = _FILETIME()
    user_t = _FILETIME()
    ok = _KERNEL32.GetProcessTimes(
        proc_handle,
        ctypes.byref(creation),
        ctypes.byref(exit_t),
        ctypes.byref(kernel_t),
        ctypes.byref(user_t),
    )
    if not ok:
        return None
    return (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)


def _get_win_process_create_time(pid: int) -> int | None:
    """Read Windows process creation FILETIME (64-bit) to prevent PID-reuse kill races."""
    if sys.platform != "win32" or _KERNEL32 is None or pid <= 0:
        return None
    handle = _KERNEL32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        return _read_create_time_from_handle(handle)
    finally:
        _KERNEL32.CloseHandle(handle)


class WindowsJobObject:
    """Owns a Windows Job Object configured with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE."""

    def __init__(self) -> None:
        self._handle: int | None = None
        if sys.platform != "win32" or _KERNEL32 is None:
            return
        handle = _KERNEL32.CreateJobObjectW(None, None)
        if not handle:
            return
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _KERNEL32.SetInformationJobObject(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            _KERNEL32.CloseHandle(handle)
            return
        self._handle = int(handle)

    @property
    def active(self) -> bool:
        return self._handle is not None

    def assign_handle(self, proc_handle: Any) -> bool:
        """Assign an already-opened process handle atomically into this Job Object."""
        if sys.platform != "win32" or _KERNEL32 is None or self._handle is None or not proc_handle:
            return False
        return bool(_KERNEL32.AssignProcessToJobObject(self._handle, proc_handle))

    def assign_pid(self, pid: int) -> bool:
        """Open process handle and assign PID to this Job Object."""
        if sys.platform != "win32" or _KERNEL32 is None or self._handle is None or pid <= 0:
            return False
        proc_handle = _KERNEL32.OpenProcess(
            _PROCESS_SET_QUOTA | _PROCESS_TERMINATE,
            False,
            int(pid),
        )
        if not proc_handle:
            return False
        try:
            return self.assign_handle(proc_handle)
        finally:
            _KERNEL32.CloseHandle(proc_handle)

    def terminate(self, exit_code: int = 1) -> bool:
        """Terminate all processes inside this Job Object and release its handle."""
        if sys.platform != "win32" or _KERNEL32 is None or self._handle is None:
            return False
        ok = bool(_KERNEL32.TerminateJobObject(self._handle, int(exit_code)))
        self.close()
        return ok

    def close(self) -> None:
        if sys.platform != "win32" or _KERNEL32 is None or self._handle is None:
            return
        handle = self._handle
        self._handle = None
        _KERNEL32.CloseHandle(handle)

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


@dataclass(slots=True)
class _TrackedProcess:
    pid: int
    job: WindowsJobObject | None
    create_time: int | None
    assigned_to_job: bool


def terminate_pid_tree_verified(pid: int, *, expected_create_time: int | None = None) -> bool:
    """Terminate a process tree with shell=False; verifies Windows create_time if known."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        if expected_create_time is not None:
            current_ct = _get_win_process_create_time(pid)
            if current_ct is None or current_ct != expected_create_time:
                return False  # Process already exited or PID reused!
        taskkill = _resolve_system_taskkill()
        if taskkill is None:
            return False
        res = subprocess.run(  # noqa: S603
            [taskkill, "/T", "/F", "/PID", str(int(pid))],
            capture_output=True,
            timeout=5,
            check=False,
            shell=False,
        )
        return res.returncode == 0
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
        return True
    except OSError:
        try:
            os.kill(pid, signal.SIGKILL)
            return True
        except OSError:
            return False


class ProcessGuard:
    """Thread-safe registry tracking active browser process trees for cancel / kill switch."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tracked: dict[int, _TrackedProcess] = {}

    def register(self, pid: int) -> None:
        if not isinstance(pid, int) or pid <= 0:
            return
        job: WindowsJobObject | None = None
        assigned = False
        create_time: int | None = None
        if sys.platform == "win32" and _KERNEL32 is not None:
            # Open single handle to atomically read creation time & assign into Job Object
            proc_handle = _KERNEL32.OpenProcess(
                _PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_QUERY_LIMITED_INFORMATION,
                False,
                int(pid),
            )
            if proc_handle:
                try:
                    create_time = _read_create_time_from_handle(proc_handle)
                    candidate_job = WindowsJobObject()
                    if candidate_job.active and candidate_job.assign_handle(proc_handle):
                        job = candidate_job
                        assigned = True
                    else:
                        candidate_job.close()
                finally:
                    _KERNEL32.CloseHandle(proc_handle)
        with self._lock:
            old = self._tracked.pop(pid, None)
            self._tracked[pid] = _TrackedProcess(
                pid=pid,
                job=job,
                create_time=create_time,
                assigned_to_job=assigned,
            )
        if old is not None and old.job is not None:
            old.job.close()

    def unregister(self, pid: int) -> None:
        with self._lock:
            entry = self._tracked.pop(pid, None)
        if entry is not None and entry.job is not None:
            entry.job.close()

    def _kill_entry(self, entry: _TrackedProcess) -> bool:
        job_killed = False
        if entry.assigned_to_job and entry.job is not None:
            try:
                job_killed = entry.job.terminate()
            except Exception:
                entry.job.close()
        # Always run verified process-tree kill too so pre-existing child renderers cannot survive
        tree_killed = terminate_pid_tree_verified(
            entry.pid, expected_create_time=entry.create_time
        )
        return job_killed or tree_killed

    def terminate_pid(self, pid: int) -> bool:
        with self._lock:
            entry = self._tracked.pop(pid, None)
        if entry is None:
            return False
        return self._kill_entry(entry)

    def terminate_all(self) -> int:
        with self._lock:
            entries = list(self._tracked.values())
            self._tracked.clear()
        return sum(1 for entry in entries if self._kill_entry(entry))

    def count(self) -> int:
        with self._lock:
            return len(self._tracked)


DEFAULT_PROCESS_GUARD = ProcessGuard()
