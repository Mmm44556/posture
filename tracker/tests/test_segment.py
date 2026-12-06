"""T-32: segmentation classes, hand-region mask, frame skipping, temporal smoothing."""

import json

import cv2
import numpy as np
import pytest

from arm.core import segment as S
from arm.core.landmarks import IDX
from arm.core.segment import Segmenter, hand_circles, hand_mask, read_model_labels
from tests.conftest import ROOT

MODEL = ROOT / "models" / S.MODEL_FILE
needs_model = pytest.mark.skipif(not MODEL.is_file(), reason="models/ not downloaded")
H, W = 480, 640


@needs_model
def test_class_constants_match_model_metadata():
    labels = read_model_labels(MODEL)
    assert tuple(labels) == S.LABELS
    ids = {"background": S.BACKGROUND, "hair": S.HAIR, "body-skin": S.BODY_SKIN,
           "face-skin": S.FACE_SKIN, "clothes": S.CLOTHES, "others": S.OTHERS}  # fmt: skip
    for name, cid in ids.items():
        assert labels[cid] == name


def _synthetic_arm():
    """Class map: a bare arm (body-skin) from shoulder (100,100) to wrist (500,300) plus a
    hand blob beyond the wrist; landmarks for the left hand only."""
    probs = np.zeros((H, W, 6), np.float32)
    probs[..., S.BACKGROUND] = 1
    arm = np.zeros((H, W), np.uint8)
    cv2.line(arm, (100, 100), (500, 300), 1, thickness=40)
    cv2.circle(arm, (540, 320), 35, 1, -1)  # hand
    probs[arm > 0] = 0
    probs[arm > 0, S.BODY_SKIN] = 1
    lm = np.zeros((33, 3))
    vis = np.zeros(33)
    pts = {"left_wrist": (500, 300), "left_pinky": (545, 340), "left_index": (560, 305),
           "left_thumb": (530, 290)}  # fmt: skip
    for n, (x, y) in pts.items():
        lm[IDX[n], :2] = (x / W, y / H)
        vis[IDX[n]] = 0.99
    return probs, lm, vis


def test_hand_mask_only_near_wrist():
    probs, lm, vis = _synthetic_arm()
    m = hand_mask(probs, lm, vis)
    (cx, cy, r), = hand_circles(lm, vis, W, H)  # fmt: skip
    ys, xs = np.nonzero(m > 0)
    assert len(xs) > 2000  # the hand is covered
    d = np.hypot(xs - cx, ys - cy)
    assert d.max() <= r + 1
    wrist = np.array([500, 300])
    assert (
        np.hypot(xs - wrist[0], ys - wrist[1]).max()
        < 2.5 * np.linalg.norm(wrist - np.array([552.5, 322.5])) + r
    )  # stays local to the wrist
    # the forearm/upper arm (body-skin far from the wrist) is not part of the hand mask
    assert m[100, 100] == 0 and m[200, 300] == 0
    assert probs[200, 300, S.BODY_SKIN] == 1
    # hand mask never includes non-skin pixels
    assert (probs[..., S.BODY_SKIN][m > 0] > 0).all()


def test_hand_mask_needs_visible_landmarks():
    probs, lm, vis = _synthetic_arm()
    vis[IDX["left_wrist"]] = 0.0
    assert hand_mask(probs, lm, vis).sum() == 0
    assert hand_mask(probs, None, None).sum() == 0


class _FakeModel:
    def __init__(self):
        self.calls: list[int] = []

    def __call__(self, rgb, ts):
        self.calls.append(ts)
        p = np.zeros((*rgb.shape[:2], 6), np.float32)
        p[..., S.HAIR] = 1.0 if len(self.calls) % 2 else 0.0  # flickers between runs
        p[..., S.BACKGROUND] = 1 - p[..., S.HAIR]
        return p


def test_frame_skipping_and_smoothing():
    fake = _FakeModel()
    seg = Segmenter(every_n=2, smooth=0.5, infer=fake)
    rgb = np.zeros((8, 8, 3), np.uint8)
    hair = [float(seg.occluders(rgb, t * 33.3)[0, 0]) for t in range(6)]
    assert len(fake.calls) == 3  # frames 0, 2, 4
    assert fake.calls == sorted(set(fake.calls))  # increasing timestamps
    # runs give 1, 0, 1 -> EMA 1, 0.5, 0.75; skipped frames repeat the last value
    assert hair == pytest.approx([1.0, 1.0, 0.5, 0.5, 0.75, 0.75])


