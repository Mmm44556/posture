"""T-40: retarget round trips on synthetic fixtures.

"Bones with an estimate" = segments whose direction the landmarks determine (SEGMENTS):
limbs, hands, feet, hip and shoulder lines, torso (hip mid -> shoulder mid), neck (shoulder
mid -> ear mid) and head (ear line, ear mid -> nose). How a torso bend is split between the
pelvis and the three spine segments, or a shoulder shrug between clavicle and chest, is not
observable from 33 landmarks and is fixed by the SPEC 4.5 distribution rule.
"""

import json
import time
from functools import cache

import numpy as np
import pytest

from arm.core import quat
from arm.core.landmarks import Landmarks
from arm.core.retarget import HINGE_MAX, Retargeter, hinge_twist
from arm.core.rig_gltf import load_body_rig
from arm.core.synthetic import LandmarkModel, default_camera, observe, root_matrix
from tests.conftest import ASSETS, ROOT

SEGMENTS = [
    (11, 13), (13, 15), (12, 14), (14, 16), (15, 19), (16, 20), (17, 19), (18, 20),
    (23, 25), (25, 27), (24, 26), (26, 28), (29, 31), (30, 32), (29, 27), (30, 28),
    (24, 23), (12, 11), (8, 7), ("hip", "sh"), ("sh", "ear"), ("ear", 0),
]  # fmt: skip


@cache
def rig():
    return load_body_rig(ASSETS)


@cache
def model():
    return LandmarkModel(rig())


@cache
def fixture(name):
    return json.loads((ROOT / f"fixtures/synthetic/{name}.json").read_text())


def _pt(X, k):
    return {"hip": lambda: X[[23, 24]].mean(0), "sh": lambda: X[[11, 12]].mean(0),
            "ear": lambda: X[[7, 8]].mean(0)}.get(k, lambda: X[k])()  # fmt: skip


def segment_errors(target: np.ndarray, rotations: np.ndarray) -> np.ndarray:
    """(n_segments,) degrees between target segments and those of the retargeted pose."""
    r = model().positions(rotations)
    out = []
    for a, b in SEGMENTS:
        u, v = _pt(target, b) - _pt(target, a), _pt(r, b) - _pt(r, a)
        c = u @ v / (np.linalg.norm(u) * np.linalg.norm(v))
        out.append(np.degrees(np.arccos(np.clip(c, -1, 1))))
    return np.array(out)


def _roundtrip(frames) -> np.ndarray:
    rt = Retargeter(rig())
    errs = []
    for f in frames:
        lm = Landmarks.from_dict(f)
        q = rt.solve(lm)
        assert np.all(np.isfinite(q))
        errs.append(segment_errors(lm.world_gltf(), q))
    return np.array(errs)


@pytest.mark.parametrize("name", ["rom_poses", "random_200"])
def test_clean_roundtrip_bone_directions(name):
    e = _roundtrip(fixture(name)["frames"])
    assert e.mean() < 3.0 and e.max() < 8.0, (e.mean(), e.max())


def test_one_cm_noise_roundtrip():
    rng = np.random.default_rng(40)
    cam = default_camera()
    rt = Retargeter(rig())
    errs = []
    for f in fixture("random_200")["frames"]:
        r = f["root"]
        p = model().positions(np.array(f["rotations"]), root_matrix(r[0], tuple(r[1:])))
        clean, _, _ = observe(p, cam)
        noisy, im, vis = observe(p, cam, rng, world_sigma=0.01)
        q = rt.solve(Landmarks(noisy, im, vis))
        assert np.all(np.isfinite(q))
        target = Landmarks(clean, im, vis).world_gltf()
        errs.append(segment_errors(target, q))
    assert np.mean(errs) < 6.0, np.mean(errs)


def test_rom_poses_reskinned_joint_positions():
    rt = Retargeter(rig())
    for f in fixture("rom_poses")["frames"]:
        q = rt.solve(Landmarks.from_dict(f))
        pt = rig().joint_positions(np.array(f["rotations"]))
        pr = rig().joint_positions(q)
        hip = [rig().idx("thigh_l"), rig().idx("thigh_r")]
        err = np.linalg.norm((pt - pt[hip].mean(0)) - (pr - pr[hip].mean(0)), axis=1)
        assert err.mean() < 0.02, (f["label"], err.mean())


