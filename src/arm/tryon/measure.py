"""Body measurements per body_shape_basis.json ``measure_definitions`` (T-14).

Silhouette widths use the horizontal cross-section loop that contains the body centre line
(arms in A-pose form separate loops). Heights are relative to rest joints so that they move
with the skeleton (BS_leg_length lifts the torso). Offsets were fitted against the ``raw``
values in body_shape_basis.json; see docs/PROGRESS.md (T-14).
"""

from __future__ import annotations

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from arm.core.rig import Rig

# (joint, vertical offset in metres)
CHEST_LINE = ("spine_03", -0.07)  # literal definition; does NOT reproduce raw (see PROGRESS)
WAIST_LINE = ("spine_02", -0.0275)
HIP_LINE = ("pelvis", -0.0825)


def section_loops(verts: np.ndarray, faces_welded: np.ndarray, h: float) -> list[np.ndarray]:
    """Cross-section of a (welded, closed) mesh at y = h. Returns list of (n_i,3) point sets."""
    y = verts[:, 1]
    above = y[faces_welded] > h
    cross = above.any(1) & ~above.all(1)
    tri = faces_welded[cross]
    if len(tri) == 0:
        return []
    e = np.stack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], axis=1)  # (T,3,2)
    ecross = above[cross][:, [0, 1, 2]] != above[cross][:, [1, 2, 0]]  # (T,3)
    keys = np.sort(e, axis=2)
    seg_edges = keys[ecross].reshape(-1, 2, 2)  # each crossing face has exactly 2 crossing edges
    flat = seg_edges.reshape(-1, 2)
    uniq, inv = np.unique(flat, axis=0, return_inverse=True)
    inv = inv.reshape(-1, 2)
    a, b = verts[uniq[:, 0]], verts[uniq[:, 1]]
    t = (h - a[:, 1]) / (b[:, 1] - a[:, 1])
    pts = a + t[:, None] * (b - a)
    n = len(uniq)
    g = coo_matrix((np.ones(len(inv)), (inv[:, 0], inv[:, 1])), shape=(n, n))
    nc, lab = connected_components(g, directed=False)
    return [pts[lab == c] for c in range(nc)]


def center_width(verts: np.ndarray, faces_welded: np.ndarray, h: float) -> float:
    """x-extent of the cross-section loop closest to the centre line x = 0."""
    loops = section_loops(verts, faces_welded, h)
    if not loops:
        return float("nan")
    best = min(loops, key=lambda p: abs(p[:, 0].mean()))
    return float(best[:, 0].max() - best[:, 0].min())


def measure_body(verts: np.ndarray, faces_welded: np.ndarray, rig: Rig) -> dict[str, float]:
    """All six measures (metres) for a rest-pose body mesh and its (shaped) rig."""
    j = rig.joint_positions()

    def dist(a: str, b: str) -> float:
        return float(np.linalg.norm(j[rig.idx(a)] - j[rig.idx(b)]))

    def width(line: tuple[str, float]) -> float:
        return center_width(verts, faces_welded, j[rig.idx(line[0]), 1] + line[1])

    return {
        "shoulder_width": dist("upperarm_l", "upperarm_r"),
        "chest_width": width(CHEST_LINE),
        "waist_width": width(WAIST_LINE),
        "hip_width": width(HIP_LINE),
        "leg_length": dist("thigh_l", "foot_l"),
        "arm_length": dist("upperarm_l", "hand_l"),
    }
