"""body_shape_basis.json: shape parameters, measurement base/delta/raw and joint deltas."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from arm.core.rig import Rig

SHAPE_KEYS = (
    "BS_shoulder_width",
    "BS_chest",
    "BS_waist",
    "BS_hip",
    "BS_belly",
    "BS_arm_girth",
    "BS_thigh_girth",
    "BS_leg_length",
)
# not observable from a single frontal camera (docs/ASSETS.md); fixed to 0 at runtime
UNOBSERVABLE = ("BS_belly", "BS_arm_girth")


@dataclass
class ShapeBasis:
    shape_keys: list[str]
    measures: list[str]
    base: dict[str, float]
    delta: dict[str, dict[str, float]]
    raw: dict[str, dict[str, dict[str, float]]]
    joint_delta: dict[str, dict[str, np.ndarray]]  # key -> joint -> (3,) metres at +1
    range: tuple[float, float]

    def joint_offsets(self, weights: dict[str, float], rig: Rig) -> np.ndarray:
        """(J,3) rest joint displacement Σ w_i · joint_delta_i in glTF world coordinates."""
        off = np.zeros((rig.n, 3))
        for key, w in weights.items():
            if key not in self.joint_delta:
                raise KeyError(f"unknown shape key {key!r}")
            for joint, d in self.joint_delta[key].items():
                off[rig.idx(joint)] += w * d
        return off

    def linear_measures(self, weights: dict[str, float]) -> dict[str, float]:
        """base + Δ·w (the linear model used by the shape solver)."""
        return {
            m: self.base[m] + sum(w * self.delta[k][m] for k, w in weights.items())
            for m in self.measures
        }


def load_shape_basis(path: str | Path) -> ShapeBasis:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return ShapeBasis(
        shape_keys=list(d["shape_keys"]),
        measures=list(d["measures"]),
        base=dict(d["base"]),
        delta={k: dict(v) for k, v in d["delta"].items()},
        raw=d["raw"],
        joint_delta={
            k: {j: np.asarray(v, dtype=np.float64) for j, v in jd.items()}
            for k, jd in d["joint_delta_gltf"].items()
        },
        range=tuple(d["range"]),
    )
