"""Linear blend skinning, numpy reference implementation (ground truth for the Taichi port).

Hot path: fully vectorised, no per-vertex Python loops.
"""

from __future__ import annotations

import numpy as np


def blend_matrices(skin_mats: np.ndarray, joints: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Per-vertex blended 3x4 matrices.

    skin_mats: (J,4,4) = world @ ibm.  joints: (V,4) int.  weights: (V,4) summing to 1.
    Returns (V,3,4).
    """
    m = skin_mats[:, :3, :]  # (J,3,4)
    return np.einsum("vk,vkij->vij", weights, m[joints], optimize=True)


def lbs(
    positions: np.ndarray,
    joints: np.ndarray,
    weights: np.ndarray,
    skin_mats: np.ndarray,
    normals: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Skin bind-pose vertices.

    positions: (V,3) metres, bind pose.  normals: (V,3) unit or None.
    Returns (posed positions (V,3) float32, posed unit normals (V,3) float32 or None).
    Normals use the blended 3x3 part and are renormalised (SPEC 4.9).
    """
    blended = blend_matrices(skin_mats, joints, weights)
    rot = blended[:, :, :3]
    pos = np.einsum("vij,vj->vi", rot, positions, optimize=True) + blended[:, :, 3]
    nrm = None
    if normals is not None:
        nrm = np.einsum("vij,vj->vi", rot, normals, optimize=True)
        nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
        nrm = nrm.astype(np.float32)
    return pos.astype(np.float32), nrm


def skin_mesh(mesh, skin_mats: np.ndarray, positions: np.ndarray | None = None):
    """Convenience: skin a ``SkinnedMesh`` (optionally with shaped rest ``positions``)."""
    rest = mesh.positions if positions is None else positions
    return lbs(rest, mesh.joints, mesh.weights, skin_mats, mesh.normals)
