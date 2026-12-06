"""T-41: solvePnP placement and OpenCV <-> renderer conversions."""

import json
from functools import cache

import numpy as np
import pytest

from arm.core.capture import CameraIntrinsics
from arm.core.landmarks import LandmarkModel, Landmarks
from arm.core.placement import (
    CV_TO_GL,
    PNP_POINTS,
    Placer,
    cv_to_gl,
    gl_projection,
    gl_to_cv,
    project_cv,
    solve_translation,
    transform_cv_to_gl,
)
from arm.core.retarget import Retargeter
from arm.core.rig_gltf import load_body_rig
from arm.core.synthetic import SyntheticCamera, root_matrix
from tests.conftest import ASSETS, ROOT


@cache
def rig():
    return load_body_rig(ASSETS)


@cache
def fixture(name):
    return json.loads((ROOT / f"fixtures/synthetic/{name}.json").read_text())


def test_cv_gl_conversion():
    p = np.array([[0.1, 0.2, 2.0]])  # in front of the camera, right and below centre
    g = cv_to_gl(p)
    np.testing.assert_allclose(g, [[0.1, -0.2, -2.0]])  # gl: in front = -Z, below = -Y
    np.testing.assert_allclose(gl_to_cv(g), p)
    m = np.eye(4)
    m[:3, 3] = [0, 0, 3]
    np.testing.assert_allclose(transform_cv_to_gl(m)[:3, 3], [0, 0, -3])


def test_gl_projection_matches_opencv():
    k = CameraIntrinsics(1400.0, 1390.0, 970.0, 530.0, 1920, 1080)
    rng = np.random.default_rng(0)
    p_cv = np.column_stack([rng.uniform(-1, 1, 50), rng.uniform(-1, 1, 50), rng.uniform(1, 6, 50)])
    uv = project_cv(k, p_cv)
    g = np.column_stack([cv_to_gl(p_cv), np.ones(50)]) @ gl_projection(k).T
    ndc = g[:, :3] / g[:, 3:]
    px = np.column_stack([(ndc[:, 0] + 1) / 2 * k.width, (1 - ndc[:, 1]) / 2 * k.height])
    np.testing.assert_allclose(px, uv, atol=1e-6)
    assert np.all(np.abs(ndc[:, 2]) <= 1)


def test_solve_translation_exact():
    k = CameraIntrinsics.from_hfov(1920, 1080, 60)
    rng = np.random.default_rng(1)
    X = rng.normal(size=(12, 3)) * 0.4
    R, t = CV_TO_GL, np.array([0.2, -0.1, 3.0])
    uv = project_cv(k, X @ R.T + t)
    np.testing.assert_allclose(solve_translation(k, R, X, uv), t, atol=1e-9)


def _evaluate(frames, pnp_weight=0.3):
    cam = SyntheticCamera.from_dict(fixture("random_200")["camera"])
    k = cam.intrinsics
    model = LandmarkModel(rig())
    rt = Retargeter(rig())
    placer = Placer(model, k, pnp_weight=pnp_weight, smooth=None)
    pel = rig().idx("pelvis")
    pos_err, px_err = [], []
    for f in frames:
        lm = Landmarks.from_dict(f)
        q = rt.solve(lm)
        pl = placer.place(q, lm)
        assert pl is not None
        r = f["root"]
        truth_pelvis = cam.to_camera(
            rig().joint_positions(np.array(f["rotations"]), root_matrix(r[0], tuple(r[1:])))[pel]
        )
        est_pelvis = pl.to_cv(rig().joint_positions(q)[pel])
        pos_err.append(np.linalg.norm(est_pelvis - truth_pelvis))
        uv = project_cv(k, pl.to_cv(model.positions(q)[list(PNP_POINTS)]))
        obs = lm.image[list(PNP_POINTS), :2] * [k.width, k.height]
        px_err.append(np.linalg.norm(uv - obs, axis=1).mean())
    return np.array(pos_err), np.array(px_err)


@pytest.mark.parametrize("name", ["rom_poses", "random_200"])  # clean fixtures
def test_pelvis_position_and_reprojection(name):
    pos, px = _evaluate(fixture(name)["frames"])
    assert pos.max() < 0.03, pos.max()
    assert px.mean() < 4.0, px.mean()


@pytest.mark.parametrize("name", ["random_200_noisy", "seq_00"])  # world 5 mm, image 0.002
def test_noisy_inputs_still_reasonable(name):
    pos, px = _evaluate(fixture(name)["frames"])
    assert np.median(pos) < 0.03 and pos.max() < 0.08 and px.mean() < 8.0, (
        np.median(pos), pos.max(), px.mean())  # fmt: skip


def test_render_root_matrix_puts_pelvis_in_front_of_camera():
    lm = Landmarks.from_dict(fixture("rom_poses")["frames"][0])
    q = Retargeter(rig()).solve(lm)
    k = SyntheticCamera.from_dict(fixture("rom_poses")["camera"]).intrinsics
    pl = Placer(LandmarkModel(rig()), k, smooth=None).place(q, lm)
    pelvis_gl = rig().joint_positions(q, pl.matrix_gl)[rig().idx("pelvis")]
    assert pelvis_gl[2] < -2.5  # ~3.2 m in front (gl looks along -Z)
    head_gl = rig().joint_positions(q, pl.matrix_gl)[rig().idx("head")]
    assert head_gl[1] > pelvis_gl[1]  # Y up


def test_too_few_visible_points():
    lm = Landmarks.from_dict(fixture("rom_poses")["frames"][0])
    lm.visibility[:] = 0
    k = CameraIntrinsics.from_hfov(1920, 1080)
    assert Placer(LandmarkModel(rig()), k).place(np.tile([1.0, 0, 0, 0], (22, 1)), lm) is None
