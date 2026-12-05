"""T-42: body-shape solve (linear model + T-14 measured meshes) and calibration state machine."""

import json
from functools import cache

import numpy as np
import pytest

from arm.core.bodyshape import (
    SOLVED,
    Calibrator,
    CalibState,
    ShapeModel,
    calibration_pose_ok,
    landmark_height,
    landmark_measures,
    silhouette_width,
    width_px_to_m,
)
from arm.core.landmarks import LandmarkModel, Landmarks
from arm.core.shape_basis import UNOBSERVABLE, load_shape_basis
from arm.core.synthetic import default_camera, observe
from arm.tryon.assets import load_body
from tests.conftest import ASSETS, ROOT


@cache
def body():
    return load_body(ASSETS)


@cache
def basis():
    return load_shape_basis(ASSETS / "body/body_shape_basis.json")


@cache
def shape_model():
    return ShapeModel(basis(), body().rig)


def _random_weights(rng):
    return {k: float(rng.uniform(-1, 1)) for k in SOLVED}


def test_linear_model_roundtrip_all_measures():
    rng = np.random.default_rng(42)
    sm = shape_model()
    for _ in range(100):
        w = _random_weights(rng)
        s = sm.solve(sm.measures(w))
        for k in SOLVED:
            assert abs(s.weights[k] - w[k]) < 0.15, (k, s.weights[k], w[k])
        for k in UNOBSERVABLE:
            assert s.weights[k] == 0.0


def test_global_scale_and_shape_jointly():
    rng = np.random.default_rng(7)
    sm = shape_model()
    for _ in range(30):
        w, scale = _random_weights(rng), float(rng.uniform(0.85, 1.15))
        measured = {k: v * scale for k, v in sm.measures(w).items()}
        s = sm.solve(measured, height=sm.height(w) * scale)
        assert s.global_scale == pytest.approx(scale, abs=0.01)
        for k in SOLVED:
            assert abs(s.weights[k] - w[k]) < 0.15


def test_unobserved_keys_stay_near_zero():
    s = shape_model().solve({"shoulder_width": basis().base["shoulder_width"] + 0.02})
    assert s.weights["BS_shoulder_width"] == pytest.approx(0.5, abs=0.05)
    assert all(abs(s.weights[k]) < 0.05 for k in SOLVED if k != "BS_shoulder_width")


@cache
def _measured_meshes(n=10, seed=3):
    """Shaped meshes measured with the T-14 functions (chest excluded: T-14.b)."""
    from arm.tryon.geometry import weld_map
    from arm.tryon.measure import measure_body
    from arm.tryon.shape import apply_shape

    rng = np.random.default_rng(seed)
    b = body()
    mesh = b.meshes[0]
    fw = weld_map(mesh.positions.astype(np.float64))[mesh.faces]  # as in test_shape
    out = []
    for _ in range(n):
        w = _random_weights(rng)
        rig, (m,) = apply_shape(b.rig, [mesh], basis(), w)
        meas = measure_body(m.positions.astype(np.float64), fw, rig)
        meas.pop("chest_width")
        P = rig.joint_positions()
        meas["hip_joint_width"] = float(P[rig.idx("thigh_l"), 0] - P[rig.idx("thigh_r"), 0])
        out.append((w, meas))
    return out


# keys recoverable within 0.15 without a chest measurement: BS_chest is then unobserved
# and BS_waist absorbs 0.22 x BS_chest (waist row 0.0118 vs 0.0543); see T-42.b
OBSERVABLE_WITHOUT_CHEST = ("BS_shoulder_width", "BS_hip", "BS_leg_length")


@pytest.mark.slow
def test_t14_measured_roundtrip_observable_keys():
    sm = shape_model()
    for w, meas in _measured_meshes():
        s = sm.solve(meas)
        for k in OBSERVABLE_WITHOUT_CHEST:
            assert abs(s.weights[k] - w[k]) < 0.15, (k, s.weights[k], w[k])
        for k in UNOBSERVABLE:
            assert s.weights[k] == 0.0


