"""Write the Unity EditMode test fixtures (D-19), deterministic:

- ``pose_roundtrip.json`` (M3): rest TRS from the body glb, plus pose packets with the joint
  world positions Python FK expects. Unity applies each packet the runtime way and compares bone
  positions with ``(-x, y, z)`` of these.
- ``ring_fixture.bytes`` (M4): a small frame ring written by ``FrameMmapWriter`` (``ring_pixel``
  gives every pixel), read back by the C# ``FrameRingReader``.

    uv run python tools/export_unity_fixture.py [--dir fixtures/unity] [--dir <unity tests dir>]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from arm.core import quat
from arm.core.bridge import make_packet
from arm.core.frame_mmap import FrameMmapWriter
from arm.core.synthetic import random_rotations
from arm.tryon.assets import load_body

ROOT = Path(__file__).resolve().parents[1]
CAM = [1080, 1920, 1500.0, 1500.0, 540.0, 960.0]
N_CASES = 6


def build(assets_dir: Path = ROOT / "assets") -> dict:
    rig = load_body(assets_dir).rig
    rng = np.random.default_rng(2026)
    cases = []
    for i in range(N_CASES):
        q = quat.IDENTITY[None].repeat(rig.n, 0) if i == 0 else random_rotations(rig, rng)
        root = np.eye(4)
        if i > 0:
            root[:3, :3] = quat.to_matrix(quat.random(1, rng)[0])
        root[:3, 3] = [rng.uniform(-0.3, 0.3), rng.uniform(-1.0, -0.8), rng.uniform(-3.5, -2.0)]
        pkt = make_packet(i, i * 33.333, rig.names, q, root, CAM).to_dict()
        # expected positions from the packet as Unity receives it (rounded JSON values)
        rot = np.asarray(pkt["rot"]).reshape(-1, 4)
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = quat.to_matrix(np.asarray(pkt["root_q"])), pkt["root_p"]
        expected = rig.joint_positions(rot, root=m)
        cases.append({"packet": pkt, "expected": np.round(expected.ravel(), 7).tolist()})
    return {
        "names": list(rig.names),
        "rest_t": np.round(rig.rest_t.ravel(), 7).tolist(),
        "rest_r": np.round(rig.rest_r.ravel(), 7).tolist(),  # [w,x,y,z]
        "cases": cases,
    }


RING_W, RING_H, RING_SLOTS, RING_FRAMES = 8, 4, 3, 4


def ring_pixel(seq: int) -> np.ndarray:
    """(H,W,4) RGBA of frame ``seq`` in the ring fixture (alpha = mask on odd seq)."""
    y, x = np.mgrid[0:RING_H, 0:RING_W]
    px = np.stack([(x * 16 + seq) % 256, y * 32, np.full_like(x, seq * 10),
                   np.full_like(x, 255)], -1).astype(np.uint8)  # fmt: skip
    if seq % 2:
        px[..., 3] = (x * 30 + y) % 256
    return px


def build_ring(path: Path) -> bytes:
    w = FrameMmapWriter(path, RING_W, RING_H, RING_SLOTS)
    for s in range(RING_FRAMES):  # 4 frames into 3 slots: seq 0 is overwritten
        px = ring_pixel(s)
        w.write(s, 1000.0 + s * 33.0, px[..., :3], px[..., 3] if s % 2 else None)
    w.mm[60:64] = 0  # writer pid: keep the file deterministic
    w.close()
    return path.read_bytes()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", action="append", help="output directory (repeatable)")
    args = ap.parse_args()
    data = json.dumps(build(), separators=(",", ":"))
    for d in args.dir or [str(ROOT / "fixtures/unity")]:
        Path(d).mkdir(parents=True, exist_ok=True)
        (Path(d) / "pose_roundtrip.json").write_text(data + "\n", encoding="utf-8")
        build_ring(Path(d) / "ring_fixture.bytes")
        print(d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
