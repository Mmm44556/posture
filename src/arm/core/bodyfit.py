"""Body fit for the Unity front end (D-26): the person's segment lengths and silhouette widths.

The character in Unity has fixed proportions, so the user's own clothes show around it where
the user is broader, longer or shorter. This module estimates, per person and robustly over
time (median of a sliding window of accepted frames):

- **lengths** (``SEGMENTS``) from the world landmarks (3D, metres, so foreshortening does not
  matter): half shoulder width, upper arm, forearm, half hip width, thigh, shin, torso
  (hip midpoint -> shoulder midpoint). Left and right are averaged.
  They are rescaled to the rig: ``target = person / k`` with ``k = ref_person / ref_rig`` and
  ``ref = torso + thigh + shin``. Placement fixes the size of the body through the rig
  (monocular scale ambiguity), so only proportions are meaningful; each ratio
  ``target / rig`` is clamped to ``LENGTH_RANGE``.
- **widths** (``WIDTHS``) from the person mask (1 - background probability): the run of
  person pixels through a point, perpendicular to the torso or limb axis in the image,
  converted to metres at the placement depth (``width_px * depth / fx``). The placement uses
  the fitted rig, so these are already at the rig's scale. Torso widths count only when both
  arms are clear of the run (otherwise the run would end on the arm); limb widths only when
  the run is shorter than ``LIMB_MAX_RATIO`` x the segment (otherwise the limb touches the
  body or the other leg). Only frames facing the camera are used.

Widths include the person's real clothes on purpose: the goal is that the virtual garment
covers them. ``fit_rig`` gives the placement rig the person's proportions.
All image work is in the UNMIRRORED camera image.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from arm.core.landmarks import LandmarkModel, Landmarks
from arm.core.rig import Rig

SEGMENTS = ("shoulder", "upper_arm", "forearm", "hip", "thigh", "shin", "torso")
WIDTHS = ("chest", "waist", "hips", "upper_arm", "forearm", "thigh", "calf")
REF = ("torso", "thigh", "shin")
LENGTH_RANGE = (0.8, 1.25)  # allowed target / rig ratio per segment
WIDTH_RANGE = (0.03, 0.8)  # plausible widths (m)
LIMB_MAX_RATIO = 0.5  # limb run / segment length above which the limb touches something
TORSO_ROWS = {"chest": 0.3, "waist": 0.65, "hips": 1.0}  # fraction shoulder-mid -> hip-mid
_LIMBS = {  # name: ((left a, b), (right a, b)) landmark ids
    "upper_arm": ((11, 13), (12, 14)),
    "forearm": ((13, 15), (14, 16)),
    "thigh": ((23, 25), (24, 26)),
    "shin": ((25, 27), (26, 28)),
}
_WIDTH_LIMB = {"upper_arm": "upper_arm", "forearm": "forearm", "thigh": "thigh", "calf": "shin"}
_ARM_POINTS = (13, 14, 15, 16)
# MediaPipe's points are not the rig's joint centres (its shoulders sit inside the joints, its
# wrists beyond them, ...), so its proportions of OUR body differ from the rig's. Measured
# ratio (MediaPipe on renders of the rig body / rig joints, both normalised by REF): "full" =
# median over the 600-frame bench video (rest / raise_r / raise_l renders); "lite" / "heavy"
# = median of fixtures/rendered rest, raise_l, raise_r. Person lengths are divided by it.
MP_BIAS = {
    "full": {"shoulder": 0.881, "upper_arm": 0.904, "forearm": 1.117, "hip": 0.931,
             "thigh": 1.050, "shin": 0.926, "torso": 1.023},
    "lite": {"shoulder": 0.851, "upper_arm": 0.945, "forearm": 1.053, "hip": 0.849,
             "thigh": 0.985, "shin": 0.959, "torso": 1.044},
    "heavy": {"shoulder": 0.890, "upper_arm": 0.978, "forearm": 1.020, "hip": 0.773,
              "thigh": 0.931, "shin": 0.993, "torso": 1.056},
}  # fmt: skip


def segment_lengths(p: np.ndarray, vis: np.ndarray | None = None, min_vis: float = 0.7) -> dict:
    """{segment: metres} from (33,3) points; a segment is left out when its landmarks are not
    visible (``vis``). Paired limbs use the mean of the visible sides."""

    def ok(*ids: int) -> bool:
        return vis is None or bool(np.all(vis[list(ids)] >= min_vis))

    d = lambda a, b: float(np.linalg.norm(p[a] - p[b]))  # noqa: E731
    out: dict[str, float] = {}
    if ok(11, 12):
        out["shoulder"] = 0.5 * d(11, 12)
    if ok(23, 24):
        out["hip"] = 0.5 * d(23, 24)
    if ok(11, 12, 23, 24):
        out["torso"] = float(np.linalg.norm(0.5 * (p[11] + p[12]) - 0.5 * (p[23] + p[24])))
    for name, sides in _LIMBS.items():
        v = [d(a, b) for a, b in sides if ok(a, b)]
        if v:
            out[name] = float(np.mean(v))
    return out


def rig_lengths(rig: Rig) -> dict:
    """Segment lengths of the rig at rest (landmarks 11-28 sit on its joints)."""
    return segment_lengths(LandmarkModel(rig).positions())


def scaled_lengths(person: dict, rig_len: dict, bias: dict | None = None) -> dict:
    """Person lengths rescaled to the rig (same ``REF`` sum), each ratio clamped. ``bias``
    (``MP_BIAS[model]``) first removes MediaPipe's own proportions."""
    if bias:
        person = {s: v / bias.get(s, 1.0) for s, v in person.items()}
    k = sum(person[s] for s in REF) / sum(rig_len[s] for s in REF)
    lo, hi = LENGTH_RANGE
    return {s: float(np.clip(person[s] / k, lo * rig_len[s], hi * rig_len[s])) for s in person}


