"""Inner-pokes-through-outer check for all layer pairs x rom_poses (T-22).

Usage: uv run python tools/layering_report.py [--no-ease] [--out reports/layering.json]
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import time
from pathlib import Path

from arm.tryon.layering_eval import layering_table


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--no-ease", action="store_true", help="do not add inner ease to outer d_min")
    ap.add_argument("--no-garment-push", action="store_true", help="skip outer-vs-inner push")
    ap.add_argument("--out", default="reports/layering.json")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    args = ap.parse_args(argv)
    t = time.time()
    rows = layering_table(
        Path(args.assets),
        args.workers,
        ease=not args.no_ease,
        garment_push=not args.no_garment_push,
    )
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rows, indent=1))
    worst: dict[tuple[str, str], dict] = collections.defaultdict(lambda: {"pct": -1})
    for r in rows:
        k = (r["inner"], r["outer"])
        if r["pct"] > worst[k]["pct"]:
            worst[k] = r
    for (i, o), r in sorted(worst.items(), key=lambda x: -x[1]["pct"]):
        raw = f"  [raw incl. exceptions {r['pct_raw']:.3f}%]" if r["pct_raw"] != r["pct"] else ""
        print(f"{i:26} under {o:26} worst {r['pct']:.3f}% ({r['pose']}, {r['rays']} rays){raw}")
    print(f"{len(rows)} rows in {time.time() - t:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
