"""Record a real-person fixture (T-36): video + MediaPipe landmarks per frame.

  uv run python tools/record_fixture.py --name front_slow [--seconds 25] [--source webcam:0]
      [--out fixtures/real] [--model full] [--width 1920 --height 1080 --fps 30]

Writes <out>/<name>.mp4 (unmirrored camera frames) and <name>.landmarks.json
(per frame: frame_id, timestamp_ms, subject landmarks or null, plus all detections).
--source may also be a video file (re-extracts landmarks from an existing recording).
With a webcam, a preview window shows the mirrored image; press q / Esc to stop early.
Suggested takes (SPEC 5): front_slow, turn_side, fast_raise, 20-30 s each.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2

from arm.core.capture import CameraUnavailableError, open_source
from arm.core.pose import MediaPipePose, PoseModelMissingError


def record(source, out_dir: Path, name: str, seconds: float, model: str, models_dir: str,
           size: tuple[int, int, int], preview: bool) -> dict:  # fmt: skip
    out_dir.mkdir(parents=True, exist_ok=True)
    w, h, fps = size
    src = open_source(source, width=w, height=h, fps=fps)
    writer = None
    frames = []
    t_start = time.monotonic()
    with src, MediaPipePose(models_dir, model, num_poses=2) as pose:
        for fid, ts, rgb in src:
            if writer is None:
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(
                    str(out_dir / f"{name}.mp4"), fourcc, fps, (rgb.shape[1], rgb.shape[0])
                )
            writer.write(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
            lm = pose.process(rgb, ts, fid)
            frames.append({
                "frame_id": fid,
                "timestamp_ms": round(ts, 3),
                "subject": None if lm is None else lm.to_dict(),
                "all": [p.to_dict() for p in pose.last_all],
            })  # fmt: skip
            if preview:
                cv2.imshow(
                    "record (mirrored preview)", cv2.flip(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), 1)
                )
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
            if seconds > 0 and ts / 1000.0 >= seconds:
                break
    if writer is not None:
        writer.release()
    if preview:
        cv2.destroyAllWindows()
    detected = sum(f["subject"] is not None for f in frames)
    doc = {
        "version": 1,
        "name": name,
        "source": str(source),
        "model": model,
        "fps": fps,
        "frames": frames,
        "summary": {
            "frames": len(frames),
            "detected": detected,
            "wall_seconds": round(time.monotonic() - t_start, 2),
        },  # fmt: skip
    }
    (out_dir / f"{name}.landmarks.json").write_text(json.dumps(doc, separators=(",", ":")))
    return doc["summary"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--name", required=True)
    ap.add_argument("--source", default="webcam:0")
    ap.add_argument("--seconds", type=float, default=25.0, help="0 = until the source ends")
    ap.add_argument("--out", default="fixtures/real")
    ap.add_argument("--model", default="full", choices=["lite", "full", "heavy"])
    ap.add_argument("--models-dir", default="models")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--no-preview", action="store_true")
    a = ap.parse_args(argv)
    preview = not a.no_preview and str(a.source).startswith("webcam")
    try:
        s = record(a.source, Path(a.out), a.name, a.seconds, a.model, a.models_dir,
                   (a.width, a.height, a.fps), preview)  # fmt: skip
    except (CameraUnavailableError, PoseModelMissingError, FileNotFoundError, RuntimeError) as e:
        print(f"record failed: {e}", file=sys.stderr)
        return 1
    print(f"{a.name}: {s['frames']} frames, subject detected in {s['detected']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
