"""T-35: synthetic landmark fixtures regenerate exactly from their stored parameters."""

import json
from functools import cache

import numpy as np
import pytest

from arm.core.landmarks import IDX, JOINT_POINTS, NAMES, OFFSET_POINTS, Landmarks
from arm.core.rig_gltf import load_body_rig
from arm.core.synthetic import LandmarkModel, load_fixture_landmarks, regenerate
from tests.conftest import ASSETS, ROOT

FIX = ROOT / "fixtures/synthetic"
FILES = ["rom_poses", "random_200", "random_200_noisy", *[f"seq_{i:02d}" for i in range(10)]]


@cache
def model() -> LandmarkModel:
    return LandmarkModel(load_body_rig(ASSETS))


@cache
def fixture(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text())


def test_mapping_covers_33_points():
    assert len(NAMES) == 33
    assert sorted([*JOINT_POINTS, *OFFSET_POINTS]) == list(range(33))
    for i, (joint, _) in OFFSET_POINTS.items():  # left/right carriers match the name
        if NAMES[i].startswith("left_") and joint != "head":
            assert joint.endswith("_l"), (NAMES[i], joint)
        if NAMES[i].startswith("right_") and joint != "head":
            assert joint.endswith("_r"), (NAMES[i], joint)


def test_files_and_frame_counts():
    counts = {n: len(fixture(n)["frames"]) for n in FILES}
    assert counts["rom_poses"] == 9
    assert counts["random_200"] == counts["random_200_noisy"] == 200
    assert all(counts[f"seq_{i:02d}"] == 121 for i in range(10))


@pytest.mark.parametrize("name", FILES)
def test_regenerates_from_parameters(name):
    fx = fixture(name)
    stored = load_fixture_landmarks(fx)
    fresh = regenerate(fx, model())
    for a, b in zip(stored, fresh, strict=True):
        np.testing.assert_allclose(a.world, b.world, atol=2e-6)
        np.testing.assert_allclose(a.image, b.image, atol=2e-6)
        np.testing.assert_array_equal(a.visibility, b.visibility)
        assert a.timestamp_ms == pytest.approx(b.timestamp_ms, abs=1e-3)  # stored to 1 µs


def test_rest_pose_geometry_and_orientation():
    fx = fixture("rom_poses")
    rest = Landmarks.from_dict(fx["frames"][fx["frames"].index(
        next(f for f in fx["frames"] if f["label"] == "rest"))])  # fmt: skip
    w, im = rest.world, rest.image
    np.testing.assert_allclose(w[[23, 24]].mean(axis=0), 0, atol=1e-6)  # hip-mid origin
    assert im[IDX["left_shoulder"], 0] > im[IDX["right_shoulder"], 0]  # unmirrored, facing cam
    assert im[IDX["nose"], 1] < im[IDX["left_shoulder"], 1] < im[IDX["left_hip"], 1]  # y down
    assert w[IDX["nose"], 2] < w[IDX["left_ear"], 2]  # nose closer to the camera than ears
    g = rest.world_gltf()
    assert g[IDX["nose"], 1] > 0.5 and g[IDX["left_ankle"], 1] < -0.6  # Y up
    assert g[IDX["left_shoulder"], 0] > 0  # character's left is +X
    assert g[IDX["nose"], 2] > g[IDX["left_ear"], 2]  # faces +Z


def test_rigid_lengths_preserved_in_clean_random_poses():
    rig = model().rig
    rest = model().positions()
    lms = load_fixture_landmarks(fixture("random_200"))
    pairs = [(11, 13), (13, 15), (12, 14), (14, 16), (23, 25), (25, 27), (0, 7), (7, 8), (15, 19)]
    for a, b in pairs:
        ref = np.linalg.norm(rest[a] - rest[b])
        d = [np.linalg.norm(lm.world[a] - lm.world[b]) for lm in lms]
        np.testing.assert_allclose(d, ref, atol=5e-6, err_msg=f"{NAMES[a]}-{NAMES[b]}")
    assert rig.n == 22


def test_noise_level_and_occlusion():
    clean = load_fixture_landmarks(fixture("random_200"))
    noisy = load_fixture_landmarks(fixture("random_200_noisy"))
    dw = np.array([n.world - c.world for n, c in zip(noisy, clean, strict=True)])
    assert 0.0045 < dw.std() < 0.0055
    fx = fixture("seq_07")
    lms = load_fixture_landmarks(fx)
    hidden = {IDX[n] for n in ("left_wrist", "left_pinky", "left_index", "left_thumb")}
    for t, lm in enumerate(lms):
        for i in range(33):
            expect = 0.0 if (40 <= t < 70 and i in hidden) else 1.0
            assert lm.visibility[i] == expect


def test_sequences_are_smooth():
    for i in range(10):
        lms = load_fixture_landmarks(fixture(f"seq_{i:02d}"))
        rot = np.array([f["rotations"] for f in fixture(f"seq_{i:02d}")["frames"]])
        # max per-frame joint rotation change well below a jump (eased slerp of capped poses)
        from arm.core import quat

        step = quat.angle_between(rot[1:], rot[:-1])
        assert np.degrees(step).max() < 10.0
        ts = [lm.timestamp_ms for lm in lms]
        np.testing.assert_allclose(np.diff(ts), 1000 / 30, atol=2e-3)