def test_occluders_combine_hair_face_hands():
    probs, lm, vis = _synthetic_arm()
    probs[10:40, 10:40] = 0
    probs[10:40, 10:40, S.FACE_SKIN] = 1
    seg = Segmenter(every_n=1, infer=lambda rgb, ts: probs)
    occ = seg.occluders(np.zeros((H, W, 3), np.uint8), 0.0, lm, vis)
    assert occ[20, 20] == 1 and occ[320, 540] == 1  # face, hand
    assert occ[200, 300] == 0 and occ[450, 50] == 0  # arm skin, background


@needs_model
def test_mediapipe_on_rendered_body():
    rgb = cv2.cvtColor(cv2.imread(str(ROOT / "fixtures/rendered/rest.jpg")), cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    with Segmenter(ROOT / "models", every_n=1) as seg:
        p = seg.probabilities(rgb, 0.0)
    assert p.shape == (h, w, 6)
    np.testing.assert_allclose(p.sum(-1), 1.0, atol=0.02)
    cls = p.argmax(-1)
    meta = json.loads((ROOT / "fixtures/rendered/meta.json").read_text())
    assert meta["size"] == [w, h]
    # face around the image centre top (head), clothes on the jeans (the untextured white
    # shirt of the render is classified as skin), background in a corner
    assert (cls[h // 4 - 60 : h // 4 + 20, w // 2 - 20 : w // 2 + 20] == S.FACE_SKIN).mean() > 0.5
    assert (cls[int(0.70 * h) : int(0.75 * h), int(0.43 * w)] == S.CLOTHES).mean() > 0.8
    assert cls[10, 10] == S.BACKGROUND


# ---------------------------------------------------------------- T-84: work resolution
POSE_MODEL = ROOT / "models" / "pose_landmarker_full.task"


@needs_model
@pytest.mark.skipif(not POSE_MODEL.is_file(), reason="pose model not downloaded")
@pytest.mark.parametrize("name", ["rest", "raise_r", "raise_l", "two_people"])
def test_work_resolution_matches_full_resolution(name):
    """Occluders smoothed at 256 px vs at camera resolution (the pre-T-84 path): IoU >= 0.95
    over two frames (EMA included), hands included."""
    from arm.core.pose import MediaPipePose

    rgb = cv2.cvtColor(cv2.imread(str(ROOT / f"fixtures/rendered/{name}.jpg")), cv2.COLOR_BGR2RGB)
    with MediaPipePose(ROOT / "models", "full", num_poses=1) as mp:
        lm = mp.process(rgb, 0.0)
    assert lm is not None
    shifted = np.roll(rgb, 12, axis=1)  # second frame differs: the EMA must agree too
    with (Segmenter(ROOT / "models", every_n=1, work_size=None) as full,
          Segmenter(ROOT / "models", every_n=1, work_size=256) as low):  # fmt: skip
        for k, img in enumerate((rgb, shifted)):
            a = full.occluders(img, 33.0 * k, lm.image, lm.visibility)
            b = low.occluders(img, 33.0 * k, lm.image, lm.visibility)
            assert b.shape == a.shape and b.dtype == np.float32
            assert 0.0 <= b.min() and b.max() <= 1.0
            ia, ib = a > 0.5, b > 0.5
            assert ia.sum() > 1000
            assert (ia & ib).sum() / (ia | ib).sum() >= 0.95, (name, k)


def test_work_resolution_hand_circle_scaled():
    """At a reduced work size the hand circle covers the same camera pixels."""
    probs, lm, vis = _synthetic_arm()
    full = Segmenter(every_n=1, infer=lambda rgb, ts: probs, work_size=None)
    low = Segmenter(every_n=1, infer=lambda rgb, ts: probs, work_size=120)
    img = np.zeros((H, W, 3), np.uint8)
    a = full.occluders(img, 0.0, lm, vis) > 0.5
    b = low.occluders(img, 0.0, lm, vis) > 0.5
    assert a.sum() > 200
    assert (a & b).sum() / (a | b).sum() > 0.9


def test_vision_step_overlaps_segmentation_with_pose():
    """Segmentation inference runs while pose runs; same mask as the sequential path."""
    import time

    from arm.core.vision import vision_step

    probs, lm, vis = _synthetic_arm()

    def slow_infer(rgb, ts):
        time.sleep(0.05)
        return probs

    class SlowPose:
        def process(self, rgb, ts, fid):
            time.sleep(0.05)

            class L:
                image, visibility = lm, vis

            return L()

    img = np.zeros((H, W, 3), np.uint8)
    seq = Segmenter(every_n=1, infer=lambda rgb, ts: probs).occluders(img, 0.0, lm, vis)
    with Segmenter(every_n=1, infer=slow_infer) as seg:
        _, occ, t = vision_step(SlowPose(), seg, img, 0.0, 0)
    np.testing.assert_array_equal(occ, seq)
    assert t["pose"] >= 45 and t["segment"] >= 45
    assert t["vision"] < 0.8 * (t["pose"] + t["segment"])  # overlapped, not summed
