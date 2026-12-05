"""Push skinned garment vertices out of the skinned body (T-21, SPEC 4.10). numpy reference.

Per frame and iteration: exact closest point p on the posed body (restricted to the garment's
allowed faces) and its face normal n; if dot(v - p, n) < d_min and |v - p| <= MAX_DIST,
move v to p + d_min * n. Near-equidistant faces resolve to the smallest face index
(geometry.TIE_EPS).
Using the exact closest face (not only the rest-pose binding) is required: at a 120° elbow the
sleeve sinks into the *other* arm segment, which the rest binding does not see (PROGRESS T-12).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from arm.tryon.geometry import MeshProximity, face_normals

D_MIN_LO = 0.002
D_MIN_HI = 0.008
MAX_DIST = 0.06  # vertices farther than this from the body are never pushed (both backends)


def d_min_from_d0(d0: np.ndarray, extra: np.ndarray | float = 0.0) -> np.ndarray:
    """d_min = clamp(0.5 * d0, 2 mm, 8 mm) + extra (inner-layer ease for outer garments)."""
    return np.clip(0.5 * np.asarray(d0, np.float64), D_MIN_LO, D_MIN_HI) + extra


@dataclass
class BodyFrame:
    """Posed body prepared for collision queries (build once per frame per face subset)."""

    verts: np.ndarray
    faces: np.ndarray  # face subset (global indices in ``face_ids``)
    face_ids: np.ndarray
    normals: np.ndarray  # (F_sub,3) unit face normals
    prox: MeshProximity

    @classmethod
    def build(
        cls, body_verts: np.ndarray, body_faces: np.ndarray, allowed_faces: np.ndarray | None = None
    ) -> BodyFrame:
        v = np.asarray(body_verts, np.float64)
        ids = np.arange(len(body_faces)) if allowed_faces is None else np.asarray(allowed_faces)
        f = body_faces[ids]
        return cls(v, f, ids, face_normals(v, f), MeshProximity(v, f))


def push_out(
    garment_verts: np.ndarray,
    body: BodyFrame,
    d_min: np.ndarray,
    iters: int = 4,
    max_dist: float = MAX_DIST,
) -> np.ndarray:
    """Returns pushed copy (V,3) float32 of posed garment vertices."""
    v = np.asarray(garment_verts, np.float64).copy()
    active = np.arange(len(v))
    for _ in range(iters):
        if active.size == 0:
            break
        p, d, f = body.prox.query(v[active])
        n = body.normals[f]
        s = np.einsum("ij,ij->i", v[active] - p, n)
        hit = (s < d_min[active]) & (d <= max_dist)
        idx = active[hit]
        v[idx] = p[hit] + d_min[idx, None] * n[hit]
        active = idx  # only moved vertices can still be inside something new
    return v.astype(np.float32)
