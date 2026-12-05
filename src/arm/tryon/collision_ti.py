"""Collision push, Taichi implementation (T-21.b). Same algorithm as ``collision.push_out``.

Posed body triangles are inserted into a spatial hash grid (cell ``cell`` metres, by AABB).
Each garment vertex scans the 3x3x3 cells around it; the result is exact once the best
distance is <= ``cell``, otherwise it rescans a (2R+1)^3 block (R = ``rings``). Vertices with
no body triangle within ``rings * cell`` (= collision.MAX_DIST) are left untouched, exactly
like the numpy reference.
Ties (|d - d_min| <= TIE_EPS) resolve to the smallest face index, as in ``MeshProximity``.

Backend: ``ti.metal`` (f32) by default; ARM_TI_ARCH=cpu [ARM_TI_FP=f64] for CI / parity tests.
"""

import os

import numpy as np
import taichi as ti

from arm.tryon.geometry import TIE_EPS

_TI_READY: tuple[str, str] | None = None


def ensure_taichi(arch: str | None = None, fp: str | None = None) -> tuple[str, str]:
    """Initialise Taichi once. Returns (arch, fp).

    arch: 'metal' | 'cpu' (default env ARM_TI_ARCH or 'metal');
    fp: 'f32' | 'f64' (default env ARM_TI_FP or 'f32'; Metal supports f32 only).
    """
    global _TI_READY
    if _TI_READY is not None:
        return _TI_READY
    name = arch or os.environ.get("ARM_TI_ARCH", "metal")
    prec = fp or os.environ.get("ARM_TI_FP", "f32")
    if name == "metal" and prec == "f64":
        raise ValueError("Metal backend has no float64")
    backend = {"metal": ti.metal, "cpu": ti.cpu}[name]
    ti.init(
        arch=backend,
        default_fp=ti.f64 if prec == "f64" else ti.f32,
        log_level=ti.WARN,
        offline_cache=True,
    )
    _TI_READY = (name, prec)
    return _TI_READY


@ti.func
def _hash(c: ti.math.ivec3, mask: ti.i32) -> ti.i32:
    return ((c[0] * 73856093) ^ (c[1] * 19349663) ^ (c[2] * 83492791)) & mask


@ti.func
def _closest_on_tri(p, a, b, c):
    """Ericson 5.1.5; returns the closest point on triangle abc to p."""
    ab = b - a
    ac = c - a
    ap = p - a
    d1 = ab.dot(ap)
    d2 = ac.dot(ap)
    res = a
    done = False
    if d1 <= 0 and d2 <= 0:
        done = True
    bp = p - b
    d3 = ab.dot(bp)
    d4 = ac.dot(bp)
    if not done and d3 >= 0 and d4 <= d3:
        res = b
        done = True
    vc = d1 * d4 - d3 * d2
    if not done and vc <= 0 and d1 >= 0 and d3 <= 0:
        res = a + d1 / (d1 - d3) * ab
        done = True
    cp = p - c
    d5 = ab.dot(cp)
    d6 = ac.dot(cp)
    if not done and d6 >= 0 and d5 <= d6:
        res = c
        done = True
    vb = d5 * d2 - d1 * d6
    if not done and vb <= 0 and d2 >= 0 and d6 <= 0:
        res = a + d2 / (d2 - d6) * ac
        done = True
    va = d3 * d6 - d5 * d4
    if not done and va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        res = b + (d4 - d3) / ((d4 - d3) + (d5 - d6)) * (c - b)
        done = True
    if not done:
        denom = 1.0 / (va + vb + vc)
        res = a + ab * (vb * denom) + ac * (vc * denom)
    return res


