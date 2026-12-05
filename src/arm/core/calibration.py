"""Chessboard camera calibration (OpenCV), used by ``tools/calibrate_camera.py``."""

from __future__ import annotations

from collections.abc import Iterable

import cv2
import numpy as np

from arm.core.capture import CameraIntrinsics


def board_points(pattern: tuple[int, int], square: float) -> np.ndarray:
    """(N,3) float32 inner-corner coordinates on the board plane (z=0), metres."""
    cols, rows = pattern
    g = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2)
    return np.hstack([g * square, np.zeros((len(g), 1))]).astype(np.float32)


def find_corners(rgb: np.ndarray, pattern: tuple[int, int]) -> np.ndarray | None:
    """Sub-pixel inner corners (N,1,2) float32, or None if the board is not found."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    ok, c = cv2.findChessboardCorners(
        gray, pattern, flags=cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE
    )
    if not ok:
        return None
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)
    return cv2.cornerSubPix(gray, c, (5, 5), (-1, -1), crit)


def calibrate(
    images: Iterable[np.ndarray],
    pattern: tuple[int, int] = (9, 6),
    square: float = 0.025,
    min_views: int = 5,
) -> tuple[CameraIntrinsics, float, int]:
    """Calibrate from RGB images. Returns (intrinsics, RMS reprojection error px, views used).

    Distortion is estimated (k1, k2, p1, p2) but only the pinhole part is returned: the
    renderer uses a pinhole camera; RMS shows whether that is adequate.
    """
    obj = board_points(pattern, square)
    objs, imgs, size = [], [], None
    for rgb in images:
        size = (rgb.shape[1], rgb.shape[0])
        c = find_corners(rgb, pattern)
        if c is not None:
            objs.append(obj)
            imgs.append(c)
    if len(imgs) < min_views:
        raise ValueError(f"chessboard found in {len(imgs)} images, need >= {min_views}")
    rms, K, _, _, _ = cv2.calibrateCamera(objs, imgs, size, None, None, flags=cv2.CALIB_FIX_K3)
    intr = CameraIntrinsics(K[0, 0], K[1, 1], K[0, 2], K[1, 2], size[0], size[1])
    return intr, float(rms), len(imgs)
