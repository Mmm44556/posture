"""Write the Unity round-trip fixture (M3, D-19): rest TRS from the body glb, plus pose packets
with the joint world positions Python FK expects (glTF axes, renderer camera space).

The Unity EditMode test applies each packet the way the runtime does and compares bone
positions with ``(-x, y, z)`` of these. Deterministic (fixed seeds).

    uv run python tools/export_unity_fixture.py [--out fixtures/unity/pose_roundtrip.json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from arm.core import quat
from arm.core.bridge import make_packet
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", action="append", help="output path (repeatable)")
    args = ap.parse_args()
    data = json.dumps(build(), separators=(",", ":"))
    for out in args.out or [str(ROOT / "fixtures/unity/pose_roundtrip.json")]:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(data + "\n", encoding="utf-8")
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