@ti.data_oriented
class TaichiCollider:
    """Reusable collider for one body face subset.

    body_faces: (F,3) int faces of the full body mesh; allowed_faces: optional subset indices.
    """

    def __init__(
        self,
        body_faces: np.ndarray,
        n_body_verts: int,
        allowed_faces: np.ndarray | None = None,
        max_garment_verts: int = 65536,
        cell: float = 0.02,
        rings: int = 3,
        iters: int = 4,
        table_bits: int = 18,
        max_entries: int = 4_000_000,
    ):
        _, prec = ensure_taichi()
        fp = ti.f64 if prec == "f64" else ti.f32
        self.np_fp = np.float64 if prec == "f64" else np.float32
        faces = body_faces if allowed_faces is None else body_faces[np.asarray(allowed_faces)]
        self.n_faces = len(faces)
        self.cell = float(cell)
        self.rings = int(rings)
        self.iters = int(iters)
        self.table = 1 << table_bits
        self.block = 256
        self.n_blocks = self.table // self.block
        self.max_entries = max_entries
        self.max_gv = max_garment_verts

        self.bv = ti.Vector.field(3, fp, shape=n_body_verts)
        self.fi = ti.Vector.field(3, ti.i32, shape=self.n_faces)
        self.fn = ti.Vector.field(3, fp, shape=self.n_faces)
        self.count = ti.field(ti.i32, shape=self.table)
        self.start = ti.field(ti.i32, shape=self.table)
        self.fill = ti.field(ti.i32, shape=self.table)
        self.bsum = ti.field(ti.i32, shape=self.n_blocks)
        self.entries = ti.field(ti.i32, shape=max_entries)
        self.total = ti.field(ti.i32, shape=())
        self.gv = ti.Vector.field(3, fp, shape=max_garment_verts)
        self.dmin = ti.field(fp, shape=max_garment_verts)
        self.bestf = ti.field(ti.i32, shape=max_garment_verts)  # nearest face of the last push
        self.fi.from_numpy(faces.astype(np.int32))
        self.origin = np.zeros(3)

    # ------------------------------------------------------------------ grid build

    @ti.kernel
    def _normals_and_count(self, ox: float, oy: float, oz: float, inv: float):
        origin = ti.math.vec3(ox, oy, oz)
        mask = self.table - 1
        for i in self.count:
            self.count[i] = 0
            self.fill[i] = 0
        self.total[None] = 0
        for f in self.fi:
            a = self.bv[self.fi[f][0]]
            b = self.bv[self.fi[f][1]]
            c = self.bv[self.fi[f][2]]
            n = (b - a).cross(c - a)
            self.fn[f] = n / ti.max(n.norm(), 1e-20)
            lo = ti.floor((ti.min(a, b, c) - origin) * inv, ti.i32)
            hi = ti.floor((ti.max(a, b, c) - origin) * inv, ti.i32)
            for i, j, k in ti.ndrange((lo[0], hi[0] + 1), (lo[1], hi[1] + 1), (lo[2], hi[2] + 1)):
                ti.atomic_add(self.count[_hash(ti.math.ivec3(i, j, k), mask)], 1)
                ti.atomic_add(self.total[None], 1)

    @ti.kernel
    def _block_sums(self):
        for b in range(self.n_blocks):
            s = 0
            for i in range(self.block):
                s += self.count[b * self.block + i]
            self.bsum[b] = s

    @ti.kernel
    def _scan_blocks(self):
        ti.loop_config(serialize=True)
        run = 0
        for b in range(self.n_blocks):
            v = self.bsum[b]
            self.bsum[b] = run
            run += v

    @ti.kernel
    def _local_scan(self):
        for b in range(self.n_blocks):
            run = self.bsum[b]
            for i in range(self.block):
                idx = b * self.block + i
                self.start[idx] = run
                run += self.count[idx]

    @ti.kernel
    def _fill(self, ox: float, oy: float, oz: float, inv: float):
        origin = ti.math.vec3(ox, oy, oz)
        mask = self.table - 1
        for f in self.fi:
            a = self.bv[self.fi[f][0]]
            b = self.bv[self.fi[f][1]]
            c = self.bv[self.fi[f][2]]
            lo = ti.floor((ti.min(a, b, c) - origin) * inv, ti.i32)
            hi = ti.floor((ti.max(a, b, c) - origin) * inv, ti.i32)
            for i, j, k in ti.ndrange((lo[0], hi[0] + 1), (lo[1], hi[1] + 1), (lo[2], hi[2] + 1)):
                h = _hash(ti.math.ivec3(i, j, k), mask)
                slot = self.start[h] + ti.atomic_add(self.fill[h], 1)
                if slot < self.max_entries:  # overflow is reported by rebuild(check=True)
                    self.entries[slot] = f

    def set_body(self, body_verts: np.ndarray) -> None:
        """Upload posed body vertices (Vb,3) and rebuild the grid. Call once per frame."""
        v = np.ascontiguousarray(body_verts, dtype=self.np_fp)
        self.bv.from_numpy(v)
        self.rebuild(v.min(axis=0) - 1.0)  # any fixed shift; keeps cell indices positive

    def rebuild(self, origin, check: bool = True) -> None:
        """Rebuild the grid from the body vertices already in ``bv`` (e.g. skinned on the
        device). Results do not depend on ``origin`` (exact search). ``check`` reads the entry
        count back (a host sync) and raises on overflow; without it, overflowing entries are
        dropped inside the kernel and the next checked rebuild reports it."""
        self.origin = np.asarray(origin, np.float64)
        args = (*self.origin.tolist(), 1.0 / self.cell)
        self._normals_and_count(*args)
        self._block_sums()
        self._scan_blocks()
        self._local_scan()
        self._fill(*args)
        if check:
            total = int(self.total[None])
            if total > self.max_entries:
                raise RuntimeError(f"grid needs {total} entries > max_entries={self.max_entries}")

    # ------------------------------------------------------------------ push

    @ti.func
    def _scan(self, v, ci, ring: ti.i32, best_d, best_f, best_p):
        mask = self.table - 1
        for di, dj, dk in ti.ndrange((-ring, ring + 1), (-ring, ring + 1), (-ring, ring + 1)):
            h = _hash(ci + ti.math.ivec3(di, dj, dk), mask)
            for e in range(self.start[h], self.start[h] + self.count[h]):
                f = self.entries[e]
                a = self.bv[self.fi[f][0]]
                b = self.bv[self.fi[f][1]]
                c = self.bv[self.fi[f][2]]
                p = _closest_on_tri(v, a, b, c)
                d = (p - v).norm()
                if d < best_d - TIE_EPS or (ti.abs(d - best_d) <= TIE_EPS and f < best_f):
                    best_d = d
                    best_f = f
                    best_p = p
        return best_d, best_f, best_p

    @ti.kernel
    def _push(self, n: ti.i32, ox: float, oy: float, oz: float):
        origin = ti.math.vec3(ox, oy, oz)
        inv = 1.0 / self.cell
        for i in range(n):
            v = self.gv[i]
            dmin = self.dmin[i]
            last_f = -1
            for _ in range(self.iters):
                ci = ti.floor((v - origin) * inv, ti.i32)
                best_d = 1e9
                best_f = 2147483647
                best_p = v
                best_d, best_f, best_p = self._scan(v, ci, 1, best_d, best_f, best_p)
                if best_d > self.cell:
                    best_d, best_f, best_p = self._scan(v, ci, self.rings, best_d, best_f, best_p)
                if best_f == 2147483647 or best_d > self.rings * self.cell:
                    break  # nothing provably nearest within the search radius: leave as is
                last_f = best_f
                nrm = self.fn[best_f]
                s = (v - best_p).dot(nrm)
                if s < dmin:
                    v = best_p + dmin * nrm
                else:
                    break
            self.gv[i] = v
            self.bestf[i] = last_f

    def best_faces(self, n: int) -> np.ndarray:
        """(n,) int32 nearest face (index in this collider's face list, -1 = none within
        MAX_DIST) found by the last ``push`` / ``_push``, per garment vertex."""
        return self.bestf.to_numpy()[:n]

    def push(self, garment_verts: np.ndarray, d_min: np.ndarray) -> np.ndarray:
        """Push posed garment vertices (V,3) out of the current body. Returns (V,3) float32."""
        n = len(garment_verts)
        if n > self.max_gv:
            raise ValueError(f"{n} garment vertices > max_garment_verts={self.max_gv}")
        buf = np.zeros((self.max_gv, 3), self.np_fp)
        buf[:n] = garment_verts
        dm = np.zeros(self.max_gv, self.np_fp)
        dm[:n] = d_min
        self.gv.from_numpy(buf)
        self.dmin.from_numpy(dm)
        self._push(n, *self.origin.tolist())
        return self.gv.to_numpy()[:n].astype(np.float32)