def fit_rig(rig: Rig, target: dict) -> Rig:
    """The rig with the target segment lengths (rest pose; rotations unchanged).

    Shoulders and hips move sideways (x) to the target half widths; arm, leg and spine
    offsets are scaled along themselves. The pelvis stays where it is, so a placement of the
    fitted rig puts its pelvis where the person's is."""
    P = rig.joint_positions()
    cur = rig_lengths(rig)
    ratio = {s: target.get(s, cur[s]) / cur[s] for s in cur}
    scale_of = {}  # joint -> factor on its offset from the parent
    for side in "lr":
        scale_of[f"lowerarm_{side}"] = ratio["upper_arm"]
        scale_of[f"hand_{side}"] = ratio["forearm"]
        scale_of[f"calf_{side}"] = ratio["thigh"]
        scale_of[f"foot_{side}"] = ratio["shin"]
    for name in ("spine_01", "spine_02", "spine_03", "clavicle_l", "clavicle_r"):
        scale_of[name] = ratio["torso"]
    new = P.copy()
    for j in rig.order:
        p = int(rig.parents[j])
        if p == -1:
            continue
        name = rig.names[j]
        new[j] = new[p] + (P[j] - P[p]) * scale_of.get(name, 1.0)
        if name.startswith("upperarm_"):
            new[j, 0] = P[j, 0] * ratio["shoulder"]
        elif name.startswith("thigh_"):
            new[j, 0] = P[j, 0] * ratio["hip"]
    return rig.with_rest_positions(new)


def fitted_model(fitted: Rig, base: Rig) -> LandmarkModel:
    """Landmark model of a fitted rig. The face, finger, heel and toe points keep their
    local offsets from the base rig (``LandmarkModel`` derives them from fixed rest-pose world
    positions of the base body, which are wrong once the joints moved)."""
    m = LandmarkModel(fitted)
    m.local = LandmarkModel(base).local.copy()
    return m


# --------------------------------------------------------------------------- widths


def run_extent(
    mask: np.ndarray, p: np.ndarray, d: np.ndarray, max_px: float
) -> tuple[float, float] | None:
    """Distances (px) from ``p`` (x, y) along ``+d`` and ``-d`` to the first pixel where
    ``mask < 0.5``; None if ``p`` is outside the mask or a run reaches ``max_px``."""
    h, w = mask.shape
    steps = np.arange(0.0, max_px, 1.0)
    out = []
    for s in (1.0, -1.0):
        q = p[None] + s * steps[:, None] * d[None]
        x = np.clip(np.round(q[:, 0]).astype(np.int64), 0, w - 1)
        y = np.clip(np.round(q[:, 1]).astype(np.int64), 0, h - 1)
        inside = mask[y, x] >= 0.5
        if not inside[0]:
            return None
        off = np.flatnonzero(~inside)
        if len(off) == 0:
            return None
        out.append(float(steps[off[0]]) - 0.5)
    return out[0], out[1]


