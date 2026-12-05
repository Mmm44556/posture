"""Layered garments: outer-layer ease and the inner-pokes-through-outer check (T-22).

Check: rays from posed body vertices (in regions both garments cover) along the smooth body
normal, length 10 cm. If both garments are hit and the inner garment's first hit is farther
out than the outer garment's, the inner garment pokes through the outer one at that ray.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

import numpy as np

from arm.tryon.assets import Garment
from arm.tryon.regions import region_ids_for

RAY_LEN = 0.10

# Known asset defects excluded from the check (docs/ASSETS.md): (inner, outer) -> body regions
# whose rays are not counted. A5: jacket collar too small for the hoodie's hood / neckline.
EXCEPTIONS: dict[tuple[str, str], tuple[str, ...]] = {
    ("top_hoodie_grey_01", "outer_jacket_navy_01"): ("neck",),
}


@dataclass(frozen=True)
class LayerPair:
    inner: str
    outer: str
    shared: tuple[str, ...]  # coverage names both garments cover


def layer_pairs(garments: dict[str, Garment]) -> list[LayerPair]:
    """All (inner, outer) garment pairs of different slots with overlapping coverage."""
    out = []
    for a, b in product(garments.values(), repeat=2):
        if a.layer < b.layer and a.slot != b.slot:
            shared = tuple(sorted(set(a.meta["coverage"]) & set(b.meta["coverage"])))
            if shared:
                out.append(LayerPair(a.id, b.id, shared))
    return sorted(out, key=lambda p: (p.inner, p.outer))


def inner_ease_extra(
    outer_face_region: np.ndarray, inner: Garment, region_map: dict[int, str]
) -> np.ndarray:
    """Per outer-garment vertex extra d_min: the inner garment's ease where it covers the body
    region the vertex is bound to (SPEC 4.10 "疊穿")."""
    ids = region_ids_for(list(inner.meta["coverage"]), region_map)
    return np.where(np.isin(outer_face_region, ids), float(inner.meta["ease_m"]), 0.0)


def first_hits(
    origins: np.ndarray,
    dirs: np.ndarray,
    verts: np.ndarray,
    faces: np.ndarray,
    max_t: float = RAY_LEN,
) -> np.ndarray:
    """Distance to the first intersection with the mesh along each ray (inf if none <= max_t)."""
    import trimesh  # tests/tools only

    mesh = trimesh.Trimesh(verts, faces, process=False)
    t = np.full(len(origins), np.inf)
    loc, ray_idx, _ = mesh.ray.intersects_location(origins, dirs, multiple_hits=True)
    if len(ray_idx):
        d = np.einsum("ij,ij->i", loc - origins[ray_idx], dirs[ray_idx])
        ok = (d >= 0) & (d <= max_t)
        np.minimum.at(t, ray_idx[ok], d[ok])
    return t


def poke_through_fraction(
    origins: np.ndarray,
    dirs: np.ndarray,
    inner: tuple[np.ndarray, np.ndarray],
    outer: tuple[np.ndarray, np.ndarray],
    tol: float = 0.0,
) -> tuple[float, int]:
    """(fraction of rays hitting both where inner is farther than outer + tol, n such rays)."""
    ti = first_hits(origins, dirs, *inner)
    to = first_hits(origins, dirs, *outer)
    both = np.isfinite(ti) & np.isfinite(to)
    n = int(both.sum())
    if n == 0:
        return 0.0, 0
    return float(np.mean(ti[both] > to[both] + tol)), n


def ray_origins(
    body_verts: np.ndarray,
    body_normals: np.ndarray,
    region: np.ndarray,
    region_ids: list[int],
    offset: float = 1e-4,
) -> tuple[np.ndarray, np.ndarray]:
    sel = np.isin(region, region_ids)
    n = body_normals[sel]
    return body_verts[sel] + offset * n, n


def outward_face_sign(
    garment_verts: np.ndarray,
    garment_faces: np.ndarray,
    body_verts: np.ndarray,
    body_faces: np.ndarray,
) -> np.ndarray:
    """(F,) +1/-1 so that sign * face normal points away from the body (rest pose)."""
    from arm.tryon.geometry import MeshProximity, face_normals

    v = np.asarray(garment_verts, np.float64)
    c = v[garment_faces].mean(axis=1)
    cp, _, _ = MeshProximity(body_verts, body_faces).query(c)
    out = np.einsum("ij,ij->i", face_normals(v, garment_faces), c - cp)
    return np.where(out >= 0, 1.0, -1.0)


def push_from_inner(
    outer_verts: np.ndarray,
    inner_verts: np.ndarray,
    inner_faces: np.ndarray,
    inner_sign: np.ndarray,
    mask: np.ndarray | None = None,
    gap: float = 0.003,
    max_dist: float = 0.03,
    iters: int = 3,
) -> np.ndarray:
    """Push outer-garment vertices (where ``mask``, default all) to at least ``gap`` outside the
    posed inner garment surface (faces oriented by ``inner_sign``). Same rule as the body push;
    vertices farther than ``max_dist`` from the inner garment are untouched."""
    from arm.tryon.collision import BodyFrame, push_out

    frame = BodyFrame.build(inner_verts, inner_faces)
    frame.normals = frame.normals * inner_sign[:, None]
    d_min = np.full(len(outer_verts), gap) if mask is None else np.where(mask, gap, -1e9)
    return push_out(outer_verts, frame, d_min, iters=iters, max_dist=max_dist)
