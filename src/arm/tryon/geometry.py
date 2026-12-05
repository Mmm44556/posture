"""Mesh geometry helpers (numpy/scipy, vectorised): closest point on a triangle mesh, normals.

Used for preprocessing (binding, T-20) and for measurement in tests. Not for the per-frame
hot path except ``vertex_normals`` / ``barycentric_eval`` which are fully vectorised.
"""

from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree


def face_normals(verts: np.ndarray, faces: np.ndarray, normalize: bool = True) -> np.ndarray:
    """(F,3) face normals (right-hand rule over faces' vertex order)."""
    a, b, c = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    n = np.cross(b - a, c - a)
    if normalize:
        n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    return n


def vertex_normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """(V,3) area-weighted vertex normals."""
    fn = face_normals(verts, faces, normalize=False)
    vn = np.zeros_like(verts, dtype=np.float64)
    for k in range(3):
        np.add.at(vn, faces[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-20)


def weld_map(verts: np.ndarray, tol: float = 1e-7) -> np.ndarray:
    """(V,) index of a representative vertex for each vertex (merges coincident positions)."""
    tree = cKDTree(verts)
    pairs = tree.query_pairs(tol, output_type="ndarray")
    rep = np.arange(len(verts))
    # union-find with path halving
    for a, b in pairs:
        ra, rb = a, b
        while rep[ra] != ra:
            rep[ra] = rep[rep[ra]]
            ra = rep[ra]
        while rep[rb] != rb:
            rep[rb] = rep[rep[rb]]
            rb = rep[rb]
        if ra != rb:
            rep[max(ra, rb)] = min(ra, rb)
    for i in range(len(rep)):
        r = i
        while rep[r] != r:
            r = rep[r]
        rep[i] = r
    return rep


def welded_vertex_normals(verts: np.ndarray, faces: np.ndarray, rep: np.ndarray) -> np.ndarray:
    """Vertex normals computed on the welded mesh (smooth across UV seams)."""
    return vertex_normals(verts, rep[faces])[rep]


def closest_point_on_triangles(
    p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Closest point on triangle (a,b,c) to p, all (N,3). Returns (point (N,3), bary (N,3)).

    Ericson, Real-Time Collision Detection, 5.1.5 (vectorised).
    """
    ab, ac, ap = b - a, c - a, p - a
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2

    n = len(p)
    bary = np.zeros((n, 3))
    done = np.zeros(n, bool)

    def assign(mask, u, v, w):
        m = mask & ~done
        bary[m, 0], bary[m, 1], bary[m, 2] = u[m], v[m], w[m]
        done[m] = True

    one, zero = np.ones(n), np.zeros(n)
    with np.errstate(divide="ignore", invalid="ignore"):
        assign((d1 <= 0) & (d2 <= 0), one, zero, zero)  # vertex a
        assign((d3 >= 0) & (d4 <= d3), zero, one, zero)  # vertex b
        t = d1 / (d1 - d3)
        assign((vc <= 0) & (d1 >= 0) & (d3 <= 0), 1 - t, t, zero)  # edge ab
        assign((d6 >= 0) & (d5 <= d6), zero, zero, one)  # vertex c
        t = d2 / (d2 - d6)
        assign((vb <= 0) & (d2 >= 0) & (d6 <= 0), 1 - t, zero, t)  # edge ac
        t = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        assign((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), zero, 1 - t, t)  # edge bc
        denom = 1.0 / (va + vb + vc)
        v = vb * denom
        w = vc * denom
        assign(np.ones(n, bool), 1 - v - w, v, w)  # interior
    bary = np.nan_to_num(bary)
    point = bary[:, :1] * a + bary[:, 1:2] * b + bary[:, 2:] * c
    return point, bary


TIE_EPS = 1e-6  # metres: closer candidates within this are ties -> smallest face index


class MeshProximity:
    """Exact closest-point queries on a fixed triangle mesh.

    Every triangle is covered by a barycentric lattice of sample points (spacing ``spacing``),
    indexed by a KD-tree. Any point of a triangle lies within ``cover`` (= longest sub-edge
    / sqrt(3)) of one of its samples, so once ``best <= kth_sample_dist - cover`` no
    unvisited triangle can be closer: the result is exact, not approximate.
    """

    def __init__(self, verts: np.ndarray, faces: np.ndarray, spacing: float = 0.01):
        self.verts = np.asarray(verts, dtype=np.float64)
        self.faces = np.asarray(faces, dtype=np.int64)
        tri = self.verts[self.faces]  # (F,3,3)
        edges = np.linalg.norm(tri[:, [1, 2, 0]] - tri, axis=2)  # (F,3)
        longest = edges.max(axis=1)
        nsub = np.maximum(1, np.ceil(longest / spacing)).astype(np.int64)
        self.cover = float((longest / nsub).max() / np.sqrt(3.0)) + 1e-12
        samples, owner = [], []
        for n in np.unique(nsub):
            fidx = np.nonzero(nsub == n)[0]
            i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
            keep = (i + j) <= n
            bary = np.stack([n - i[keep] - j[keep], i[keep], j[keep]], axis=1) / n  # (S,3)
            pts = np.einsum("sk,fkc->fsc", bary, tri[fidx])  # (Fn,S,3)
            samples.append(pts.reshape(-1, 3))
            owner.append(np.repeat(fidx, len(bary)))
        self.samples = np.concatenate(samples)
        self.owner = np.concatenate(owner)
        self.tree = cKDTree(self.samples)

    def _eval(self, pts, r_idx, f_flat, best_d, best_f, best_p, best_b, rows_map):
        """Evaluate (row, face) candidate pairs and keep the per-row minimum."""
        if len(r_idx) == 0:
            return
        tri = self.verts[self.faces[f_flat]]
        q = pts[rows_map[r_idx]]
        cp, bary = closest_point_on_triangles(q, tri[:, 0], tri[:, 1], tri[:, 2])
        d = np.linalg.norm(cp - q, axis=1)
        # per-row minimum, then the smallest face index among near-ties (|d - min| <= TIE_EPS)
        rowmin = np.full(r_idx.max() + 1, np.inf)
        np.minimum.at(rowmin, r_idx, d)
        tie = d <= rowmin[r_idx] + TIE_EPS
        cand = np.nonzero(tie)[0]
        order = cand[np.lexsort((f_flat[cand], r_idx[cand]))]
        first = np.ones(len(order), bool)
        first[1:] = r_idx[order][1:] != r_idx[order][:-1]
        pick = order[first]
        tgt = rows_map[r_idx[pick]]
        dn, fnew = d[pick], f_flat[pick]
        better = (dn < best_d[tgt] - TIE_EPS) | (
            (np.abs(dn - best_d[tgt]) <= TIE_EPS) & (fnew < best_f[tgt])
        )
        sel = tgt[better]
        best_d[sel] = dn[better]
        best_f[sel] = fnew[better]
        best_p[sel] = cp[pick][better]
        best_b[sel] = bary[pick][better]

    @staticmethod
    def _unique_pairs(rows: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        key = np.unique(rows.astype(np.int64) * (1 << 32) + faces.astype(np.int64))
        return key >> 32, key & ((1 << 32) - 1)

    def query(self, points: np.ndarray, k: int = 16) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Returns (closest (N,3), distance (N,), face index (N,)) and stores barycentrics in
        ``self.last_bary`` (N,3).

        Stage 1: faces of the k nearest samples give an upper bound ``best``.
        Stage 2 (rows not yet proven): every face with a sample within ``best + cover``.
        """
        pts = np.asarray(points, dtype=np.float64)
        n = len(pts)
        best_d = np.full(n, np.inf)
        best_f = np.zeros(n, np.int64)
        best_p = np.zeros((n, 3))
        best_b = np.zeros((n, 3))
        kk = min(k, len(self.samples))
        sd, si = self.tree.query(pts, k=kk)
        sd = sd.reshape(n, kk)
        rows, faces = self._unique_pairs(np.repeat(np.arange(n), kk), self.owner[si.ravel()])
        ident = np.arange(n)
        self._eval(pts, rows, faces, best_d, best_f, best_p, best_b, ident)
        todo = np.nonzero(best_d > sd[:, -1] - self.cover)[0]
        if todo.size:
            balls = self.tree.query_ball_point(pts[todo], best_d[todo] + self.cover)
            lens = np.fromiter((len(b) for b in balls), np.int64, len(balls))
            flat = np.fromiter((i for b in balls for i in b), np.int64, int(lens.sum()))
            rows, faces = self._unique_pairs(
                np.repeat(np.arange(len(todo)), lens), self.owner[flat]
            )
            self._eval(pts, rows, faces, best_d, best_f, best_p, best_b, todo)
        self.last_bary = best_b
        return best_p, best_d, best_f


def barycentric_eval(
    values: np.ndarray, faces: np.ndarray, face_idx: np.ndarray, bary: np.ndarray
) -> np.ndarray:
    """Interpolate per-vertex ``values`` (V,C) at (face, barycentric) samples -> (N,C)."""
    tri = faces[face_idx]  # (N,3)
    return np.einsum("nk,nkc->nc", bary, values[tri])
