"""Generate synthetic landmark fixtures (T-35) into fixtures/synthetic/.

  rom_poses.json    all rom_poses, clean
  random_200.json   200 random poses (random yaw / placement), clean
  random_200_noisy.json  same poses, world 5 mm / image 0.002 noise
  seq_00..09.json   10 continuous sequences (5 key poses, 1 s apart, 30 fps, 121 frames);
                    noisy; seq_07..09 also have occlusion spans (visibility 0)
Usage: uv run python tools/make_synthetic_fixtures.py [--assets assets] [--out fixtures/synthetic]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from arm.core.landmarks import IDX
from arm.core.rig import load_rom_poses
from arm.core.rig_gltf import load_body_rig
from arm.core.synthetic import (
    LandmarkModel,
    default_camera,
    fixture_dict,
    frames_to_landmarks,
    keyframe_sequence,
    random_rotations,
)

FPS = 30.0
NOISE = {"world_sigma": 0.005, "image_sigma": 0.002}
OCCLUDE = {  # sequence index -> landmarks hidden for frames 40..69
    7: ["left_wrist", "left_pinky", "left_index", "left_thumb"],
    8: ["right_ankle", "right_heel", "right_foot_index"],
    9: ["right_elbow", "right_wrist", "right_pinky", "right_index", "right_thumb"],
}


def _random_root(rng: np.random.Generator) -> np.ndarray:
    return np.array([rng.uniform(-25, 25), rng.uniform(-0.2, 0.2), 0.0, rng.uniform(-0.3, 0.3)])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--out", default="fixtures/synthetic")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rig = load_body_rig(a.assets)
    model, cam = LandmarkModel(rig), default_camera()

    def write(name, rot, roots, noise, occ=None, labels=None):
        lms = frames_to_landmarks(
            model,
            rot,
            roots,
            cam,
            FPS,
            noise.get("seed"),
            noise.get("world_sigma", 0.0),
            noise.get("image_sigma", 0.0),
            occ,
        )
        d = fixture_dict(name, rig, rot, roots, cam, FPS, noise, occ, lms, labels)
        (out / f"{name}.json").write_text(json.dumps(d, separators=(",", ":")))
        print(f"{name}.json: {len(lms)} frames")

    rom = load_rom_poses(Path(a.assets) / "body/rom_poses.json", rig)
    write(
        "rom_poses",
        np.array(list(rom.values())),
        np.zeros((len(rom), 4)),
        {"seed": None},
        labels=list(rom),
    )

    rng = np.random.default_rng(35)
    rot = np.array([random_rotations(rig, rng) for _ in range(200)])
    roots = np.array([_random_root(rng) for _ in range(200)])
    write("random_200", rot, roots, {"seed": None})
    write("random_200_noisy", rot, roots, {"seed": 3500, **NOISE})

    for s in range(10):
        keys = np.array([random_rotations(rig, rng) for _ in range(5)])
        kroots = np.array([_random_root(rng) for _ in range(5)])
        q, r = keyframe_sequence(keys, kroots, int(FPS))
        occ = None
        if s in OCCLUDE:
            occ = np.zeros((len(q), 33), bool)
            occ[40:70, [IDX[n] for n in OCCLUDE[s]]] = True
        write(f"seq_{s:02d}", q, r, {"seed": 3600 + s, **NOISE}, occ)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
