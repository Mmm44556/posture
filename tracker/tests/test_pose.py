"""T-31: MediaPipe backend on rendered fixtures + subject lock on synthetic crossings."""

import json
from functools import cache

import cv2
import numpy as np
import pytest

from arm.core.landmarks import IDX, Landmarks
from arm.core.pose import (
    MediaPipePose,
    PoseModelMissingError,
    SubjectLock,
    subject_score,
    torso_box,
)
from tests.conftest import ROOT

RENDERED = ROOT / "fixtures/rendered"
MODELS = ROOT / "models"
needs_model = pytest.mark.skipif(
    not (MODELS / "pose_landmarker_full.task").is_file(),
    reason="models/ not downloaded (uv run python tools/fetch_models.py)",
)


def _rgb(name: str) -> np.ndarray:
    return cv2.cvtColor(cv2.imread(str(RENDERED / f"{name}.jpg")), cv2.COLOR_BGR2RGB)


@cache
def detect(name: str, num_poses: int = 1) -> tuple[Landmarks | None, list[Landmarks]]:
    with MediaPipePose(MODELS, "full", num_poses=num_poses) as mp:
        lm = mp.process(_rgb(name), 0.0)
        return lm, mp.last_all


@needs_model
def test_detects_33_points_on_rendered_body():
    lm, _ = detect("rest")
    assert lm is not None
    assert lm.world.shape == (33, 3) and lm.image.shape == (33, 3)
    assert lm.visibility[[0, 11, 12, 23, 24, 27, 28]].min() > 0.9


@needs_model
def test_world_axes_verified():
    """The facts written in arm.core.landmarks (origin, x right, y down, z away)."""
    rest, _ = detect("rest")
    w, im = rest.world, rest.image
    np.testing.assert_allclose(w[[23, 24]].mean(axis=0), 0, atol=0.02)  # hip-mid origin
    ls, rs = IDX["left_shoulder"], IDX["right_shoulder"]
    assert w[ls, 0] > 0.1 > -0.1 > w[rs, 0]  # person's left = +x ...
    assert im[ls, 0] > 0.5 > im[rs, 0]  # ... = image right (unmirrored)
    assert w[IDX["nose"], 1] < -0.4 and w[IDX["left_ankle"], 1] > 0.5  # +y = down
    assert w[IDX["nose"], 2] < w[IDX["left_hip"], 2] - 0.1  # face toward camera = -z
    # raising the RIGHT hand: right wrist y decreases (goes up) by > 0.5 m, left barely moves
    up, _ = detect("raise_r")
    rw, lw = IDX["right_wrist"], IDX["left_wrist"]
    assert up.world[rw, 1] < rest.world[rw, 1] - 0.5
    assert abs(up.world[lw, 1] - rest.world[lw, 1]) < 0.1
    assert up.image[rw, 0] < 0.5  # right hand appears on the image left
    upl, _ = detect("raise_l")
    assert upl.world[lw, 1] < rest.world[lw, 1] - 0.5
    # MP_WORLD_TO_GLTF: raised right wrist is above the head (Y up), right side is -X
    g = up.world_gltf()
    assert g[rw, 1] > g[IDX["nose"], 1] and g[rw, 0] < 0


@needs_model
def test_two_people_picks_main_subject():
    lm, people = detect("two_people", num_poses=2)
    assert len(people) == 2
    scores = [subject_score(p.image) for p in people]
    assert lm is people[int(np.argmax(scores))]
    # the closer (larger) person on the right wins here
    assert torso_box(lm.image)[0][0] > 0.5
    assert torso_box(lm.image)[1] == max(torso_box(p.image)[1] for p in people)


@needs_model
def test_video_mode_sequence_and_non_increasing_timestamps():
    rgb = _rgb("rest")
    with MediaPipePose(MODELS, "full", num_poses=1) as mp:
        out = [mp.process(rgb, t) for t in (0.0, 33.3, 66.7, 66.7, 50.0)]  # last two: bumped
    assert all(o is not None for o in out)
    assert out[-1].timestamp_ms == 50.0  # original timestamp is reported


def test_missing_model_is_reported(tmp_path):
    with pytest.raises(PoseModelMissingError, match="fetch_models"):
        MediaPipePose(tmp_path, "full")


# --------------------------------------------------------------------------- subject lock


@cache
def _template() -> np.ndarray:
    fx = json.loads((ROOT / "fixtures/synthetic/rom_poses.json").read_text())
    rest = next(f for f in fx["frames"] if f["label"] == "rest")
    im = np.array(rest["image"])
    c, _ = torso_box(im)
    return im - [c[0], c[1], 0]  # torso centred at (0,0)


def _person(cx: float, cy: float = 0.5, scale: float = 1.0) -> np.ndarray:
    return _template() * [scale, scale, 1] + [cx, cy, 0]


def _run(frames: list[list[tuple[str, np.ndarray]]], seed: int = 0) -> list[str | None]:
    """frames: per frame a list of (person id, image landmarks); order is shuffled."""
    rng = np.random.default_rng(seed)
    lock, out = SubjectLock(lost_frames=15), []
    for people in frames:
        people = [people[i] for i in rng.permutation(len(people))]
        k = lock.update([im for _, im in people])
        out.append(None if k is None else people[k][0])
    return out


def test_lock_survives_bigger_person_crossing_in_front():
    # A stands slightly off-centre; B (1.4x larger) walks across in front, outscoring A for
    # ~10 frames around the centre
    frames = []
    for t in range(60):
        bx = -0.2 + t * 0.025
        frames.append([("A", _person(0.47)), ("B", _person(bx, scale=1.4))])
    out = _run(frames)
    assert out[0] == "A"
    assert all(o == "A" for o in out), out


def test_lock_survives_equal_size_crossing():
    # A walks right, B walks left, same size, paths cross at frame 30
    frames = [
        [("A", _person(0.2 + t * 0.01)), ("B", _person(0.8 - t * 0.01, cy=0.52))] for t in range(61)
    ]
    for seed in range(5):
        out = _run(frames, seed)
        first = out[0]
        assert all(o == first for o in out), (seed, out)


def test_lock_switches_after_persistent_outscoring():
    frames = [[("A", _person(0.3, scale=0.8))] for _ in range(5)]
    frames += [[("A", _person(0.3, scale=0.8)), ("B", _person(0.5, scale=1.3))] for _ in range(30)]
    out = _run(frames)
    assert out[:5] == ["A"] * 5
    assert out[5 : 5 + 14] == ["A"] * 14  # outscored < 15 frames: keep A
    assert out[5 + 14] == "B" and set(out[5 + 15 :]) == {"B"}


def test_lock_holds_through_short_dropout_then_gives_up():
    a, b = _person(0.5), _person(0.25, scale=0.9)
    frames = [[("A", a), ("B", b)] for _ in range(5)]
    frames += [[("B", b)] for _ in range(10)]  # A missed by the detector for 10 frames
    frames += [[("A", a), ("B", b)] for _ in range(5)]
    frames += [[("B", b)] for _ in range(20)]  # A leaves
    out = _run(frames)
    assert out[:5] == ["A"] * 5
    assert out[5:15] == [None] * 10  # keep the lock, report nobody
    assert out[15:20] == ["A"] * 5
    assert out[20 : 20 + 14] == [None] * 14
    assert set(out[20 + 14 :]) == {"B"}  # after 15 missing frames: new subject


def test_lock_empty_frames():
    lock = SubjectLock()
    assert lock.update([]) is None
    assert lock.update([_person(0.5)]) == 0