@pytest.mark.slow
def test_t14_measured_with_linear_chest_recovers_all():
    """With a chest value (here from the linear model, until T-14.b defines the measure),
    the T-14-measured meshes give every key within 0.15 except BS_thigh_girth: it moves the
    hip width by only 4.3 mm per unit and the mesh measurement deviates from the linear model
    by ~1 mm, i.e. ~0.22 units (T-42.b: needs e.g. a thigh-width measure). Locked here."""
    sm = shape_model()
    worst = dict.fromkeys(SOLVED, 0.0)
    for w, meas in _measured_meshes():
        meas = {**meas, "chest_width": sm.measures(w)["chest_width"]}
        s = sm.solve(meas)
        for k in SOLVED:
            worst[k] = max(worst[k], abs(s.weights[k] - w[k]))
    assert all(v < 0.15 for k, v in worst.items() if k != "BS_thigh_girth"), worst
    assert worst["BS_thigh_girth"] < 0.25, worst  # measured 0.217 (2026-12-05)


# --------------------------------------------------------------------------- landmarks


@cache
def _rest_landmarks():
    fx = json.loads((ROOT / "fixtures/synthetic/rom_poses.json").read_text())
    return Landmarks.from_dict(next(f for f in fx["frames"] if f["label"] == "rest"))


def test_landmark_measures_match_rig():
    lm = _rest_landmarks()
    m = landmark_measures(lm)
    base = shape_model().measures({})
    for k in ("shoulder_width", "hip_joint_width", "leg_length", "arm_length"):
        assert m[k] == pytest.approx(base[k], abs=1e-4), k
    assert landmark_height(lm) == pytest.approx(shape_model().height({}), abs=0.01)


def test_silhouette_width():
    mask = np.zeros((10, 100))
    mask[5, 20:60] = 1
    mask[5, 70:90] = 1  # another blob (an arm) is not counted
    assert silhouette_width(mask, 5, 40) == 40
    assert silhouette_width(mask, 5, 65) == 0
    assert width_px_to_m(100, 3.0, 1500.0) == pytest.approx(0.2)


# --------------------------------------------------------------------------- calibration


def _pose_frames(n, q=None, jitter=0.0, seed=0):
    model = LandmarkModel(body().rig)
    cam = default_camera()
    rng = np.random.default_rng(seed)
    p = model.positions(q)
    out = []
    for t in range(n):
        w, im, vis = observe(p + rng.normal(0, jitter, p.shape), cam)
        out.append(Landmarks(w, im, vis, t * 33.3, t))
    return out


def test_calibration_pose_check():
    assert calibration_pose_ok(_rest_landmarks())
    from arm.core import quat

    rig = body().rig
    turned = np.tile(quat.IDENTITY, (rig.n, 1))
    turned[rig.idx("pelvis")] = quat.from_axis_angle([0, 1, 0], np.radians(40))
    assert not calibration_pose_ok(_pose_frames(1, turned)[0])
    hidden = _rest_landmarks()
    hidden.visibility[27] = 0.0
    assert not calibration_pose_ok(hidden)


def test_calibrator_states():
    cal = Calibrator(stable_frames=30, collect_frames=30)
    frames = _pose_frames(80, jitter=0.001)
    states = [cal.update(lm) for lm in frames[:61]]
    assert states[:30] == [CalibState.WAITING] * 30  # first frame has no motion reference
    assert states[30] == CalibState.COLLECTING
    assert states[60] == CalibState.DONE
    assert cal.result is not None
    assert cal.result["shoulder_width"] == pytest.approx(
        shape_model().measures({})["shoulder_width"], abs=0.003
    )
    assert cal.update(frames[61]) == CalibState.DONE  # stays done


def test_calibrator_restarts_when_pose_breaks():
    cal = Calibrator(stable_frames=10, collect_frames=20)
    still = _pose_frames(15, jitter=0.001)
    for lm in still:
        cal.update(lm)
    assert cal.state is CalibState.COLLECTING
    moving = _pose_frames(1, jitter=0.05, seed=9)[0]  # 5 cm jump = moving
    assert cal.update(moving) is CalibState.WAITING
    assert cal.samples == []
    assert cal.update(None) is CalibState.WAITING
