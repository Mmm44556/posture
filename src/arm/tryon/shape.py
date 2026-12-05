"""Apply body-shape parameters to the rig and to every skinned mesh (T-14, SPEC 4.9).

v_rest = (v_base + Σ w_i Δ_i) · scale ; joints_rest = (j_base + Σ w_i jointΔ_i) · scale ;
inverse bind matrices are recomputed. Recompute only when the shape changes, not per frame.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from arm.core.rig import Rig
from arm.core.shape_basis import ShapeBasis
from arm.tryon.assets import SkinnedMesh


@dataclass
class ShapedMesh:
    mesh: SkinnedMesh
    positions: np.ndarray  # (V,3) float32 shaped rest positions
    normals: np.ndarray  # (V,3) float32 unit


def shape_rig(rig: Rig, basis: ShapeBasis, weights: dict[str, float], scale: float = 1.0) -> Rig:
    base = rig.joint_positions()
    return rig.with_rest_positions(base + basis.joint_offsets(weights, rig), scale)


def shape_mesh(mesh: SkinnedMesh, weights: dict[str, float], scale: float = 1.0) -> ShapedMesh:
    pos = mesh.positions.astype(np.float64)
    nrm = mesh.normals.astype(np.float64)
    for key, w in weights.items():
        if w == 0.0:
            continue
        if key in mesh.morph_positions:
            pos = pos + w * mesh.morph_positions[key]
        if key in mesh.morph_normals:
            nrm = nrm + w * mesh.morph_normals[key]
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    return ShapedMesh(mesh, (pos * scale).astype(np.float32), nrm.astype(np.float32))


def apply_shape(
    rig: Rig,
    meshes: list[SkinnedMesh],
    basis: ShapeBasis,
    weights: dict[str, float],
    scale: float = 1.0,
) -> tuple[Rig, list[ShapedMesh]]:
    """Shaped rig + shaped rest meshes. ``weights`` keys are BS_* in [-1, 1]."""
    lo, hi = basis.range
    for k, w in weights.items():
        if not lo - 1e-9 <= w <= hi + 1e-9:
            raise ValueError(f"{k}={w} outside [{lo}, {hi}]")
    return shape_rig(rig, basis, weights, scale), [shape_mesh(m, weights, scale) for m in meshes]
