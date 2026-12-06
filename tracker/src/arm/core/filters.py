"""Landmark smoothing and latency prediction (SPEC 4.4).

One Euro filter (Casiez et al. 2012), vectorised over points: each of the N points (D coords)
gets its own adaptive cutoff ``min_cutoff + beta * |speed|`` (speed = norm of the filtered
derivative, in units/s). Points with visibility < ``vis_threshold`` hold their previous value
and use a lower cutoff ("沿用上一幀並加大平滑"). Prediction extrapolates the filtered
position along the filtered velocity by ``predict_ms`` (capped at ``MAX_PREDICT_MS``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from arm.core.landmarks import Landmarks

if TYPE_CHECKING:
    from arm.config import Config

MAX_PREDICT_MS = 60.0


@dataclass(frozen=True)
class OneEuroParams:
    min_cutoff: float = 0.2  # Hz, cutoff at rest
    beta: float = 6.0  # Hz per (unit/s): how fast the cutoff rises with speed
    d_cutoff: float = 0.5  # Hz, cutoff of the derivative estimate


# Tuned on synthetic 30 fps data (tests/test_filters.py): static 5 mm noise -> ~76 % less
# jitter; constant 0.2-1 m/s motion -> 0.5-1.5 frames lag.
WORLD_PARAMS = OneEuroParams(0.2, 6.0, 0.5)  # world landmarks, metres
# image coords are normalised to the frame; a standing person spans ~0.47 units per metre
IMAGE_PARAMS = OneEuroParams(0.2, 13.0, 0.5)


def _alpha(cutoff: np.ndarray | float, dt: float) -> np.ndarray:
    tau = 1.0 / (2.0 * math.pi * np.asarray(cutoff, dtype=np.float64))
    return 1.0 / (1.0 + tau / dt)


class OneEuroFilter:
    """Filter for an (N,D) array of points sampled at irregular times (ms)."""

    def __init__(
        self,
        params: OneEuroParams = WORLD_PARAMS,
        vis_threshold: float = 0.5,
        low_vis_cutoff_scale: float = 0.3,
    ):
        self.p = params
        self.vis_threshold = vis_threshold
        self.low_vis_cutoff_scale = low_vis_cutoff_scale
        self.reset()

    def reset(self) -> None:
        self.x: np.ndarray | None = None  # filtered position (N,D)
        self.dx: np.ndarray | None = None  # filtered velocity (N,D), units/s
        self.t_ms: float | None = None

    def __call__(
        self, x: np.ndarray, t_ms: float, visibility: np.ndarray | None = None
    ) -> np.ndarray:
        """Feed a measurement (N,D) at time ``t_ms``; returns the filtered (N,D)."""
        x = np.asarray(x, dtype=np.float64)
        if self.x is None or self.t_ms is None or t_ms <= self.t_ms:
            if self.x is not None and self.t_ms is not None and t_ms == self.t_ms:
                return self.x.copy()  # duplicate timestamp: no new information
            self.x, self.dx, self.t_ms = x.copy(), np.zeros_like(x), float(t_ms)
            return self.x.copy()
        dt = (t_ms - self.t_ms) / 1000.0
        low = None
        if visibility is not None:
            low = np.asarray(visibility) < self.vis_threshold  # (N,)
            x = np.where(low[:, None], self.x, x)
        raw_dx = (x - self.x) / dt
        a_d = _alpha(self.p.d_cutoff, dt)
        self.dx = self.dx + a_d * (raw_dx - self.dx)
        speed = np.linalg.norm(self.dx, axis=-1, keepdims=True)  # (N,1)
        cutoff = self.p.min_cutoff + self.p.beta * speed
        if low is not None:
            cutoff = np.where(low[:, None], cutoff * self.low_vis_cutoff_scale, cutoff)
            self.dx = np.where(low[:, None], self.dx * (1 - a_d), self.dx)  # decay velocity
        a = _alpha(cutoff, dt)
        self.x = self.x + a * (x - self.x)
        self.t_ms = float(t_ms)
        return self.x.copy()

    def predict(self, predict_ms: float) -> np.ndarray:
        """Filtered position extrapolated ``predict_ms`` ahead (capped at MAX_PREDICT_MS)."""
        if self.x is None or self.dx is None:
            raise RuntimeError("predict() before any measurement")
        h = min(max(float(predict_ms), 0.0), MAX_PREDICT_MS) / 1000.0
        return self.x + self.dx * h


class LatencyEstimator:
    """Exponential moving average of measured pipeline latency (ms)."""

    def __init__(self, alpha: float = 0.1, initial_ms: float = 0.0):
        self.alpha = alpha
        self.value = float(initial_ms)
        self._n = 0

    def update(self, latency_ms: float) -> float:
        self.value = (
            float(latency_ms)
            if self._n == 0
            else self.value + self.alpha * (latency_ms - self.value)
        )
        self._n += 1
        return self.value

    def predict_ms(self) -> float:
        return min(self.value, MAX_PREDICT_MS)


class LandmarkSmoother:
    """One Euro filters on world and image landmarks (SPEC 4.4). ``cfg``: ``arm.config.Config``."""

    def __init__(self, cfg: Config):
        f = cfg.filter
        self.world = OneEuroFilter(OneEuroParams(f.world_min_cutoff, f.world_beta, f.d_cutoff))
        self.image = OneEuroFilter(OneEuroParams(f.image_min_cutoff, f.image_beta, f.d_cutoff))

    def __call__(self, lm: Landmarks) -> Landmarks:
        w = self.world(lm.world, lm.timestamp_ms, lm.visibility)
        im = self.image(lm.image, lm.timestamp_ms, lm.visibility)
        return Landmarks(w, im, lm.visibility, lm.timestamp_ms, lm.frame_id)

    def reset(self) -> None:
        self.world.reset()
        self.image.reset()
