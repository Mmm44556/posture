"""T-52: ambient light estimation and its effect on the rendered garment."""

import numpy as np
import pytest

from arm.core.lighting import LightEstimator

H, W = 90, 160


def _frame(rgb):
    return np.full((H, W, 3), rgb, np.uint8)


def test_colour_cast_detected():
    est = LightEstimator()
    warm = est.measure(_frame((230, 180, 120)))
    cool = est.measure(_frame((140, 170, 230)))
    neutral = est.measure(_frame((170, 170, 170)))
    assert warm.color[0] > warm.color[2]
    assert cool.color[2] > cool.color[0]
    np.testing.assert_allclose(neutral.color, 1.0, atol=1e-6)


def test_person_is_excluded():
    img = _frame((170, 170, 170))
    img[20:70, 60:100] = (255, 0, 0)  # red shirt on a grey background
    mask = np.zeros((H, W))
    mask[20:70, 60:100] = 1
    st = LightEstimator(subsample=1).measure(img, mask)
    np.testing.assert_allclose(st.color, 1.0, atol=1e-6)


def test_brightness_is_smoothed():
    est = LightEstimator(smooth=0.1)
    dark, bright = _frame((60, 60, 60)), _frame((200, 200, 200))
    for _ in range(50):
        est.update(dark)
    i0 = est.state.intensity
    target = est.measure(bright).intensity
    i1 = est.update(bright).intensity
    assert i1 - i0 <= 0.11 * (target - i0) + 1e-9  # no single-frame jump
    for _ in range(60):
        est.update(bright)
    assert est.state.intensity == pytest.approx(target, rel=0.01)  # converges
