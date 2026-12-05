"""Garment penetration under each shape parameter ±1 across all rom_poses (T-14 acceptance).

Usage: uv run python tools/shape_penetration_report.py [--push] [--out reports/...json]
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from arm.core.shape_basis import load_shape_basis
from arm.tryon.shape_eval import all_shapes, check, penetration_table


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--push", action="store_true", help="apply collision push first (T-14.c)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    args = ap.parse_args(argv)
    out = Path(args.out or f"reports/shape_penetration{'_push' if args.push else ''}.json")
    t = time.time()
    keys = load_shape_basis(Path(args.assets) / "body/body_shape_basis.json").shape_keys
    rows = penetration_table(Path(args.assets), all_shapes(keys), args.workers, push=args.push)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    bad = check(rows)
    worst = max((r for r in rows if r["shape"]), key=lambda r: r["pct"])
    print(f"{len(rows)} measurements in {time.time() - t:.1f}s; worst shaped: {worst}")
    print("\n".join(bad) if bad else "OK: all within 1.5x neutral + 0.5pp")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
