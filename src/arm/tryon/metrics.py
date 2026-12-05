"""Measurements used by tests and reports (not per-frame code)."""

from __future__ import annotations

import numpy as np

from arm.tryon.geometry import MeshProximity, face_normals


def signed_distance_to_mesh(
    points: np.ndarray, verts: np.ndarray, faces: np.ndarray, prox: MeshProximity | None = None
) -> np.ndarray:
    """Signed distance (N,) of points to a closed mesh: negative = inside.

    Sign from the face normal at the exact closest point (posed mesh). This is the method
    that reproduces the 2026-12-05 detection numbers in docs/ASSETS.md.
    """
    prox = prox or MeshProximity(verts, faces)
    cp, dist, f = prox.query(points)
    fn = face_normals(np.asarray(verts, np.float64), faces)
    sign = np.sign(np.einsum("ij,ij->i", points - cp, fn[f]))
    sign[sign == 0] = 1.0
    return dist * sign


def penetration_fraction(
    points: np.ndarray,
    verts: np.ndarray,
    faces: np.ndarray,
    depth: float = 1e-3,
    prox: MeshProximity | None = None,
) -> float:
    """Fraction of points more than ``depth`` metres inside the mesh (ASSETS.md "穿模")."""
    sd = signed_distance_to_mesh(points, verts, faces, prox)
    return float(np.mean(sd < -depth))
