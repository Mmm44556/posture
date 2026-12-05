"""Retarget: world landmarks -> rig local rotations relative to rest (SPEC 4.5).

Works in glTF axes (``Landmarks.world_gltf()``, hip-midpoint origin). Walks the hierarchy
from the root keeping, per joint, the world "delta" rotation ``G[j] = W[j] @ W_rest[j].T``
(rest world frame -> current world frame); a joint's own contribution is ``D[j]`` with
``G[j] = D[j] @ G[parent]``, and its local rotation relative to rest is
``q[j] = W_rest[j].T @ G[parent].T @ G[j] @ W_rest[j]`` (same angle as ``D[j]``, so angle
limits are applied to ``D[j]``).

- pelvis: frame (hip line, hip-mid -> shoulder-mid);
- spine_01..03: the remaining chest rotation (frame: torso up, shoulder line) split into
  three equal parts (bend and twist), then swung about spine_01 so that spine_03 reaches the
  position implied by the shoulder points (keeps neck base and clavicles right whichever
  way the real bend is split between pelvis and spine segments, which is unobservable);
- clavicles: shortest arc toward the shoulder point, <= 15 deg;
- upper arm / thigh: shortest arc to the elbow / knee, then a twist about the bone chosen so
  that the single-axis elbow / knee hinge can reach the wrist / ankle exactly (blended out
  when the limb is nearly straight; legs then use the toe direction as twist reference);
- lower arm / calf: hinge angle about the joint's flexion axis, clamped to [0, 150] deg;
- hand / head / foot: full frames from (knuckles, index-pinky), (ears, nose),
  (heel->toe, heel->ankle); neck: shortest arc toward the head-joint position implied by
  the observed head frame (ears, nose); ball: rest.
Bones whose landmarks have visibility < ``vis_threshold`` keep their previous local rotation.
"""

from __future__ import annotations

import numpy as np

from arm.core import quat
from arm.core.landmarks import JOINT_POINTS, N_LANDMARKS, OFFSET_POINTS, Landmarks
from arm.core.rig import Rig

ELBOW_AXIS = np.array([1.0, 0.0, 0.0])  # local flexion axes (from rom_poses.json)
KNEE_AXIS = {
    "calf_l": np.array([-0.994, 0.105, 0.008]),
    "calf_r": np.array([-0.994, -0.105, -0.008]),
}
HINGE_MAX = np.radians(150.0)
CAP_DEG = {"spine_01": 30, "spine_02": 30, "spine_03": 30, "neck_01": 60, "head": 80,
           "clavicle_l": 15, "clavicle_r": 15, "hand_l": 90, "hand_r": 90,
           "foot_l": 60, "foot_r": 60}  # fmt: skip
# hinge-twist weight vs conditioning r of the twist equation (r ~ sin of the angle between
# the parent bone and the target child direction): below R_LO the twist is unreliable
R_LO, R_HI = 0.05, 0.15
_EPS = 1e-9

# landmarks each joint depends on (visibility check)
NEEDS = {
    "pelvis": (11, 12, 23, 24), "spine": (11, 12, 23, 24), "neck_01": (7, 8),
    "head": (0, 7, 8), "clavicle_l": (11,), "clavicle_r": (12,),
    "upperarm_l": (11, 13, 15), "upperarm_r": (12, 14, 16), "lowerarm_l": (13, 15),
    "lowerarm_r": (14, 16), "hand_l": (15, 17, 19), "hand_r": (16, 18, 20),
    "thigh_l": (23, 25, 27), "thigh_r": (24, 26, 28), "calf_l": (25, 27), "calf_r": (26, 28),
    "foot_l": (27, 29, 31), "foot_r": (28, 30, 32),
}  # fmt: skip


def _unit(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), _EPS)


def _frame(primary: np.ndarray, secondary: np.ndarray) -> np.ndarray:
    """(3,3) orthonormal frame, columns (primary, secondary orthogonalised, cross)."""
    e1 = _unit(primary)
    e2 = _unit(secondary - (secondary @ e1) * e1)
    return np.column_stack([e1, e2, np.cross(e1, e2)])


def _arc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return quat.to_matrix(quat.shortest_arc(a, b))


def _axis_rot(axis: np.ndarray, angle: float) -> np.ndarray:
    return quat.to_matrix(quat.from_axis_angle(axis, angle))


def _cap(m: np.ndarray, cap_rad: float | None) -> np.ndarray:
    if cap_rad is None:
        return m
    axis, ang = quat.to_axis_angle(quat.from_matrix(m))
    return m if ang <= cap_rad else _axis_rot(axis, cap_rad)


