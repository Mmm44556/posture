"""Taichi dressing path (T-81): LBS of body + garments and the collision push on the device.

Same results as ``dress.Dresser`` (numpy reference) within float precision. Garment meshes are
concatenated into two groups, clothing (pushed against the whole body) and footwear (pushed
against the foot faces); each group is skinned by one kernel straight into its collider's
vertex field and pushed with one launch, then copied back once. Kernels are compiled at
construction / outfit change (``warmup``) and cached on disk (``offline_cache``), so the first
real frame does not stall.

Note: the colliders' vertex fields are owned by this class while ``pose`` runs; the cloth
(T-70) must use its own collider until it is wired in (T-71).
"""

import numpy as np
import taichi as ti

from arm.tryon.assets import Garment, GltfAsset
from arm.tryon.collision_ti import TaichiCollider, ensure_taichi
from arm.tryon.dress import Dresser

ORIGIN = (-4.0, -4.0, -4.0)  # fixed grid origin (model space, metres); any value is exact


@ti.data_oriented
class _SkinGroup:
    """Concatenated bind-pose meshes skinned by one kernel."""

    def __init__(self, positions, normals, joints, weights, fp, np_fp):
        self.n = n = len(positions)
        size = max(n, 1)
        self.rest = ti.Vector.field(3, fp, shape=size)
        self.rn = ti.Vector.field(3, fp, shape=size)
        self.j = ti.Vector.field(4, ti.i32, shape=size)
        self.w = ti.Vector.field(4, fp, shape=size)
        self.out = ti.Vector.field(3, fp, shape=size)
        self.nout = ti.Vector.field(3, fp, shape=size)
        if n:
            self.rest.from_numpy(np.ascontiguousarray(positions, np_fp))
            self.rn.from_numpy(np.ascontiguousarray(normals, np_fp))
            self.j.from_numpy(np.ascontiguousarray(joints, np.int32))
            self.w.from_numpy(np.ascontiguousarray(weights, np_fp))

    @ti.kernel
    def skin(self, S: ti.template(), out: ti.template(), n: ti.i32):
        for i in range(n):
            m = self.w[i][0] * S[self.j[i][0]]
            for k in ti.static(range(1, 4)):
                m += self.w[i][k] * S[self.j[i][k]]
            p = self.rest[i]
            q = self.rn[i]
            out[i] = ti.Vector([
                m[0, 0] * p[0] + m[0, 1] * p[1] + m[0, 2] * p[2] + m[0, 3],
                m[1, 0] * p[0] + m[1, 1] * p[1] + m[1, 2] * p[2] + m[1, 3],
                m[2, 0] * p[0] + m[2, 1] * p[1] + m[2, 2] * p[2] + m[2, 3],
            ])  # fmt: skip
            nr = ti.Vector([
                m[0, 0] * q[0] + m[0, 1] * q[1] + m[0, 2] * q[2],
                m[1, 0] * q[0] + m[1, 1] * q[1] + m[1, 2] * q[2],
                m[2, 0] * q[0] + m[2, 1] * q[1] + m[2, 2] * q[2],
            ])  # fmt: skip
            self.nout[i] = nr / ti.max(nr.norm(), 1e-12)

    @ti.kernel
    def pack(self, src: ti.template(), dst: ti.template(), off: ti.i32, n: ti.i32):
        """dst[off + i] = (position src[i], normal nout[i]) for a single read-back."""
        for i in range(n):
            p = src[i]
            q = self.nout[i]
            dst[off + i] = ti.Vector([p[0], p[1], p[2], q[0], q[1], q[2]])


@ti.kernel
def _copy3(src: ti.template(), dst: ti.template()):
    for i in src:
        dst[i] = src[i]


def _concat(meshes):
    if not meshes:
        z = np.zeros((0, 3))
        return z, z, np.zeros((0, 4), np.int32), np.zeros((0, 4)), [0]
    off = np.cumsum([0] + [m.n_vertices for m in meshes]).tolist()
    return (np.concatenate([m.positions for m in meshes]),
            np.concatenate([m.normals for m in meshes]),
            np.concatenate([m.joints for m in meshes]),
            np.concatenate([m.weights for m in meshes]), off)  # fmt: skip


