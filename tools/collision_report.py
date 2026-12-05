"""Penetration (>2 mm) and mean displacement after collision push, all rom_poses x garments.

Usage: uv run python tools/collision_report.py [--out reports/collision.json]
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from arm.tryon.collision_eval import collision_table


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--out", default="reports/collision.json")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    args = ap.parse_args(argv)
    t = time.time()
    rows = collision_table(Path(args.assets), args.workers)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rows, indent=1))
    for r in rows:
        if r["pen_pct"] > 0 or r["mean_disp_mm"] > 1:
            print(
                f"{r['pose']:18} {r['garment']:26} pen {r['pen_pct']:.3f}%  "
                f"mean {r['mean_disp_mm']:.2f} mm  max {r['max_disp_mm']:.1f} mm"
            )
    worst = max(r["pen_pct"] for r in rows)
    print(
        f"{len(rows)} rows in {time.time() - t:.1f}s; worst pen {worst:.3f}%; "
        f"worst mean disp {max(r['mean_disp_mm'] for r in rows):.2f} mm"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
