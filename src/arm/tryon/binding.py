"""Garment-to-body binding (T-20, SPEC 4.10): nearest body triangle, barycentrics, rest gap d0."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from arm.tryon.geometry import MeshProximity, face_normals

FOOTWEAR_REGIONS = ("foot_l", "foot_r", "calf_l", "calf_r")


@dataclass
class Binding:
    """Per garment vertex (V): body face index, barycentrics (V,3), closest point (V,3) and
    signed rest gap d0 (V,) metres along the face normal (negative = inside at rest)."""

    face: np.ndarray
    bary: np.ndarray
    closest: np.ndarray
    d0: np.ndarray
    allowed_faces: np.ndarray | None  # body faces this garment may collide with (None = all)


def allowed_faces_for(region: np.ndarray, faces: np.ndarray, region_ids: list[int]) -> np.ndarray:
    """Indices of body faces whose first vertex lies in one of ``region_ids``."""
    return np.nonzero(np.isin(region[faces[:, 0]], region_ids))[0]


def bind(
    body_verts: np.ndarray,
    body_faces: np.ndarray,
    garment_verts: np.ndarray,
    allowed_faces: np.ndarray | None = None,
) -> Binding:
    """Bind rest-pose garment vertices to the rest-pose (shaped) body."""
    bv = np.asarray(body_verts, np.float64)
    faces = body_faces if allowed_faces is None else body_faces[allowed_faces]
    prox = MeshProximity(bv, faces)
    cp, _, f = prox.query(np.asarray(garment_verts, np.float64))
    fn = face_normals(bv, faces)[f]
    d0 = np.einsum("ij,ij->i", garment_verts - cp, fn)
    face = f if allowed_faces is None else allowed_faces[f]
    return Binding(
        face=face, bary=prox.last_bary.copy(), closest=cp, d0=d0, allowed_faces=allowed_faces
    )
