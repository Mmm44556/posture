"""Placement of the posed rig in the camera (SPEC 4.8) and camera-convention conversions.

Coordinate systems
------------------
- OpenCV camera ("cv"): x right, y down, z forward (into the scene), metres.
- Renderer / glTF camera space ("gl"): camera at the origin looking along -Z, Y up, X right.
  ``gl = CV_TO_GL @ cv`` with CV_TO_GL = diag(1, -1, -1) (its own inverse).
- Rig model space: glTF axes as the assets are authored, rotations from the retarget.

Placement: the retargeted pose already carries the body orientation in camera axes
(MediaPipe world axes follow the camera, see arm.core.landmarks), i.e. R0 = CV_TO_GL as the
model -> cv rotation. ``cv2.solvePnP`` on (posed joint landmarks 3D, image landmarks 2D)
refines it; the final rotation is a weighted blend (``pnp_weight``) of R0 and the PnP
rotation, then the translation is re-solved in closed form (linear least squares) for that
rotation. The translation can be smoothed with a One Euro filter.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from arm.core import quat
from arm.core.capture import CameraIntrinsics
from arm.core.filters import OneEuroFilter, OneEuroParams
from arm.core.landmarks import LandmarkModel, Landmarks

CV_TO_GL = np.diag([1.0, -1.0, -1.0])
PNP_POINTS = (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)  # shoulders..ankles
ROOT_SMOOTHING = OneEuroParams(0.5, 2.0, 0.5)


def cv_to_gl(p: np.ndarray) -> np.ndarray:
    """Points (...,3) OpenCV camera -> renderer camera space."""
    return np.asarray(p, dtype=np.float64) @ CV_TO_GL.T


gl_to_cv = cv_to_gl  # the conversion is an involution


def transform_cv_to_gl(m: np.ndarray) -> np.ndarray:
    """4x4 transform producing cv coordinates -> the same transform producing gl ones."""
    c = np.eye(4)
    c[:3, :3] = CV_TO_GL
    return c @ m


def gl_projection(k: CameraIntrinsics, near: float = 0.05, far: float = 20.0) -> np.ndarray:
    """OpenGL-style 4x4 projection for camera space ``gl`` that reproduces the pinhole
    intrinsics: NDC x = 2u/W - 1, NDC y = 1 - 2v/H (v down in pixels), depth in [-1, 1]."""
    w, h = k.width, k.height
    return np.array([
        [2 * k.fx / w, 0.0, 1 - 2 * k.cx / w, 0.0],
        [0.0, 2 * k.fy / h, 2 * k.cy / h - 1, 0.0],
        [0.0, 0.0, -(far + near) / (far - near), -2 * far * near / (far - near)],
        [0.0, 0.0, -1.0, 0.0],
    ])  # fmt: skip


def project_cv(k: CameraIntrinsics, p: np.ndarray) -> np.ndarray:
    """OpenCV pinhole projection (...,3) -> pixels (...,2)."""
    p = np.asarray(p, dtype=np.float64)
    return np.stack([k.fx * p[..., 0] / p[..., 2] + k.cx, k.fy * p[..., 1] / p[..., 2] + k.cy], -1)


def solve_translation(
    k: CameraIntrinsics, R: np.ndarray, X: np.ndarray, uv: np.ndarray, w: np.ndarray | None = None
) -> np.ndarray:
    """Least-squares t for fixed rotation R: minimise algebraic error of
    (u - cx) (Z + tz) = fx (X + tx) and the same for v. X (N,3) model points, uv (N,2)."""
    Y = X @ R.T
    a, b = uv[:, 0] - k.cx, uv[:, 1] - k.cy
    rows = np.concatenate([
        np.column_stack([np.full(len(Y), k.fx), np.zeros(len(Y)), -a]),
        np.column_stack([np.zeros(len(Y)), np.full(len(Y), k.fy), -b]),
    ])  # fmt: skip
    rhs = np.concatenate([a * Y[:, 2] - k.fx * Y[:, 0], b * Y[:, 2] - k.fy * Y[:, 1]])
    if w is not None:
        ww = np.sqrt(np.concatenate([w, w]))
        rows, rhs = rows * ww[:, None], rhs * ww
    t, *_ = np.linalg.lstsq(rows, rhs, rcond=None)
    return t


@dataclass
class Placement:
    """Model -> camera transform: ``cv = R @ p + t``."""

    R: np.ndarray  # (3,3)
    t: np.ndarray  # (3,)

    @property
    def matrix_cv(self) -> np.ndarray:
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = self.R, self.t
        return m

    @property
    def matrix_gl(self) -> np.ndarray:
        """Root transform for ``Rig.fk(..., root=)`` in renderer camera space."""
        return transform_cv_to_gl(self.matrix_cv)

    def to_cv(self, p: np.ndarray) -> np.ndarray:
        return np.asarray(p) @ self.R.T + self.t


class Placer:
    """Per-frame placement with optional One Euro smoothing of the translation."""

    def __init__(
        self,
        model: LandmarkModel,
        intrinsics: CameraIntrinsics,
        pnp_weight: float = 0.3,
        smooth: OneEuroParams | None = ROOT_SMOOTHING,
        min_vis: float = 0.5,
    ):
        self.model = model
        self.k = intrinsics
        self.pnp_weight = pnp_weight
        self.min_vis = min_vis
        self.filter = None if smooth is None else OneEuroFilter(smooth)
        self._last_t: np.ndarray | None = None

    def place(self, rotations: np.ndarray, landmarks: Landmarks) -> Placement | None:
        """Rotations (J,4) from the retarget + this frame's landmarks -> Placement."""
        idx = [i for i in PNP_POINTS if landmarks.visibility[i] >= self.min_vis]
        if len(idx) < 4:
            return None
        X = self.model.positions(rotations)[idx]  # model space (glTF axes)
        uv = landmarks.image[idx, :2] * [self.k.width, self.k.height]
        R0 = CV_TO_GL.copy()  # model axes -> camera axes (retarget is in camera axes)
        t0 = solve_translation(self.k, R0, X, uv)
        R = R0
        if self.pnp_weight > 0 and len(idx) >= 6:
            ok, rvec, tvec = cv2.solvePnP(
                X.astype(np.float64), uv.astype(np.float64), self.k.K, None,
                rvec=cv2.Rodrigues(R0)[0], tvec=t0.reshape(3, 1), useExtrinsicGuess=True,
                flags=cv2.SOLVEPNP_ITERATIVE,
            )  # fmt: skip
            if ok and np.all(np.isfinite(rvec)):
                q0 = quat.from_matrix(R0)
                q1 = quat.from_matrix(cv2.Rodrigues(rvec)[0])
                R = quat.to_matrix(quat.slerp(q0, q1, self.pnp_weight))
        t = solve_translation(self.k, R, X, uv)
        if t[2] <= 0 or not np.all(np.isfinite(t)):
            return None
        if self.filter is not None:
            t = self.filter(t[None], landmarks.timestamp_ms)[0]
        self._last_t = t
        return Placement(R, t)
