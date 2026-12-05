"""Soak test (T-82): ``uv run python tools/soak.py --minutes 30 [--source video.mp4]``.

Writes reports/soak.json (RSS samples of the app and vision processes, growth, errors).
"""

import argparse
import json

from arm.config import load_config
from arm.tryon.bench import make_fixture
from arm.tryon.soak import run_soak


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--minutes", type=float, default=30.0)
    ap.add_argument("--source", help="video (looped); default: generated 720p fixture")
    ap.add_argument("--out", default="reports/soak.json")
    ap.add_argument("--interval", type=float, default=10.0)
    ap.add_argument("--config")
    a = ap.parse_args()
    src = a.source or str(make_fixture("reports/soak_input.mp4", frames=300, size=(720, 1280)))
    rep = run_soak(load_config(a.config), src, a.minutes * 60, a.out, a.interval)
    print(json.dumps({k: v for k, v in rep.items() if k != "samples"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