def _signed_angle(a: np.ndarray, b: np.ndarray, axis: np.ndarray) -> float:
    """Angle rotating a to b about ``axis`` (both projected onto the plane normal to it)."""
    a = a - (a @ axis) * axis
    b = b - (b @ axis) * axis
    return float(np.arctan2(axis @ np.cross(a, b), a @ b))


def _wrap(a: float) -> float:
    return (a + np.pi) % (2 * np.pi) - np.pi


def hinge_twist(
    u: np.ndarray, h: np.ndarray, f0: np.ndarray, t: np.ndarray
) -> tuple[float | None, float]:
    """Twist phi about unit ``u`` so that a hinge axis ``h`` and child direction ``f0`` (both
    rigid with the parent bone) let some rotation about h take f0 onto ``t``: h(phi).t = h.f0.
    Returns (phi, r): the solution with the smallest |phi| giving a flexion angle in
    [0, HINGE_MAX] (the closest approach if none is exact; None if degenerate) and the
    conditioning r of the equation."""
    c = h @ f0
    hp = h - (h @ u) * u
    a, b = hp @ t, np.cross(u, hp) @ t
    rhs = c - (h @ u) * (u @ t)
    r = float(np.hypot(a, b))
    if r < 1e-6:
        return None, r
    base = float(np.arctan2(b, a))
    if abs(rhs) >= r:
        cands = [base if rhs > 0 else base + np.pi]
    else:
        d = float(np.arccos(rhs / r))
        cands = [base + d, base - d]
    best, best_key = None, None
    for phi in cands:
        R = _axis_rot(u, phi)
        hh, ff = R @ h, R @ f0
        theta = _signed_angle(ff, t, _unit(hh))
        ok = -1e-3 <= theta <= HINGE_MAX + 1e-3
        key = (not ok, abs(_wrap(phi)))
        if best_key is None or key < best_key:
            best, best_key = _wrap(phi), key
    return best, r


