"""Benchmark (T-80): ``make bench`` -> reports/bench.json + reports/bench.md.

uv run python tools/bench.py [--frames 600] [--size 1080x1920] [--source video.mp4]
"""

import argparse

from arm.config import load_config
from arm.tryon.bench import markdown, run_bench


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="reports/bench.json")
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--size", default="1080x1920", help="WxH of the generated fixture")
    ap.add_argument("--source", help="use this video instead of the generated fixture")
    ap.add_argument("--no-micro", action="store_true", help="skip the Taichi micro-benchmarks")
    ap.add_argument("--config")
    a = ap.parse_args()
    w, h = (int(v) for v in a.size.lower().split("x"))
    report = run_bench(load_config(a.config), a.out, a.frames, (w, h), a.source, not a.no_micro)
    print(markdown(report))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
