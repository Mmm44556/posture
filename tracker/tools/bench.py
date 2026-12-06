"""Tracker performance (T-101): run the stream on a video or image directory as fast as it goes
and report per-stage p50 / p95 per frame.

    uv run python tools/bench.py                       # reports/bench_input_1080x1920_600.mp4
    uv run python tools/bench.py --source clip.mp4 --frames 300 --out reports/bench.json

Uses a private ring file and a private UDP port, so a running app (Unity) is not disturbed.
Stage names and meanings: ``arm.service.stream.STAGES``. Numbers are only meaningful on the
target machine (Mac M4, SPEC section 1: a frame within 33 ms).
"""

from __future__ import annotations

import argparse
import json
import platform
import socket
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from arm.config import Config
from arm.core.bridge import PoseSender
from arm.service.stream import STAGES, run_stream

ROOT = Path(__file__).resolve().parents[1]  # tracker/
DEFAULT_SOURCE = ROOT / "reports/bench_input_1080x1920_600.mp4"
FRAME_BUDGET_MS = 33.0  # SPEC section 1: >= 30 fps


def summarize(rows: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    """Per stage over the frames that ran it: n, mean, p50, p95, max (ms, 3 decimals)."""
    out = {}
    for name in STAGES:
        v = np.array([r[name] for r in rows if name in r], np.float64)
        if v.size == 0:
            continue
        stats = {"mean": v.mean(), "p50": np.percentile(v, 50), "p95": np.percentile(v, 95),
                 "max": v.max()}  # fmt: skip
        out[name] = {"n": int(v.size), **{k: round(float(x), 3) for k, x in stats.items()}}
    return out


def bench(cfg: Config, source: str, frames: int = 600, warmup: int = 30) -> dict:
    """Stream ``warmup + frames`` frames (not paced), the first ``warmup`` not counted."""
    rows: list[dict[str, float]] = []
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # never read: packets just drop
    rx.bind(("127.0.0.1", 0))
    with tempfile.TemporaryDirectory() as tmp:
        cfg.bridge.ring_path = str(Path(tmp) / "bench.ring")
        try:
            with PoseSender("127.0.0.1", rx.getsockname()[1]) as tx:
                t0 = time.perf_counter()
                stats = run_stream(cfg, source, realtime=False, max_frames=warmup + frames,
                                   sender=tx, quiet=True, on_frame=rows.append)  # fmt: skip
                wall = time.perf_counter() - t0
        finally:
            rx.close()
    measured = rows[warmup:]
    stages = summarize(measured)
    total = stages.get("total", {})
    return {
        "source": str(source),
        "size": [stats.width, stats.height],
        "frames": len(measured),
        "warmup": min(warmup, len(rows)),
        "person_frames": stats.person_frames,
        "pose_model": cfg.pose.model,
        "machine": f"{platform.system()} {platform.machine()} {platform.processor()}".strip(),
        "fps": round(len(rows) / wall, 1) if wall > 0 else 0.0,
        "budget_ms": FRAME_BUDGET_MS,
        "within_budget_p95": bool(total) and total["p95"] <= FRAME_BUDGET_MS,
        "stages": stages,
    }


def to_markdown(report: dict) -> str:
    """A table of the report for PROGRESS.md."""
    lines = [f"{report['source']} {report['size'][0]}x{report['size'][1]}, "
             f"{report['frames']} frames, {report['fps']} fps, model {report['pose_model']}",
             "", "| stage | p50 ms | p95 ms | max ms |", "|---|---|---|---|"]  # fmt: skip
    for name, s in report["stages"].items():
        lines.append(f"| {name} | {s['p50']:.2f} | {s['p95']:.2f} | {s['max']:.2f} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--source", default=str(DEFAULT_SOURCE), help="video file or image dir")
    p.add_argument("--frames", type=int, default=600)
    p.add_argument("--warmup", type=int, default=30)
    p.add_argument("--model", choices=["lite", "full", "heavy"], help="pose model override")
    p.add_argument("--out", default=str(ROOT / "reports/bench.json"))
    a = p.parse_args(argv)
    if not Path(a.source).exists():
        print(f"source not found: {a.source}", file=sys.stderr)
        return 2
    cfg = Config(assets_dir=str(ROOT / "assets"), models_dir=str(ROOT / "models"))
    if a.model:
        cfg.pose.model = a.model
    report = bench(cfg, a.source, a.frames, a.warmup)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1) + "\n")
    out.with_suffix(".md").write_text(to_markdown(report) + "\n")
    print(to_markdown(report))
    print(f"\nwritten: {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
