"""Soak test (T-82): run the interactive app (realtime, multi-process, no window) on a looping
video for a long time and record resident memory of both processes."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from arm.core.monitor import ResourceMonitor, growth


class NullDisplay:
    """Display that shows nothing and never presses a key."""

    def __init__(self):
        self.frames = 0

    def show(self, rgb) -> None:
        self.frames += 1

    def poll_key(self) -> int:
        return -1

    def set_fullscreen(self, on: bool) -> None:
        pass

    def close(self) -> None:
        pass


def run_soak(cfg, source: str, seconds: float, out: str | Path | None = None,
             interval_s: float = 10.0) -> dict:  # fmt: skip
    """Returns a report; memory growth compares the window after warm-up (20 % of the run,
    at most 2 min) with the last window of the same length."""
    from arm.tryon.window import MirrorApp

    app = MirrorApp(cfg, source, NullDisplay(), show_hud=True)
    mon = ResourceMonitor(lambda: {"app": os.getpid(),
                                   "vision": app.vision.pid if app.vision else None},
                          interval_s=interval_s)  # fmt: skip
    mon.start()
    t0 = time.monotonic()
    stats = app.run(max_seconds=seconds)
    mon.stop()
    warm = min(120.0, 0.2 * seconds)
    rep = {
        "seconds": round(time.monotonic() - t0, 1),
        "frames": stats.frames,
        "reconnects": stats.reconnects,
        "errors": stats.errors,
        "rebuilds": stats.rebuilds,
        "growth": {k: growth(mon.samples, k, warm, warm) for k in ("app", "vision", "total")},
        "samples": mon.samples,
    }
    if out is not None:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(rep, indent=2))
    return rep