class Retargeter:
    """Stateful (keeps the previous solution for low-visibility bones) landmark retargeter."""

    def __init__(self, rig: Rig, vis_threshold: float = 0.5):
        self.rig = rig
        self.vis_threshold = vis_threshold
        W = rig.fk()
        self.Pr = W[:, :3, 3].copy()
        self.Rr = W[:, :3, :3].copy()
        self.Lr = np.zeros((N_LANDMARKS, 3))  # rest landmark positions (glTF)
        for i, name in JOINT_POINTS.items():
            self.Lr[i] = self.Pr[rig.idx(name)]
        for i, (_, p) in OFFSET_POINTS.items():
            self.Lr[i] = p
        self.hipmid_rest = self.Lr[[23, 24]].mean(axis=0)
        self.prev_local = np.tile(np.eye(3), (rig.n, 1, 1))
        self._i = {n: rig.idx(n) for n in rig.names}
        # rest angle (about the thigh) from the knee-forward direction to the toe direction
        self.toe_phi0 = {}
        for s, (ank, toe) in (("l", (27, 31)), ("r", (28, 32))):
            th, ca = self._i[f"thigh_{s}"], self._i[f"calf_{s}"]
            u = _unit(self.Pr[ca] - self.Pr[th])
            h = _unit(self.Rr[ca] @ _unit(KNEE_AXIS[f"calf_{s}"]))
            self.toe_phi0[s] = _signed_angle(np.cross(h, u), self.Lr[toe] - self.Lr[ank], u)

    # -------------------------------------------------------------- helpers
    def _visible(self, vis: np.ndarray | None, key: str) -> bool:
        return vis is None or bool(np.all(vis[list(NEEDS[key])] >= self.vis_threshold))

    def _pos(self, G, P, j: int) -> None:
        p = self.rig.parents[j]
        P[j] = P[p] + G[p] @ (self.Pr[j] - self.Pr[p])

    def _set(self, G, P, j: int, D: np.ndarray, cap: float | None = None) -> None:
        p = self.rig.parents[j]
        Gp = np.eye(3) if p < 0 else G[p]
        G[j] = _cap(D, cap) @ Gp

    def _keep_prev(self, G, j: int) -> None:
        self._kept.add(j)
        p = self.rig.parents[j]
        Gp = np.eye(3) if p < 0 else G[p]
        G[j] = Gp @ self.Rr[j] @ self.prev_local[j] @ self.Rr[j].T

    # -------------------------------------------------------------- limbs
    def _limb(self, G, P, T, vis, upper: str, lower: str, child: str, ids, axis, leg: bool):
        iu, il, ic = self._i[upper], self._i[lower], self._i[child]
        a, b, c = ids  # landmark indices: root of limb, middle, end
        self._pos(G, P, iu)
        if not self._visible(vis, upper):
            self._keep_prev(G, iu)
        else:
            Gp = G[self.rig.parents[iu]]
            u_t = _unit(T[b] - T[a])
            D = _arc(Gp @ (self.Pr[il] - self.Pr[iu]), u_t)
            Gt = D @ Gp
            h = _unit(Gt @ self.Rr[il] @ _unit(axis))
            f0 = _unit(Gt @ (self.Pr[ic] - self.Pr[il]))
            t = _unit(T[c] - T[b])
            phi_h, r = hinge_twist(u_t, h, f0, t)
            w = float(np.clip((r - R_LO) / (R_HI - R_LO), 0, 1))
            w = w * w * (3 - 2 * w)
            phi_ref = 0.0
            if leg:  # straight leg: knee forward follows the toe direction
                s = upper[-1]
                toe = T[31] - T[27] if s == "l" else T[32] - T[28]
                phi_ref = _wrap(_signed_angle(np.cross(h, u_t), toe, u_t) - self.toe_phi0[s])
            phi = phi_ref if phi_h is None else phi_ref + w * _wrap(phi_h - phi_ref)
            self._set(G, P, iu, _axis_rot(u_t, phi) @ D)
        self._pos(G, P, il)
        if not self._visible(vis, lower):
            self._keep_prev(G, il)
        else:
            Gp = G[iu]
            h = _unit(Gp @ self.Rr[il] @ _unit(axis))
            f0 = _unit(Gp @ (self.Pr[ic] - self.Pr[il]))
            theta = float(np.clip(_signed_angle(f0, _unit(T[c] - T[b]), h), 0.0, HINGE_MAX))
            self._set(G, P, il, _axis_rot(h, theta))

    def _frame_joint(self, G, P, T, vis, name: str, key: str, idx3, cap: float | None):
        """Full-orientation joint from frame(primary = p1 - p0, secondary = p2 - p0)."""
        j = self._i[name]
        self._pos(G, P, j)
        if not self._visible(vis, key):
            self._keep_prev(G, j)
            return
        (pa, pb), (sa, sb) = idx3
        Fr = _frame(self.Lr[pb] - self.Lr[pa], self.Lr[sb] - self.Lr[sa])
        Ft = _frame(T[pb] - T[pa], T[sb] - T[sa])
        Gp = G[self.rig.parents[j]]
        self._set(G, P, j, Ft @ Fr.T @ Gp.T, cap)

    # -------------------------------------------------------------- main
    def solve(
        self, landmarks: Landmarks | np.ndarray, visibility: np.ndarray | None = None
    ) -> np.ndarray:
        """Landmarks (or (33,3) glTF positions) -> (J,4) local rotations [w,x,y,z]."""
        if isinstance(landmarks, Landmarks):
            T = landmarks.world_gltf()
            vis = landmarks.visibility if visibility is None else visibility
        else:
            T, vis = np.asarray(landmarks, dtype=np.float64), visibility
        if not np.all(np.isfinite(T)):
            T = np.where(np.isfinite(T), T, self.Lr - self.hipmid_rest)
        n, i = self.rig.n, self._i
        self._kept: set[int] = set()
        G = np.tile(np.eye(3), (n, 1, 1))
        P = np.zeros((n, 3))
        cap = {k: np.radians(v) for k, v in CAP_DEG.items()}
        mid = lambda X, a, b: 0.5 * (X[a] + X[b])  # noqa: E731

        # pelvis (root): hip line + torso up; placed so the posed hip midpoint is the origin
        jp = i["pelvis"]
        if self._visible(vis, "pelvis"):
            Fr = _frame(self.Lr[23] - self.Lr[24], mid(self.Lr, 11, 12) - mid(self.Lr, 23, 24))
            Ft = _frame(T[23] - T[24], mid(T, 11, 12) - mid(T, 23, 24))
            G[jp] = Ft @ Fr.T
        else:
            self._keep_prev(G, jp)
        P[jp] = -G[jp] @ (self.hipmid_rest - self.Pr[jp])

        # spine: remaining chest rotation split in three (bend and twist), then the chain is
        # swung about spine_01 so spine_03 lands where the shoulders + chest frame put it
        names = ("spine_01", "spine_02", "spine_03")
        j1, j2, j3 = (i[nm] for nm in names)
        if self._visible(vis, "spine"):
            Fr = _frame(mid(self.Lr, 11, 12) - mid(self.Lr, 23, 24), self.Lr[11] - self.Lr[12])
            Ft = _frame(mid(T, 11, 12) - mid(T, 23, 24), T[11] - T[12])
            Gc = Ft @ Fr.T  # chest (spine_03) world delta
            axis, ang = quat.to_axis_angle(quat.from_matrix(Gc @ G[jp].T))
            third = _axis_rot(axis, ang / 3)
            self._pos(G, P, j1)
            g1 = third @ G[jp]
            g2 = third @ g1
            p3 = P[j1] + g1 @ (self.Pr[j2] - self.Pr[j1]) + g2 @ (self.Pr[j3] - self.Pr[j2])
            p3_t = mid(T, 11, 12) - Gc @ (mid(self.Lr, 11, 12) - self.Pr[j3])
            S = _arc(p3 - P[j1], p3_t - P[j1])
            self._set(G, P, j1, S @ third, cap["spine_01"])
            self._pos(G, P, j2)
            self._set(G, P, j2, S @ g2 @ G[j1].T, cap["spine_02"])
            self._pos(G, P, j3)
            self._set(G, P, j3, Gc @ G[j2].T, cap["spine_03"])
        else:
            for nm in names:
                self._pos(G, P, i[nm])
                self._keep_prev(G, i[nm])

        for side, lm_sh in (("l", 11), ("r", 12)):  # clavicles
            j = i[f"clavicle_{side}"]
            self._pos(G, P, j)
            if self._visible(vis, f"clavicle_{side}"):
                Gp = G[self.rig.parents[j]]
                r = Gp @ (self.Pr[i[f"upperarm_{side}"]] - self.Pr[j])
                self._set(G, P, j, _arc(r, T[lm_sh] - P[j]), cap[f"clavicle_{side}"])
            else:
                self._keep_prev(G, j)

        jn = i["neck_01"]  # neck: toward where the observed head frame puts the head joint
        self._pos(G, P, jn)
        if self._visible(vis, "neck_01") and self._visible(vis, "head"):
            Fr = _frame(self.Lr[7] - self.Lr[8], self.Lr[0] - self.Lr[8])
            Ft = _frame(T[7] - T[8], T[0] - T[8])
            head_t = mid(T, 7, 8) - Ft @ Fr.T @ (mid(self.Lr, 7, 8) - self.Pr[i["head"]])
            r = G[self.rig.parents[jn]] @ (self.Pr[i["head"]] - self.Pr[jn])
            self._set(G, P, jn, _arc(r, head_t - P[jn]), cap["neck_01"])
        elif self._visible(vis, "neck_01"):
            r = G[self.rig.parents[jn]] @ (mid(self.Lr, 7, 8) - self.Pr[jn])
            self._set(G, P, jn, _arc(r, mid(T, 7, 8) - P[jn]), cap["neck_01"])
        else:
            self._keep_prev(G, jn)
        # head: side = ear_l - ear_r, secondary = nose - ear_r (forward-ish)
        self._frame_joint(G, P, T, vis, "head", "head", ((8, 7), (8, 0)), cap["head"])

        for s, (a, b, c) in (("l", (11, 13, 15)), ("r", (12, 14, 16))):
            self._limb(G, P, T, vis, f"upperarm_{s}", f"lowerarm_{s}", f"hand_{s}", (a, b, c),
                       ELBOW_AXIS, leg=False)  # fmt: skip
            w, pk, ix = (15, 17, 19) if s == "l" else (16, 18, 20)
            # hand: primary wrist -> index knuckle, secondary pinky -> index
            self._frame_joint(G, P, T, vis, f"hand_{s}", f"hand_{s}", ((w, ix), (pk, ix)),
                              cap[f"hand_{s}"])  # fmt: skip
        for s, (a, b, c) in (("l", (23, 25, 27)), ("r", (24, 26, 28))):
            self._limb(G, P, T, vis, f"thigh_{s}", f"calf_{s}", f"foot_{s}", (a, b, c),
                       KNEE_AXIS[f"calf_{s}"], leg=True)  # fmt: skip
            hl, an, toe = (29, 27, 31) if s == "l" else (30, 28, 32)
            self._frame_joint(G, P, T, vis, f"foot_{s}", f"foot_{s}", ((hl, toe), (hl, an)),
                              cap[f"foot_{s}"])  # fmt: skip
            jb = i[f"ball_{s}"]
            self._pos(G, P, jb)
            G[jb] = G[self.rig.parents[jb]]

        # local rotations relative to rest
        local = np.empty((n, 3, 3))
        for j in range(n):
            p = self.rig.parents[j]
            Gp = np.eye(3) if p < 0 else G[p]
            local[j] = self.Rr[j].T @ Gp.T @ G[j] @ self.Rr[j]
        for j in self._kept:  # exact copy (no round-off drift over long occlusions)
            local[j] = self.prev_local[j]
        self.prev_local = local
        q = quat.from_matrix(local)
        return np.where(np.isfinite(q), q, quat.IDENTITY)
