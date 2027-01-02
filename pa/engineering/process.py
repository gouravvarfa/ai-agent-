"""Runs one program: no shell, a time limit, an output limit, and nothing of it left behind when it ends."""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .errors import EngineeringError

HEAD, TAIL = 20_000, 60_000   # characters of output that are kept: errors stand at the end
WINDOWS = os.name == "nt"


@dataclass(frozen=True)
class Result:
    argv: tuple[str, ...]
    exit_code: int | None      # None: it was stopped
    output: str
    seconds: float
    stopped: str = ""          # "" / timeout / cancelled

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.stopped


class _Kept:
    """The beginning and the end of the output."""

    def __init__(self) -> None:
        self.head, self.tail, self.cut = b"", b"", False

    def add(self, piece: bytes) -> None:
        room = HEAD - len(self.head)
        if room > 0:
            self.head, piece = self.head + piece[:room], piece[room:]
        self.tail += piece
        if len(self.tail) > TAIL:
            self.tail, self.cut = self.tail[-TAIL:], True

    def text(self) -> str:
        middle = b"\n... (output cut here) ...\n" if self.cut else b""
        return (self.head + middle + self.tail).decode("utf-8", "replace").replace("\r\n", "\n")


def basic_env(home: Path, path: str | None = None, **extra: str) -> dict[str, str]:
    """Nothing of this server's own environment except what programs need to start: no keys, no passwords."""
    home.mkdir(parents=True, exist_ok=True)
    keep = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
            "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env["PATH"] = path or os.environ.get("PATH", "")
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR"):
        env[name] = str(home)
    return {**env, **extra}


def run(argv: list[str], cwd: Path, env: dict[str, str], timeout: float, cancelled: Callable[[], bool] = lambda: False,
        memory_mb: int = 0, stdin: bytes | None = None, on_stop: Callable[[], None] | None = None) -> Result:
    started, kept = time.monotonic(), _Kept()
    flags = (0x00000004 | 0x08000000) if WINDOWS else 0   # suspended until it is inside the job; no window
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags,
                             start_new_session=not WINDOWS)
    except OSError as exc:
        raise EngineeringError(f"{Path(argv[0]).name} could not be started ({type(exc).__name__}).") from None
    job = None
    try:
        if WINDOWS:
            job = _Job(memory_mb)
            job.adopt(p)

        def read() -> None:
            while piece := p.stdout.read1(65536):
                kept.add(piece)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        if stdin is not None:
            def feed() -> None:
                try:
                    p.stdin.write(stdin)
                    p.stdin.close()
                except OSError:
                    pass
            threading.Thread(target=feed, daemon=True).start()
        stopped = ""
        while True:
            try:
                p.wait(0.1)
                break
            except subprocess.TimeoutExpired:
                stopped = "cancelled" if cancelled() else "timeout" if time.monotonic() - started > timeout else ""
                if stopped:
                    if on_stop:
                        on_stop()
                    break
    finally:
        _end(p, job)   # also the children it may have left running
    reader.join(5)
    return Result(tuple(argv), None if stopped else p.returncode, kept.text(), round(time.monotonic() - started, 2), stopped)


def _end(p: subprocess.Popen, job: _Job | None) -> None:
    if job:
        job.close()
    if not WINDOWS:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if p.poll() is None:
        p.kill()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        pass


class _Job:
    """A Windows job object: a memory limit for the whole family of processes, and closing it ends them all."""

    def __init__(self, memory_mb: int):
        from ctypes import wintypes as w

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcess", ctypes.c_size_t), ("PeakJob", ctypes.c_size_t)]

        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateJobObjectW.restype = w.HANDLE
        self.k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
        self.k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
        self.k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        self.k.CloseHandle.argtypes = [w.HANDLE]
        self.handle = self.k.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000 | 0x8 | (0x200 if memory_mb else 0)   # kill on close, process count, memory
        info.Basic.ActiveProcessLimit = 200
        info.JobMemoryLimit = memory_mb * 1024 * 1024
        if not self.handle or not self.k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise EngineeringError("The process limits could not be set up.")

    def adopt(self, p: subprocess.Popen) -> None:
        handle = int(p._handle)
        if not self.k.AssignProcessToJobObject(self.handle, handle):
            p.kill()
            raise EngineeringError("The process limits could not be applied.")
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
        ntdll.NtResumeProcess(handle)

    def close(self) -> None:
        if self.handle:
            self.k.CloseHandle(self.handle)
            self.handle = None
