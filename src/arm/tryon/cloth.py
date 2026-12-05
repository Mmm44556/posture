"""PBD cloth for ``sim.enabled`` garments (T-70, SPEC 4.11). Taichi (``ti.metal``; tests
``ti.cpu`` f64).

Per garment mesh, every vertex is a particle:
- ``_SIM_WEIGHT`` w = 0: pinned, placed exactly on the skinned (+ pushed) target each step;
- w > 0: free, pulled back to the target with strength ``attach * (1 - w)`` per substep.
Constraints: mesh-edge distance constraints (bind-pose rest lengths, ``sim.stiffness``),
projected by graph-coloured Gauss-Seidel (edges of one colour share no vertex, so each colour
runs in parallel without races; Jacobi averaging converged far too slowly, PROGRESS T-70).
Gravity (model -Y), damping
(``sim.damping`` per 1/120 s), max speed clamp. Fixed substep ``dt`` (1/120 s): a frame of
``frame_dt`` runs round(frame_dt/dt) substeps, clamped to [2, 4]; the target is interpolated
across substeps. After each substep free particles are pushed out of the body with the
T-21.b collider (same d_min as the skinned push). A target jump larger than ``teleport_m``
(tracking jump, new person) resets the cloth to the target; for ``settle_s`` after a reset
the speed limit ramps up from ``settle_speed`` (soft start).
"""

import numpy as np
import taichi as ti

from arm.tryon.assets import SkinnedMesh
from arm.tryon.collision_ti import TaichiCollider, _closest_on_tri, ensure_taichi

DT = 1.0 / 120.0
SIM_WEIGHT_MAX = 0.6  # ASSETS.md: _SIM_WEIGHT is 0-0.6; larger values are clamped at load
GRAVITY = (0.0, -9.81, 0.0)


def mesh_edges(faces: np.ndarray) -> np.ndarray:
    """Unique undirected edges (E,2) int32 of a triangle mesh."""
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    e = np.sort(e, axis=1)
    return np.unique(e, axis=0).astype(np.int32)


def color_edges(edges: np.ndarray, n_vertices: int) -> np.ndarray:
    """Greedy edge colouring (E,) int: edges of one colour share no vertex, so a colour can
    be projected in parallel without races (graph-coloured Gauss-Seidel). Init only."""
    used = np.zeros(n_vertices, dtype=np.int64)  # bitmask of colours at each vertex
    colors = np.empty(len(edges), dtype=np.int32)
    for k, (a, b) in enumerate(edges.tolist()):
        free = ~(int(used[a]) | int(used[b]))
        c = (free & -free).bit_length() - 1  # lowest free colour
        if c >= 63:
            raise ValueError("vertex degree too high for 63 colours")
        colors[k] = c
        used[a] |= 1 << c
        used[b] |= 1 << c
    return colors


def edge_stretch(x: np.ndarray, edges: np.ndarray, rest: np.ndarray) -> np.ndarray:
    """Relative edge length change (E,) = |x_i - x_j| / rest - 1."""
    d = np.linalg.norm(x[edges[:, 0]] - x[edges[:, 1]], axis=1)
    return d / np.maximum(rest, 1e-12) - 1.0