def silhouette_widths(mask: np.ndarray, lm: Landmarks, depth_m: float, fx: float,
                      min_vis: float = 0.7) -> dict:  # fmt: skip
    """{width name: metres} measured on ``mask`` (h,w person probability; ``fx`` in mask
    pixels) at ``depth_m``. Unreliable runs are left out (see module docstring)."""
    h, w = mask.shape
    px = lm.image[:, :2] * [w, h]
    vis = lm.visibility
    to_m = depth_m / fx
    out: dict[str, float] = {}
    if np.all(vis[[11, 12, 23, 24]] >= min_vis):
        sh, hp = 0.5 * (px[11] + px[12]), 0.5 * (px[23] + px[24])
        axis = hp - sh
        n = np.array([-axis[1], axis[0]]) / max(float(np.linalg.norm(axis)), 1e-9)
        arms = [i for i in _ARM_POINTS if vis[i] >= min_vis]
        for name, f in TORSO_ROWS.items():
            c = sh + f * axis
            ext = run_extent(mask, c, n, max(w, h))
            if ext is None:
                continue
            dist = np.array([(px[i] - c) @ n for i in arms])
            clear = True
            for s, run in ((1.0, ext[0]), (-1.0, ext[1])):
                side = s * dist[s * dist > 0] if len(dist) else np.zeros(0)
                if len(side) == 0 or run > 0.85 * float(side.min()):
                    clear = False
            if clear:
                out[name] = (ext[0] + ext[1]) * to_m
    for name, seg in _WIDTH_LIMB.items():
        vals = []
        for a, b in _LIMBS[seg]:
            if vis[a] < min_vis or vis[b] < min_vis:
                continue
            axis = px[b] - px[a]
            length = float(np.linalg.norm(axis))
            if length < 4:
                continue
            n = np.array([-axis[1], axis[0]]) / length
            ext = run_extent(mask, 0.5 * (px[a] + px[b]), n, LIMB_MAX_RATIO * length)
            if ext is not None:
                vals.append((ext[0] + ext[1]) * to_m)
        if vals:
            out[name] = float(np.mean(vals))
    lo, hi = WIDTH_RANGE
    return {k: v for k, v in out.items() if lo <= v <= hi}


def facing(lm: Landmarks) -> bool:
    """Roughly facing the camera (shoulder line turned less than ~20 degrees)."""
    g = lm.world_gltf()
    s = g[11] - g[12]
    return bool(abs(s[2]) < 0.35 * np.linalg.norm(s))


# --------------------------------------------------------------------------- estimator


class BodyFitEstimator:
    """Sliding-window medians of the person's lengths and widths; reset when the person is
    gone for ``reset_ms`` (a new user)."""

    def __init__(self, rig: Rig, model: str = "full", window: int = 150, min_samples: int = 15,
                 min_vis: float = 0.7, reset_ms: float = 2000.0):  # fmt: skip
        self.rig, self.rig_len = rig, rig_lengths(rig)
        self.bias = MP_BIAS.get(model)
        self.window, self.min_samples, self.min_vis = window, min_samples, min_vis
        self.reset_ms = reset_ms
        self._len = {s: deque(maxlen=window) for s in SEGMENTS}
        self._wid = {s: deque(maxlen=window) for s in WIDTHS}
        self._last_seen: float | None = None

    def reset(self) -> None:
        for q in (*self._len.values(), *self._wid.values()):
            q.clear()

    def _seen(self, lm: Landmarks | None, timestamp_ms: float) -> bool:
        if lm is None:
            if self._last_seen is not None and timestamp_ms - self._last_seen > self.reset_ms:
                self.reset()
                self._last_seen = None
            return False
        self._last_seen = timestamp_ms
        return True

    def add_lengths(self, lm: Landmarks | None, timestamp_ms: float) -> None:
        if not self._seen(lm, timestamp_ms) or not facing(lm):
            return
        for s, v in segment_lengths(lm.world, lm.visibility, self.min_vis).items():
            self._len[s].append(v)

    def add_widths(self, lm: Landmarks, mask: np.ndarray, depth_m: float, fx: float) -> None:
        if not facing(lm):
            return
        for s, v in silhouette_widths(mask, lm, depth_m, fx, self.min_vis).items():
            self._wid[s].append(v)

    def lengths(self) -> dict | None:
        """Target lengths at the rig's scale (m), or None until every segment has samples."""
        if any(len(q) < self.min_samples for q in self._len.values()):
            return None
        person = {s: float(np.median(q)) for s, q in self._len.items()}
        return scaled_lengths(person, self.rig_len, self.bias)

    def widths(self) -> dict:
        """{width: metres} for the widths with enough samples."""
        return {s: float(np.median(q)) for s, q in self._wid.items() if len(q) >= self.min_samples}

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        """Packet arrays: ``fit`` (7 lengths, or empty) and ``girth`` (7 widths, 0 = unknown)."""
        ln = self.lengths()
        fit = np.zeros(0) if ln is None else np.array([ln[s] for s in SEGMENTS])
        wd = self.widths()
        girth = np.array([wd.get(s, 0.0) for s in WIDTHS]) if wd else np.zeros(0)
        return fit, girth
