"""Calibrate camera intrinsics from chessboard images / a video / the webcam.

Usage:
  uv run python tools/calibrate_camera.py --source <dir|video|webcam:0> [--pattern 9x6]
      [--square 0.025] [--every 10] [--max-views 40] [--out camera.json]
The output JSON (fx, fy, cx, cy, width, height, rms_px, views) is read by
``CameraIntrinsics.load``; set ``camera.intrinsics_path`` to use it.
"""

from __future__ import annotations

import argparse
import sys

from arm.core.calibration import calibrate
from arm.core.capture import open_source


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", required=True)
    ap.add_argument("--pattern", default="9x6", help="inner corners, COLSxROWS")
    ap.add_argument("--square", type=float, default=0.025, help="square size in metres")
    ap.add_argument("--every", type=int, default=1, help="use every N-th frame")
    ap.add_argument("--max-views", type=int, default=40)
    ap.add_argument("--out", default="camera.json")
    a = ap.parse_args(argv)
    pattern = tuple(int(x) for x in a.pattern.lower().split("x"))

    def frames():
        with open_source(a.source) as src:
            n = 0
            for fid, _, rgb in src:
                if fid % a.every == 0:
                    yield rgb
                    n += 1
                    if n >= a.max_views:
                        return

    try:
        intr, rms, views = calibrate(frames(), pattern, a.square)
    except (ValueError, RuntimeError, FileNotFoundError) as e:
        print(f"calibration failed: {e}", file=sys.stderr)
        return 1
    intr.save(a.out, rms_px=rms, views=views)
    print(
        f"{a.out}: fx={intr.fx:.1f} fy={intr.fy:.1f} cx={intr.cx:.1f} cy={intr.cy:.1f} "
        f"hfov={intr.hfov_deg:.1f} deg  rms={rms:.3f}px  views={views}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
