"""Resource monitoring for long runs (T-82): memory of processes, growth over time.

``memory_bytes`` is the metric the soak test uses: on macOS the physical footprint
(``proc_pid_rusage`` ``ri_phys_footprint``, what Activity Monitor shows), elsewhere RSS. macOS
RSS is not usable for leak checks: it keeps counting pages that malloc has already freed and
marked reusable (measured: RSS ~700 MB vs footprint ~216 MB, ``leaks`` reported 0 leaks).
No extra dependency: ctypes + libproc on macOS, ``/proc/<pid>/statm`` on Linux, ``ps`` as the
last fallback. Sampling is meant for seconds-scale intervals, not per frame.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


def rss_bytes(pid: int | None = None) -> int | None:
    """Resident set size of ``pid`` (default: this process) in bytes, None if it is gone."""
    pid = os.getpid() if pid is None else int(pid)
    statm = Path(f"/proc/{pid}/statm")
    if statm.is_file():
        try:
            return int(statm.read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            return None
    try:
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True,
                             text=True, timeout=2).stdout.strip()  # fmt: skip
        return int(out) * 1024 if out else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


class _RusageInfoV2(ctypes.Structure):
    _fields_ = [("ri_uuid", ctypes.c_uint8 * 16)] + [
        (n, ctypes.c_uint64)
        for n in ("ri_user_time", "ri_system_time", "ri_pkg_idle_wkups", "ri_interrupt_wkups",
                  "ri_pageins", "ri_wired_size", "ri_resident_size", "ri_phys_footprint",
                  "ri_proc_start_abstime", "ri_proc_exit_abstime", "ri_child_user_time",
                  "ri_child_system_time", "ri_child_pkg_idle_wkups", "ri_child_interrupt_wkups",
                  "ri_child_pageins", "ri_child_elapsed_abstime", "ri_diskio_bytesread",
                  "ri_diskio_byteswritten")
    ]  # fmt: skip


_libproc = None


def footprint_bytes(pid: int | None = None) -> int | None:
    """macOS physical footprint of ``pid`` in bytes; None elsewhere or if it is gone."""
    global _libproc
    if sys.platform != "darwin":
        return None
    if _libproc is None:
        path = ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib"
        _libproc = ctypes.CDLL(path, use_errno=True)
    info = _RusageInfoV2()
    pid = os.getpid() if pid is None else int(pid)
    if _libproc.proc_pid_rusage(pid, 2, ctypes.byref(info)) != 0:  # RUSAGE_INFO_V2
        return None
    return int(info.ri_phys_footprint)


def memory_bytes(pid: int | None = None) -> int | None:
    """Footprint on macOS, RSS elsewhere (bytes); None if the process is gone."""
    if sys.platform == "darwin":
        try:
            fp = footprint_bytes(pid)
        except OSError:
            fp = None
        if fp is not None:
            return fp
    return rss_bytes(pid)


def growth(samples: list[dict], key: str, warmup_s: float, window_s: float) -> float | None:
    """Relative growth of ``key`` (bytes) between the window right after ``warmup_s`` and the
    last ``window_s`` seconds: mean(last) / mean(first) - 1. None if not enough samples."""
    t = np.array([s["t"] for s in samples if s.get(key) is not None])
    v = np.array([s[key] for s in samples if s.get(key) is not None], np.float64)
    if t.size < 2:
        return None
    first = v[(t >= warmup_s) & (t < warmup_s + window_s)]
    last = v[t >= t.max() - window_s]
    if first.size == 0 or last.size == 0:
        return None
    return float(last.mean() / first.mean() - 1.0)


@dataclass
class ResourceMonitor:
    """Samples ``memory_bytes`` of named processes every ``interval_s`` in a daemon thread
    (``rss_<name>`` keeps the raw RSS for reference).

    ``pids`` returns {name: pid or None} at each sample (pids may change: restarts)."""

    pids: Callable[[], dict[str, int | None]]
    interval_s: float = 10.0
    samples: list[dict] = field(default_factory=list)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None
    _t0: float = 0.0

    def sample(self) -> dict:
        s = {"t": round(time.monotonic() - self._t0, 2)}
        total = 0
        for name, pid in self.pids().items():
            r = memory_bytes(pid) if pid else None
            s[name] = r
            s[f"rss_{name}"] = rss_bytes(pid) if pid else None
            total += r or 0
        s["total"] = total
        self.samples.append(s)
        return s

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            self.sample()

    def start(self) -> ResourceMonitor:
        self._t0 = time.monotonic()
        self.sample()
        self._thread = threading.Thread(target=self._run, name="arm-monitor", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(self.interval_s + 1)
        self.sample()