def test_rom_poses_rotations_recovered():
    """Limb rotations come back almost exactly. hug_chest_l is excluded: its elbow rotates
    about (0.763, 0, -0.646), not the single flexion axis (1, 0, 0) the retarget enforces
    (SPEC 4.5 step 5), so the upper arm twists to compensate; its directions and joint
    positions are still checked by the tests above."""
    rt = Retargeter(rig())
    for f in fixture("rom_poses")["frames"]:
        if f["label"] == "hug_chest_l":
            continue
        q = rt.solve(Landmarks.from_dict(f))
        qt = np.array(f["rotations"])
        for name in ("upperarm_l", "lowerarm_l", "thigh_l", "calf_l", "lowerarm_r", "calf_r"):
            j = rig().idx(name)
            assert np.degrees(quat.angle_between(q[j], qt[j])) < 1.0, (f["label"], name)


def test_hinges_stay_single_axis_and_in_range():
    rt = Retargeter(rig())
    for f in fixture("random_200_noisy")["frames"]:
        q = rt.solve(Landmarks.from_dict(f))
        for name, axis in (("lowerarm_l", [1, 0, 0]), ("lowerarm_r", [1, 0, 0])):
            ax, ang = quat.to_axis_angle(q[rig().idx(name)])
            assert ang <= HINGE_MAX + 1e-6
            if ang > 1e-3:
                assert abs(ax @ np.array(axis)) > 0.999


def test_no_nan_on_degenerate_input():
    rt = Retargeter(rig())
    for bad in (np.zeros((33, 3)), np.full((33, 3), np.nan), np.ones((33, 3)) * 1e9):
        q = rt.solve(bad)
        assert np.all(np.isfinite(q)) and q.shape == (22, 4)
    collinear = np.zeros((33, 3))
    collinear[:, 1] = np.linspace(-1, 1, 33)
    assert np.all(np.isfinite(rt.solve(collinear)))


def test_low_visibility_keeps_previous_rotation():
    frames = fixture("seq_07")["frames"]  # left hand hidden in frames 40..69
    rt = Retargeter(rig())
    j = rig().idx("lowerarm_l")
    qs = [rt.solve(Landmarks.from_dict(f)) for f in frames[:60]]
    for t in range(41, 60):
        np.testing.assert_allclose(qs[t][j], qs[40][j], atol=1e-12)
    assert quat.angle_between(qs[39][j], qs[30][j]) > 0  # it was moving before


def test_hinge_twist_exact_solution():
    rng = np.random.default_rng(0)
    for _ in range(200):
        u = rng.normal(size=3)
        u /= np.linalg.norm(u)
        h = rng.normal(size=3)
        h -= 0.9 * (h @ u) * u
        h /= np.linalg.norm(h)
        f0 = np.cross(h, rng.normal(size=3))
        f0 /= np.linalg.norm(f0)
        # build a reachable target: twist by phi, flex by theta
        phi, theta = rng.uniform(-np.pi, np.pi), rng.uniform(0, HINGE_MAX)
        tw = quat.from_axis_angle(u, phi)
        hh, ff = quat.rotate(tw, h), quat.rotate(tw, f0)
        t = quat.rotate(quat.from_axis_angle(hh, theta), ff)
        got, r = hinge_twist(u, h, f0, t)
        assert got is not None
        tw2 = quat.from_axis_angle(u, got)
        h2, f2 = quat.rotate(tw2, h), quat.rotate(tw2, f0)
        assert abs(h2 @ t - h2 @ f2) < 1e-6  # t is reachable by the hinge after the twist


def test_speed_budget():
    rt = Retargeter(rig())
    lms = [Landmarks.from_dict(f) for f in fixture("seq_00")["frames"][:60]]
    t = time.perf_counter()
    for lm in lms:
        rt.solve(lm)
    per_frame_ms = (time.perf_counter() - t) / len(lms) * 1000
    assert per_frame_ms < 10.0, per_frame_ms