class TaichiDresser(Dresser):
    """Drop-in for ``Dresser`` (same ``items`` / ``pose`` / ``mesh`` / ``set_garments``)."""

    def __init__(self, body: GltfAsset, garments: list[Garment], region_map: dict[int, str],
                 max_garment_verts: int = 65536, cloth: bool = False,
                 teleport_deg: float = 60.0):  # fmt: skip
        _, prec = ensure_taichi()
        self.fp = ti.f64 if prec == "f64" else ti.f32
        self.np_fp = np.float64 if prec == "f64" else np.float32
        B = body.meshes[0]
        self.S = ti.Matrix.field(4, 4, self.fp, shape=body.rig.n)
        self.body_group = _SkinGroup(B.positions, B.normals, B.joints, B.weights, self.fp,
                                     self.np_fp)  # fmt: skip
        self.colliders = {False: self._collider(B, None, max_garment_verts)}
        self._max_gv = max_garment_verts
        self._groups: dict[bool, tuple[_SkinGroup, list]] = {}
        self._body = body
        self.cloth = bool(cloth)
        self.teleport_deg = float(teleport_deg)
        self._sims: dict = {}
        self._prev_q: np.ndarray | None = None
        super().__init__(body, garments, region_map)  # binds, then calls set_garments

    def set_garments(self, garments: list[Garment]) -> None:
        super().set_garments(garments)
        B = self._body.meshes[0]
        self._groups = {}
        for foot in (False, True):
            items = [it for it in self.items if it.footwear == foot]
            meshes = [it.garment.meshes[it.index] for it in items]
            pos, nrm, jnt, wgt, off = _concat(meshes)
            if len(pos) > self._max_gv:
                raise ValueError(f"{len(pos)} garment vertices > max_garment_verts")
            if foot and items and True not in self.colliders:
                self.colliders[True] = self._collider(B, self.foot_faces, self._max_gv)
            group = _SkinGroup(pos, nrm, jnt, wgt, self.fp, self.np_fp)
            if items:
                dmin = np.zeros(self._max_gv, self.np_fp)
                dmin[: len(pos)] = np.concatenate([it.d_min for it in items])
                self.colliders[foot].dmin.from_numpy(dmin)  # each collider serves one group
                self._groups[foot] = (group, items, off)
        total = B.n_vertices + sum(g[0].n for g in self._groups.values())
        self._packed = ti.Vector.field(6, self.fp, shape=total)
        self._frames = 0
        self._sims = {}
        if self.cloth and False in self._groups:  # footwear is never simulated
            from arm.tryon.cloth import ClothSim

            group, items, offs = self._groups[False]
            for it, a in zip(items, offs[:-1], strict=True):
                m = it.garment.meshes[it.index]
                if it.garment.meta.get("sim", {}).get("enabled") and (m.sim_weight > 0).any():
                    sim = ClothSim(m, it.garment.meta["sim"], it.d_min, self.colliders[False])
                    self._sims[it.key] = (sim, a)
        self.warmup()

    @staticmethod
    def _collider(B, allowed, max_gv) -> TaichiCollider:
        # cell 3 cm x 2 rings (= MAX_DIST): same exact result as 2 cm x 3, ~40 % faster push
        return TaichiCollider(B.faces, B.n_vertices, allowed, max_garment_verts=max_gv,
                              cell=0.03, rings=2)  # fmt: skip

    def _rotation_jump(self, q: np.ndarray) -> float:
        """Largest per-joint rotation change since the previous frame, degrees."""
        d = np.abs(np.sum(q * self._prev_q, axis=1)).clip(0.0, 1.0)
        return float(np.degrees(2.0 * np.arccos(d.min())))

    def warmup(self) -> None:
        """Compile every kernel now (rest pose), not on the first live frame. Run a few times:
        Metal finalises pipelines lazily on the first launches after compilation."""
        rest = np.tile([1.0, 0.0, 0.0, 0.0], (self._body.rig.n, 1))
        for _ in range(3):
            self.pose(rest)
        self._prev_q = None  # the first live frame resets the cloth onto the body

    def pose(self, rotations, collide: bool = True,
             dt: float | None = None) -> dict[str, tuple[np.ndarray, np.ndarray]]:  # fmt: skip
        """Same as ``Dresser.pose``. One host read-back per frame (the packed output).
        With ``cloth`` (and ``collide``), sim garments are advanced by ``dt`` seconds
        (default 1/30); a rotation jump > ``teleport_deg`` resets them onto the body."""
        rig = self._body.rig
        q = np.asarray(rotations, np.float64)
        reset = self._prev_q is None or self._rotation_jump(q) > self.teleport_deg
        self._prev_q = q.copy()
        self.S.from_numpy(np.ascontiguousarray(rig.skin_matrices(rig.fk(rotations)), self.np_fp))
        bg = self.body_group
        c0 = self.colliders[False]
        bg.skin(self.S, c0.bv, bg.n)  # body straight into the collider
        bg.pack(c0.bv, self._packed, 0, bg.n)
        check = self._frames % 30 == 0  # capacity read-back (a sync) only now and then
        self._frames += 1
        off = bg.n
        spans = []
        for foot, (group, items, offs) in self._groups.items():
            n = group.n
            if collide:
                c = self.colliders[foot]
                if c is not c0:
                    _copy3(c0.bv, c.bv)
                c.rebuild(ORIGIN, check=check)
                group.skin(self.S, c.gv, n)
                c._push(n, *ORIGIN)
                group.pack(c.gv, self._packed, off, n)
                if not foot:
                    for sim, a in self._sims.values():
                        sim.step_device(c, a, self._packed, off + a, dt or 1.0 / 30.0, reset)
            else:
                group.skin(self.S, group.out, n)
                group.pack(group.out, self._packed, off, n)
            spans.append((items, offs, off))
            off += n
        arr = self._packed.to_numpy().astype(np.float32, copy=False)  # fresh array per frame
        out = {"body": (arr[: bg.n, :3], arr[: bg.n, 3:])}
        for items, offs, base in spans:
            for it, a, b in zip(items, offs[:-1], offs[1:], strict=True):
                out[it.key] = (
                    arr[base + a : base + b, :3].copy(),
                    arr[base + a : base + b, 3:].copy(),
                )
        return out
