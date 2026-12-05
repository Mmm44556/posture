"""Body-shape estimation (SPEC 4.6): measurements -> shape weights + global scale.

Linear model ``base + A @ w ≈ measured / scale`` over the six solved keys (``SOLVED``;
BS_belly and BS_arm_girth stay 0), solved with ``scipy.optimize.lsq_linear`` (bounds
[-1, 1]) plus a small L2 term so unobserved keys stay near 0. Measures:
- from ``body_shape_basis.json``: shoulder_width, chest_width, waist_width, hip_width,
  leg_length, arm_length (silhouette widths come from the segmentation mask);
- derived from the joint deltas (exactly linear): ``hip_joint_width`` (thigh_l-thigh_r),
  observable from the hip landmarks; it separates BS_hip from BS_thigh_girth.
Any subset may be given (e.g. no chest while its definition is open, T-14.b).
Height: ``global_scale = measured nose->heel height / model nose->heel height(shape)``,
solved jointly by fixed-point iteration (the leg-length key changes the model height).
Calibration (``Calibrator``): WAITING (stable frontal pose for ``stable_frames``) ->
COLLECTING (``collect_frames`` measurements, per-measure median) -> DONE.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import numpy as np
from scipy.optimize import lsq_linear

from arm.core.landmarks import OFFSET_POINTS, Landmarks
from arm.core.rig import Rig
from arm.core.shape_basis import UNOBSERVABLE, ShapeBasis

SOLVED = (
    "BS_shoulder_width", "BS_chest", "BS_waist", "BS_hip", "BS_thigh_girth", "BS_leg_length",
)  # fmt: skip
SIGMA = {  # expected measurement noise (m): weights of the least-squares rows
    "shoulder_width": 0.005, "hip_joint_width": 0.005, "leg_length": 0.005,
    "arm_length": 0.005, "chest_width": 0.005, "waist_width": 0.005, "hip_width": 0.005,
}  # fmt: skip
REG = 0.02  # L2 weight (in units of 1/sigma) pulling unobserved keys to 0


@dataclass
class BodyShape:
    weights: dict[str, float]
    global_scale: float = 1.0
    residual: dict[str, float] = field(default_factory=dict)  # measured - model (m)


class ShapeModel:
    """Linear measure model of one rig + basis (built once)."""

    def __init__(self, basis: ShapeBasis, rig: Rig):
        self.basis, self.rig = basis, rig
        self.keys = list(SOLVED)
        names = list(basis.measures) + ["hip_joint_width"]
        base = [basis.base[m] for m in basis.measures]
        A = [[basis.delta[k][m] for k in self.keys] for m in basis.measures]
        P = rig.joint_positions()
        tl, tr = rig.idx("thigh_l"), rig.idx("thigh_r")
        base.append(float(P[tl, 0] - P[tr, 0]))
        A.append([self._jd(k, "thigh_l")[0] - self._jd(k, "thigh_r")[0] for k in self.keys])
        self.names, self.base, self.A = names, np.array(base), np.array(A)
        # nose (carried by head) -> heel (carried by foot) vertical height, linear in w
        nose_y, heel_y = OFFSET_POINTS[0][1][1], OFFSET_POINTS[29][1][1]
        self.height_base = nose_y - heel_y
        self.height_delta = np.array(
            [self._jd(k, "head")[1] - self._jd(k, "foot_l")[1] for k in self.keys]
        )

    def _jd(self, key: str, joint: str) -> np.ndarray:
        return self.basis.joint_delta.get(key, {}).get(joint, np.zeros(3))

    def measures(self, weights: dict[str, float]) -> dict[str, float]:
        w = np.array([weights.get(k, 0.0) for k in self.keys])
        return dict(zip(self.names, self.base + self.A @ w, strict=True))

    def height(self, weights: dict[str, float]) -> float:
        return float(
            self.height_base + self.height_delta @ [weights.get(k, 0.0) for k in self.keys]
        )

    def solve(
        self, measured: dict[str, float], height: float | None = None, iters: int = 20
    ) -> BodyShape:
        """Measured values (metres, any subset of ``names``) [+ nose->heel height] -> shape."""
        rows = [i for i, n in enumerate(self.names) if n in measured]
        if not rows:
            return BodyShape({k: 0.0 for k in self.basis.shape_keys})
        m = np.array([measured[self.names[i]] for i in rows])
        sig = np.array([SIGMA.get(self.names[i], 0.005) for i in rows])
        scale, w = 1.0, np.zeros(len(self.keys))
        lo, hi = self.basis.range
        for _ in range(iters if height else 1):
            A = np.vstack([self.A[rows] / sig[:, None], REG * np.eye(len(self.keys))])
            b = np.concatenate([(m / scale - self.base[rows]) / sig, np.zeros(len(self.keys))])
            w = lsq_linear(A, b, bounds=(lo, hi)).x
            if height:
                scale = height / float(self.height_base + self.height_delta @ w)
        weights = {k: 0.0 for k in self.basis.shape_keys}
        weights.update({k: float(v) for k, v in zip(self.keys, w, strict=True)})
        for k in UNOBSERVABLE:
            weights[k] = 0.0
        model = self.base[rows] + self.A[rows] @ w
        resid = {self.names[i]: float(m[j] / scale - model[j]) for j, i in enumerate(rows)}
        return BodyShape(weights, float(scale), resid)


def landmark_measures(lm: Landmarks) -> dict[str, float]:
    """Joint-based measures from world landmarks (metres); widths need the silhouette."""
    w = lm.world
    d = lambda a, b: float(np.linalg.norm(w[a] - w[b]))  # noqa: E731
    return {
        "shoulder_width": d(11, 12),
        "hip_joint_width": d(23, 24),
        "leg_length": 0.5 * (d(23, 27) + d(24, 28)),
        "arm_length": 0.5 * (d(11, 15) + d(12, 16)),
    }


def landmark_height(lm: Landmarks) -> float:
    """Nose -> heel-midpoint height along the torso's up direction (standing pose)."""
    g = lm.world_gltf()
    up = 0.5 * (g[11] + g[12]) - 0.5 * (g[23] + g[24])
    up /= max(float(np.linalg.norm(up)), 1e-9)
    return float((g[0] - 0.5 * (g[29] + g[30])) @ up)


