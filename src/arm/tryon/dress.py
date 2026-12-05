"""Pose an outfit: LBS skinning of body + garments and the collision push (numpy reference).

``Dresser`` binds each garment mesh to the rest body once (T-20) and per pose returns
model-space vertices/normals for the renderer. Runtime speed comes later from the Taichi
paths (T-21.b collider, T-81 skinning); this is the reference used by tests and headless runs.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from arm.tryon.assets import Garment, GltfAsset
from arm.tryon.binding import FOOTWEAR_REGIONS, allowed_faces_for, bind
from arm.tryon.collision import BodyFrame, d_min_from_d0, push_out
from arm.tryon.regions import region_ids_for
from arm.tryon.skinning import lbs


@dataclass
class _Bound:
    key: str
    garment: Garment
    index: int
    footwear: bool
    d_min: np.ndarray


class Dresser:
    def __init__(self, body: GltfAsset, garments: list[Garment], region_map: dict[int, str]):
        self.body = body
        B = body.meshes[0]
        self.foot_faces = allowed_faces_for(
            B.region, B.faces, region_ids_for(list(FOOTWEAR_REGIONS), region_map)
        )
        self._cache: dict[str, list[_Bound]] = {}
        self.items: list[_Bound] = []
        self.set_garments(garments)

    def _bind(self, g: Garment) -> list[_Bound]:
        if g.id not in self._cache:
            B = self.body.meshes[0]
            foot = g.slot == "footwear"
            items = []
            for i, m in enumerate(g.meshes):
                b = bind(B.positions, B.faces, m.positions, self.foot_faces if foot else None)
                items.append(_Bound(f"{g.id}/{i}", g, i, foot, d_min_from_d0(b.d0)))
            self._cache[g.id] = items
        return self._cache[g.id]

    def set_garments(self, garments: list[Garment]) -> None:
        """Change the outfit; bindings are cached per garment id."""
        self.items = [b for g in garments for b in self._bind(g)]

    def pose(self, rotations, collide: bool = True,
             dt: float | None = None) -> dict[str, tuple[np.ndarray, np.ndarray]]:  # fmt: skip
        """Rotations (J,4) -> {"body": (V,3), (V,3)), "<garment>/<i>": ...} in model space.
        ``dt`` is accepted for API parity with ``TaichiDresser`` (no cloth here)."""
        rig, B = self.body.rig, self.body.meshes[0]
        S = rig.skin_matrices(rig.fk(rotations))
        bp, bn = lbs(B.positions, B.joints, B.weights, S, B.normals)
        out = {"body": (bp.astype(np.float32), bn.astype(np.float32))}
        frames = {}
        if collide:
            frames = {False: BodyFrame.build(bp, B.faces),
                      True: BodyFrame.build(bp, B.faces, self.foot_faces)}  # fmt: skip
        for it in self.items:
            m = it.garment.meshes[it.index]
            p, n = lbs(m.positions, m.joints, m.weights, S, m.normals)
            if collide:
                p = push_out(p, frames[it.footwear], it.d_min)
            out[it.key] = (p.astype(np.float32), n.astype(np.float32))
        return out

    def mesh(self, key: str):
        if key == "body":
            return self.body.meshes[0]
        gid, i = key.rsplit("/", 1)
        return next(it.garment.meshes[it.index] for it in self.items if it.key == key)
