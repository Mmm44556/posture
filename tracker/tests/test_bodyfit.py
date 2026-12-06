"""D-26: body fit (segment lengths, silhouette widths) for the Unity character."""

from __future__ import annotations

from functools import cache

import cv2
import numpy as np
import pytest

from arm.core import bodyfit as bf
from arm.core.landmarks import LandmarkModel, Landmarks
from arm.core.placement import Placer, project_cv
from arm.core.retarget import Retargeter
from arm.core.rig_gltf import load_body_rig
from arm.core.synthetic import default_camera, observe


@cache
def rig():
    return load_body_rig("assets")


def person_rig(scale: float = 1.1):
    """A person with other proportions than the rig, and taller (global scale)."""
    t = bf.rig_lengths(rig())
    t = {**t, "shoulder": t["shoulder"] * 1.12, "upper_arm": t["upper_arm"] * 0.92,
         "forearm": t["forearm"] * 1.05, "hip": t["hip"] * 1.1, "thigh": t["thigh"] * 1.08,
         "shin": t["shin"] * 0.95, "torso": t["torso"] * 0.97}  # fmt: skip
    r = bf.fit_rig(rig(), t)
    return r.with_rest_positions(r.joint_positions(), scale), t


def observed(r, rng=None, sigma=0.0) -> Landmarks:
    cam = default_camera()
    w, im, vis = observe(bf.fitted_model(r, rig()).positions(), cam, rng, world_sigma=sigma)
    return Landmarks(w, im, vis)


def test_rig_lengths_are_the_joint_distances():
    L = bf.rig_lengths(rig())
    P = rig().joint_positions()
    i = rig().idx
    assert L["upper_arm"] == pytest.approx(
        0.5 * (np.linalg.norm(P[i("upperarm_l")] - P[i("lowerarm_l")])
               + np.linalg.norm(P[i("upperarm_r")] - P[i("lowerarm_r")])))  # fmt: skip
    assert L["shoulder"] == pytest.approx(0.5 * abs(P[i("upperarm_l"), 0] - P[i("upperarm_r"), 0]))


def test_fit_rig_reaches_the_targets_and_keeps_the_pelvis():
    _, t = person_rig()
    r = bf.fit_rig(rig(), t)
    got = bf.rig_lengths(r)
    for s in bf.SEGMENTS:
        tol = 0.01 * t[s] if s == "torso" else 1e-6  # torso: the hip offset is not scaled
        assert got[s] == pytest.approx(t[s], abs=tol), s
    p = rig().idx("pelvis")
    np.testing.assert_allclose(r.joint_positions()[p], rig().joint_positions()[p], atol=1e-9)
    np.testing.assert_allclose(r.rest_r, rig().rest_r)


def test_scaled_lengths_keep_proportions_only_and_clamp():
    rl = bf.rig_lengths(rig())
    big = {s: 1.3 * v for s, v in rl.items()}  # same proportions, larger person
    for s, v in bf.scaled_lengths(big, rl).items():
        assert v == pytest.approx(rl[s])
    odd = {**rl, "forearm": 2.0 * rl["forearm"]}
    assert bf.scaled_lengths(odd, rl)["forearm"] <= bf.LENGTH_RANGE[1] * rl["forearm"] + 1e-12
    # MediaPipe bias: a person measured with exactly the bias has the rig's proportions
    bias = bf.MP_BIAS["full"]
    seen = {s: v * bias[s] for s, v in rl.items()}
    for s, v in bf.scaled_lengths(seen, rl, bias).items():
        assert v == pytest.approx(rl[s])