def silhouette_width(mask: np.ndarray, row: int, centre_col: int) -> int:
    """Width (px) of the foreground run on ``row`` that contains ``centre_col``."""
    line = mask[int(np.clip(row, 0, mask.shape[0] - 1))] > 0.5
    c = int(np.clip(centre_col, 0, len(line) - 1))
    if not line[c]:
        return 0
    left = c - int(np.argmin(line[c::-1])) if not line[: c + 1].all() else -1
    right = c + int(np.argmin(line[c:])) if not line[c:].all() else len(line)
    return int(right - left - 1)


def width_px_to_m(width_px: float, depth_m: float, fx: float) -> float:
    return float(width_px) * depth_m / fx


# --------------------------------------------------------------------------- calibration


class CalibState(Enum):
    WAITING = "waiting"
    COLLECTING = "collecting"
    DONE = "done"


def calibration_pose_ok(lm: Landmarks, min_vis: float = 0.5) -> bool:
    """Standing, facing the camera, arms slightly away from the body, key points visible."""
    need = [0, 11, 12, 15, 16, 23, 24, 27, 28, 29, 30]
    if np.min(lm.visibility[need]) < min_vis:
        return False
    g = lm.world_gltf()
    shoulder = g[11] - g[12]
    facing = abs(shoulder[2]) < 0.35 * np.linalg.norm(shoulder)  # turned < ~20 deg
    up = 0.5 * (g[11] + g[12]) - 0.5 * (g[23] + g[24])
    upright = up[1] > 0.9 * np.linalg.norm(up)
    hips_x = (g[24, 0], g[23, 0])
    arms_out = g[15, 0] > hips_x[1] + 0.05 and g[16, 0] < hips_x[0] - 0.05
    return bool(facing and upright and arms_out)


@dataclass
class Calibrator:
    """WAITING -> COLLECTING -> DONE. Feed one frame at a time with ``update``."""

    stable_frames: int = 30  # ~1 s at 30 fps
    collect_frames: int = 30
    max_motion_m: float = 0.015  # mean landmark motion per frame allowed while "still"
    state: CalibState = CalibState.WAITING
    _stable: int = 0
    _prev: np.ndarray | None = None
    samples: list[dict[str, float]] = field(default_factory=list)
    result: dict[str, float] | None = None

    def reset(self) -> None:
        self.state, self._stable, self._prev = CalibState.WAITING, 0, None
        self.samples, self.result = [], None

    def update(self, lm: Landmarks | None, extra: dict[str, float] | None = None) -> CalibState:
        """``extra``: per-frame silhouette measures (chest/waist/hip width) if available."""
        if self.state is CalibState.DONE:
            return self.state
        still = False
        ok = lm is not None and calibration_pose_ok(lm)
        if ok:
            if self._prev is not None:
                still = (
                    float(np.linalg.norm(lm.world - self._prev, axis=1).mean()) < self.max_motion_m
                )
            self._prev = lm.world.copy()
        else:
            self._prev = None
        if self.state is CalibState.WAITING:
            self._stable = self._stable + 1 if (ok and still) else 0
            if self._stable >= self.stable_frames:
                self.state, self.samples = CalibState.COLLECTING, []
        elif self.state is CalibState.COLLECTING:
            if not (ok and still):
                self.state, self._stable, self.samples = CalibState.WAITING, 0, []
            else:
                s = landmark_measures(lm)
                s["height"] = landmark_height(lm)
                s.update(extra or {})
                self.samples.append(s)
                if len(self.samples) >= self.collect_frames:
                    keys = set.intersection(*(set(x) for x in self.samples))
                    self.result = {k: float(np.median([x[k] for x in self.samples])) for k in keys}
                    self.state = CalibState.DONE
        return self.state