@ti.data_oriented
class ClothSim:
    def __init__(
        self,
        mesh: SkinnedMesh,
        sim: dict,
        d_min: np.ndarray,
        collider: TaichiCollider | None = None,
        iters: int = 8,
        attach: float = 0.1,
        max_speed: float = 4.0,
        teleport_m: float = 0.25,
        settle_s: float = 0.5,
        substep_dt: float = DT,
        settle_speed: float = 0.5,
        gravity=GRAVITY,
    ):
        _, prec = ensure_taichi()
        fp = ti.f64 if prec == "f64" else ti.f32
        self.np_fp = np.float64 if prec == "f64" else np.float32
        self.n = n = mesh.n_vertices
        # runtime asset fix: the hoodie's hood has w = 1.0 (out of spec), i.e. no pull back to
        # the body at all, and free-falls off the garment (PROGRESS T-70)
        self.w = np.clip(np.asarray(mesh.sim_weight, np.float64), 0.0, SIM_WEIGHT_MAX)
        edges = mesh_edges(np.asarray(mesh.faces))
        colors = color_edges(edges, n)
        order = np.argsort(colors, kind="stable")
        self.edges = edges[order]
        self.color_offsets = [
            int(v) for v in np.searchsorted(colors[order], np.arange(colors.max() + 2))
        ]
        self.n_colors = len(self.color_offsets) - 1
        self.rest = np.linalg.norm(
            mesh.positions[self.edges[:, 0]] - mesh.positions[self.edges[:, 1]], axis=1
        )
        self.collider = collider
        self.iters = int(iters)
        self.teleport_m = float(teleport_m)
        k = float(sim.get("stiffness", 0.8))
        self.k_iter = 1.0 - (1.0 - k) ** (1.0 / self.iters)  # per-iteration stiffness
        self.damping = float(sim.get("damping", 0.1))
        self.attach, self.max_speed = float(attach), float(max_speed)
        self.settle_s, self.settle_speed = float(settle_s), float(settle_speed)
        self.substep_dt = float(substep_dt)
        self._since_reset = 0.0
        self.gravity = tuple(float(g) for g in gravity)
        free = self.w > 0
        self.free_idx = np.nonzero(free)[0]
        self.pinned_idx = np.nonzero(~free)[0]
        self.d_min = np.asarray(d_min, np.float64)
        dm = np.where(free, d_min, -1e9)  # pinned particles are never pushed

        m = len(self.edges)
        self.x = ti.Vector.field(3, fp, shape=n)
        self.x_old = ti.Vector.field(3, fp, shape=n)
        self.v = ti.Vector.field(3, fp, shape=n)
        self.t0 = ti.Vector.field(3, fp, shape=n)  # target at frame start
        self.t1 = ti.Vector.field(3, fp, shape=n)  # target at frame end
        self.wf = ti.field(fp, shape=n)
        self.dmf = ti.field(fp, shape=n)
        self.e = ti.Vector.field(2, ti.i32, shape=m)
        self.r = ti.field(fp, shape=m)
        self.nf = len(self.free_idx)
        self.fidx = ti.field(ti.i32, shape=max(self.nf, 1))
        if self.nf:
            self.fidx.from_numpy(self.free_idx.astype(np.int32))
        self.bf = ti.field(ti.i32, shape=n)  # cached nearest face per particle (T-71)
        self.e.from_numpy(self.edges)
        self.r.from_numpy(self.rest.astype(self.np_fp))
        self.wf.from_numpy(self.w.astype(self.np_fp))
        self.dmf.from_numpy(dm.astype(self.np_fp))
        self._prev_target: np.ndarray | None = None
        self.resets = 0

    # ------------------------------------------------------------------ kernels
    @ti.func
    def _project(self, c, k):
        a, b = self.e[c][0], self.e[c][1]
        wa = 1.0 if self.wf[a] > 0.0 else 0.0
        wb = 1.0 if self.wf[b] > 0.0 else 0.0
        if wa + wb > 0.0:
            d = self.x[a] - self.x[b]
            ln = d.norm()
            if ln > 1e-12:
                corr = k * (ln - self.r[c]) / (ln * (wa + wb)) * d
                self.x[a] -= wa * corr
                self.x[b] += wb * corr

    @ti.kernel
    def _substep(self, s: float, dt: float, damp: float, vmax: float, gx: float, gy: float,
                 gz: float, k: float, att: float):  # fmt: skip
        """predict -> iters x colours of distance constraints -> attach, in ONE launch: the
        top-level loops of a kernel run in order with a barrier between them (T-71)."""
        for i in self.x:
            tgt = self.t0[i] * (1.0 - s) + self.t1[i] * s
            self.x_old[i] = self.x[i]
            if self.wf[i] <= 0.0:
                self.x[i] = tgt
                self.v[i] = ti.Vector([0.0, 0.0, 0.0])
            else:
                v = (self.v[i] + ti.Vector([gx, gy, gz]) * dt) * damp
                sp = v.norm()
                if sp > vmax:
                    v *= vmax / sp
                self.v[i] = v
                self.x[i] += v * dt
        for _ in ti.static(range(self.iters)):
            for ci in ti.static(range(self.n_colors)):
                for c in range(self.color_offsets[ci], self.color_offsets[ci + 1]):
                    self._project(c, k)
        for i in self.x:
            if self.wf[i] > 0.0:
                tgt = self.t0[i] * (1.0 - s) + self.t1[i] * s
                self.x[i] += (tgt - self.x[i]) * att * (1.0 - self.wf[i])

    @ti.kernel
    def _from_collider_velocity(self, gv: ti.template(), dt: float):
        for k in range(self.nf):
            i = self.fidx[k]
            self.x[i] = gv[k]
            self.v[i] = (self.x[i] - self.x_old[i]) / dt

    @ti.kernel
    def _to_collider(self, gv: ti.template(), dm: ti.template()):
        """Only free particles go to the collider (pinned ones are never pushed)."""
        for k in range(self.nf):
            i = self.fidx[k]
            gv[k] = self.x[i]
            dm[k] = self.dmf[i]

    @ti.kernel
    def _collide_cached(self, bv: ti.template(), fi: ti.template(), fn: ti.template(),
                        dt: float):  # fmt: skip
        """Push free particles against the face the exact search found for their target this
        frame (closest point on that triangle, its normal), then update velocity. O(1) per
        particle instead of a grid search every substep (T-71)."""
        for k in range(self.nf):
            i = self.fidx[k]
            f = self.bf[i]
            if f >= 0:
                tri = fi[f]
                cp = _closest_on_tri(self.x[i], bv[tri[0]], bv[tri[1]], bv[tri[2]])
                nrm = fn[f]
                s = (self.x[i] - cp).dot(nrm)
                if s < self.dmf[i]:
                    self.x[i] = cp + self.dmf[i] * nrm
            self.v[i] = (self.x[i] - self.x_old[i]) / dt

    @ti.kernel
    def _shift_target(self):
        for i in self.t0:
            self.t0[i] = self.t1[i]

    @ti.kernel
    def _velocity(self, dt: float):
        for i in self.x:
            if self.wf[i] > 0.0:
                self.v[i] = (self.x[i] - self.x_old[i]) / dt

    # ------------------------------------------------------------------ API
    def reset(self, target: np.ndarray) -> None:
        t = np.ascontiguousarray(target, dtype=self.np_fp)
        self.x.from_numpy(t)
        self.t0.from_numpy(t)
        self.t1.from_numpy(t)
        self.v.fill(0.0)
        self._prev_target = np.asarray(target, np.float64).copy()
        self._since_reset = 0.0
        self.resets += 1

    def _advance(self, frame_dt: float, cached: bool) -> None:
        n_sub = int(np.clip(round(frame_dt / self.substep_dt), 2, 4))
        dt = frame_dt / n_sub
        damp = (1.0 - self.damping) ** (dt / DT)  # damping is defined per 1/120 s
        # soft start: after a reset the speed limit ramps up, so parts held only by edges
        # (e.g. a hood with _SIM_WEIGHT 1) settle instead of dropping (PROGRESS T-70)
        ramp = min(1.0, self._since_reset / self.settle_s) if self.settle_s > 0 else 1.0
        vmax = self.settle_speed + (self.max_speed - self.settle_speed) * ramp
        self._since_reset += frame_dt
        for j in range(n_sub):
            s = (j + 1) / n_sub
            self._substep(s, dt, damp, vmax, *self.gravity, self.k_iter, self.attach)
            c = self.collider
            if c is None:
                self._velocity(dt)
            elif cached:
                self._collide_cached(c.bv, c.fi, c.fn, dt)
            else:
                self._to_collider(c.gv, c.dmin)
                c._push(self.nf, *c.origin.tolist())
                self._from_collider_velocity(c.gv, dt)

    # ------------------------------------------------------------------ device path (T-72)
    @ti.kernel
    def _load_target(self, gv: ti.template(), bestf: ti.template(), off: ti.i32, shift: ti.i32):
        for i in self.x:
            if shift:
                self.t0[i] = self.t1[i]
            self.t1[i] = gv[off + i]
            self.bf[i] = bestf[off + i]

    @ti.kernel
    def _reset_from_t1(self):
        for i in self.x:
            self.x[i] = self.t1[i]
            self.t0[i] = self.t1[i]
            self.v[i] = ti.Vector([0.0, 0.0, 0.0])

    @ti.kernel
    def _write(self, dst: ti.template(), off: ti.i32):
        """Positions into a packed (pos, normal) field; normals stay the skinned ones."""
        for i in self.x:
            p = self.x[i]
            q = dst[off + i]
            dst[off + i] = ti.Vector([p[0], p[1], p[2], q[3], q[4], q[5]])

    def step_device(self, collider: TaichiCollider, off: int, packed, packed_off: int,
                    frame_dt: float = 1.0 / 30.0, reset: bool = False) -> None:  # fmt: skip
        """Pipeline path: target = ``collider.gv[off:off+n]`` and nearest faces =
        ``collider.bestf[off:off+n]`` right after the dresser's push (collider body set for
        this frame); result written into ``packed[packed_off:...]``. No host transfer.
        ``reset`` (outfit change, tracking jump) snaps the cloth to the target."""
        first = self._prev_target is None
        self._load_target(collider.gv, collider.bestf, off, 0 if (reset or first) else 1)
        if reset or first:
            self._reset_from_t1()
            self._prev_target = np.zeros(0)  # marks "initialised" for the device path
            self._since_reset = 0.0
            self.resets += 1
        else:
            self._advance(frame_dt, cached=True)
        self._write(packed, packed_off)

    def step(self, target: np.ndarray, frame_dt: float = 1.0 / 30.0,
             best_face: np.ndarray | None = None) -> np.ndarray:  # fmt: skip
        """Advance one frame towards ``target`` (V,3) (skinned + pushed positions, model
        space). The collider's body must already be set for this frame. ``best_face`` (V,)
        = the collider's ``best_faces`` from pushing ``target`` (same face list): substeps
        then push against those faces (fast path) instead of a full search. Returns (V,3)."""
        target = np.asarray(target, np.float64)
        if self._prev_target is None or np.abs(target - self._prev_target).max() > self.teleport_m:
            self.reset(target)
            return target.astype(np.float32)
        if self.collider is not None and self.nf > self.collider.max_gv:
            raise ValueError("collider max_garment_verts too small for this mesh")
        self._shift_target()  # t0 <- previous frame's target, on the device
        self.t1.from_numpy(target.astype(self.np_fp))
        cached = best_face is not None and self.collider is not None
        if cached:
            self.bf.from_numpy(np.ascontiguousarray(best_face, np.int32))
        self._advance(frame_dt, cached)
        self._prev_target = target.copy()
        out = self.x.to_numpy()
        out[self.pinned_idx] = target[self.pinned_idx]  # exact (no fp round trip)
        return out.astype(np.float32)