def test_estimator_recovers_proportions_and_improves_placement():
    """Round trip: a person with other proportions -> noisy landmarks -> lengths -> fitted
    rig; its placement reprojects the person's joints better than the plain rig."""
    pr, t = person_rig()
    est = bf.BodyFitEstimator(rig(), model="none", min_samples=10)
    rng = np.random.default_rng(3)
    assert est.lengths() is None
    for f in range(30):
        est.add_lengths(observed(pr, rng, 0.004), f * 33.3)
    ln = est.lengths()
    k = sum(t[s] for s in bf.REF) / sum(bf.rig_lengths(rig())[s] for s in bf.REF)
    for s in bf.SEGMENTS:  # proportions recovered (the global scale is not observable)
        assert ln[s] == pytest.approx(t[s] / k, rel=0.03), s
    lm = observed(pr)
    cam = default_camera().intrinsics
    q = Retargeter(rig()).solve(lm)
    errs = []
    for model in (LandmarkModel(rig()), bf.fitted_model(bf.fit_rig(rig(), ln), rig())):
        pl = Placer(model, cam, smooth=None).place(q, lm)
        uv = project_cv(cam, pl.to_cv(model.positions(q)))
        ids = list(range(11, 33))
        errs.append(float(np.abs(uv[ids] - lm.image[ids, :2] * [cam.width, cam.height]).mean()))
    assert errs[1] < 0.7 * errs[0], errs


def test_estimator_resets_after_the_person_leaves():
    pr, _ = person_rig()
    est = bf.BodyFitEstimator(rig(), min_samples=3)
    for f in range(5):
        est.add_lengths(observed(pr), f * 33.3)
    assert est.lengths() is not None
    fit, girth = est.arrays()
    assert fit.shape == (7,) and girth.shape == (0,)
    est.add_lengths(None, 1000.0)
    assert est.lengths() is not None  # a short gap keeps the estimate
    est.add_lengths(None, 3200.0)
    assert est.lengths() is None  # gone > 2 s: a new user


def _stick_figure(lm: Landmarks, w: int, h: int, torso_px: int, limb_px: dict) -> np.ndarray:
    """Person mask: thick lines along the torso axis and the limbs."""
    m = np.zeros((h, w), np.uint8)
    p = (lm.image[:, :2] * [w, h]).round().astype(int)
    sh, hp = (p[11] + p[12]) // 2, (p[23] + p[24]) // 2
    cv2.line(m, tuple(sh), tuple(hp), 255, torso_px)
    for seg, px in limb_px.items():
        for a, b in bf._LIMBS[seg]:
            cv2.line(m, tuple(p[a]), tuple(p[b]), 255, px)
    return m.astype(np.float32) / 255.0


def test_silhouette_widths_on_a_synthetic_mask():
    lm = observed(rig())
    cam = default_camera()
    w, h = cam.intrinsics.width, cam.intrinsics.height
    depth = cam.to_camera(LandmarkModel(rig()).positions()[[23, 24]].mean(axis=0))[2]
    to_px = cam.intrinsics.fx / depth
    torso = 0.30
    limbs = {"upper_arm": 0.10, "forearm": 0.08, "thigh": 0.16, "shin": 0.11}  # metres
    mask = _stick_figure(lm, w, h, round(torso * to_px),
                         {s: round(v * to_px) for s, v in limbs.items()})  # fmt: skip
    got = bf.silhouette_widths(mask, lm, depth, cam.intrinsics.fx)
    for name in ("chest", "waist"):  # arms are clear of the torso at these rows
        assert got[name] == pytest.approx(torso, rel=0.05), name
    for name, seg in bf._WIDTH_LIMB.items():
        assert got[name] == pytest.approx(limbs[seg], rel=0.15), name


def test_torso_width_rejected_when_the_arm_touches_it():
    """Arms hanging against the body: the run ends on the arm, so no torso widths."""
    lm = observed(rig())
    cam = default_camera()
    w, h = cam.intrinsics.width, cam.intrinsics.height
    p = lm.image[:, :2] * [w, h]
    sh, hp = 0.5 * (p[11] + p[12]), 0.5 * (p[23] + p[24])
    for side, (e, wr) in ((1, (13, 15)), (-1, (14, 16))):  # elbows / wrists 40 px off the axis
        p[e] = [sh[0] + side * 40, sh[1] + 0.4 * (hp[1] - sh[1])]
        p[wr] = [sh[0] + side * 40, hp[1]]
    lm.image[:, :2] = p / [w, h]
    mask = _stick_figure(lm, w, h, 61, {"upper_arm": 50, "forearm": 50})
    got = bf.silhouette_widths(mask, lm, 3.0, cam.intrinsics.fx)
    assert not {"chest", "waist", "hips"} & set(got)
