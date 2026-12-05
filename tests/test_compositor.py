"""T-51: compositor (foreground holdout, outside-garment passthrough, single mirror)."""

import cv2
import numpy as np
import pytest

from arm.tryon.compositor import Compositor

H, W = 120, 160


def _scene(seed=0):
    rng = np.random.default_rng(seed)
    cam = rng.integers(0, 256, (H, W, 3), dtype=np.uint8)
    g = np.zeros((H, W, 4), np.uint8)
    g[30:100, 40:110] = (200, 30, 30, 255)  # an opaque "garment" block
    fg = np.zeros((H, W), np.float32)
    fg[45:75, 60:85] = 1.0  # a hand in front of the garment
    return cam, g, fg


def test_inside_foreground_equals_camera():
    cam, g, fg = _scene()
    c = Compositor(mirror=False)
    out = c.composite(cam, g, fg)
    inner = cv2.erode(fg.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0  # beyond feather
    assert inner.sum() > 100
    np.testing.assert_array_equal(out[inner], cam[inner])


def test_outside_garment_equals_camera():
    cam, g, fg = _scene()
    c = Compositor(mirror=False)
    out = c.composite(cam, g, fg)
    near = cv2.dilate((g[..., 3] > 0).astype(np.uint8), np.ones((1, 1), np.uint8))
    m = c.margin_px
    far = cv2.dilate(near, np.ones((2 * m + 1, 2 * m + 1), np.uint8)) == 0
    assert far.sum() > 1000
    np.testing.assert_array_equal(out[far], cam[far])


def test_garment_shown_where_no_foreground():
    cam, g, fg = _scene()
    out = Compositor(mirror=False).composite(cam, g, fg)
    assert np.abs(out[90, 50].astype(int) - [200, 30, 30]).max() <= 2
    # feathered edge: strictly between camera and garment colour right at the border
    assert 0 < np.abs(out[30, 75].astype(int) - cam[30, 75]).sum()


def test_mirror_applied_exactly_once():
    cam, g, fg = _scene()
    plain = Compositor(mirror=False).composite(cam, g, fg)
    mirrored = Compositor(mirror=True).composite(cam, g, fg)
    np.testing.assert_array_equal(mirrored, plain[:, ::-1])
    # flipping all inputs and mirroring again gives back the unmirrored composite
    twice = Compositor(mirror=True).composite(cam[:, ::-1].copy(), g[:, ::-1].copy(),
                                               fg[:, ::-1].copy())  # fmt: skip
    np.testing.assert_array_equal(twice, plain)


def test_foreground_temporal_smoothing():
    cam, g, fg = _scene()
    c = Compositor(mirror=False, smooth=0.5)
    c.composite(cam, g, fg)
    sm = c.foreground(np.zeros_like(fg), fg.shape)  # hand disappears for one frame
    assert 0.4 < sm[60, 70] < 0.6  # EMA: half-way, not a jump


def test_premultiplied_input_unpremultiplied():
    cam = np.zeros((H, W, 3), np.uint8)
    g = np.zeros((H, W, 4), np.uint8)
    g[:, :] = (100, 50, 0, 128)  # premultiplied colour for straight (200, 100, 0) at a=0.5
    c = Compositor(mirror=False, edge_feather_px=0, shadow_strength=0)
    out = c.composite(cam, g)
    np.testing.assert_allclose(out[60, 80], [100, 50, 0], atol=2)


def test_output_resize():
    cam, g, fg = _scene()
    out = Compositor(output_size=(80, 60)).composite(cam, g, fg)
    assert out.shape == (60, 80, 3)


# ---------------------------------------------------------------- T-83: ROI fast path
def _roi_scene(h=480, w=360, seed=0):
    rng = np.random.default_rng(seed)
    cam = rng.integers(0, 256, (h, w, 3), np.uint8)
    g = np.zeros((h, w, 4), np.uint8)
    cv2.ellipse(g, (w // 2, h // 2 + 20), (w // 4, h // 3), 0, 0, 360, (210, 180, 150, 255), -1)
    g = cv2.GaussianBlur(g, (5, 5), 0)
    g[..., :3] = (g[..., :3].astype(np.float32) * g[..., 3:4] / 255).astype(np.uint8)
    fg = np.zeros((h, w), np.float32)
    cv2.circle(fg, (w // 2, h // 5), h // 8, 1.0, -1)
    cv2.circle(fg, (w // 2 + w // 5, h // 2), h // 20, 1.0, -1)  # a hand over the garment
    return cam, g, fg


@pytest.mark.parametrize("seed", [0, 1])
@pytest.mark.parametrize("mirror", [True, False])
def test_roi_matches_reference(seed, mirror):
    cam, g, fg = _roi_scene(seed=seed)
    fast, ref = Compositor(mirror=mirror), Compositor(mirror=mirror)
    for k in range(3):  # several frames: the foreground EMA must agree too
        shift = np.roll(fg, 5 * k, axis=1)
        a = fast.composite(cam, g, shift)
        b = ref.composite_reference(cam, g, shift)
        d = np.abs(a.astype(int) - b.astype(int)).max(-1)
        assert np.percentile(d, 99) <= 2 and d.max() <= 8, (k, d.max())


def test_roi_leaves_far_pixels_bit_identical_and_handles_empty_layer():
    cam, g, fg = _roi_scene()
    c = Compositor(mirror=False)
    out = c.composite(cam, g, fg)
    ys, xs = np.nonzero(g[..., 3])
    m = c.margin_px + 10
    far = np.ones(cam.shape[:2], bool)
    far[max(0, ys.min() - m) : ys.max() + m, max(0, xs.min() - m) : xs.max() + m] = False
    assert (out[far] == cam[far]).all()
    empty = np.zeros_like(g)
    np.testing.assert_array_equal(Compositor(mirror=False).composite(cam, empty, fg), cam)
