"""T-52: ambient light estimation and its effect on the rendered garment."""

import numpy as np
import pytest

from arm.tryon.lighting import LightEstimator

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


@pytest.mark.gpu
def test_render_hue_follows_light():
    from arm.core.rig import load_rom_poses
    from arm.tryon.render import Renderer
    from tests.conftest import ASSETS
    from tests.test_render import K, _root, dresser

    d = dresser()
    posed = d.pose(load_rom_poses(ASSETS / "body/rom_poses.json", d.body.rig)["rest"])

    def render(frame):
        r = Renderer(K)
        r.set_root(_root())
        for key, (p, n) in posed.items():
            if key == "body":
                r.set_body(d.mesh(key))
            else:
                r.add_garment(key, d.mesh(key))
            r.update(key, p, n)
        est = LightEstimator()
        est.update(frame)
        est.apply(r)
        img = r.render()
        px = img[..., :3][img[..., 3] > 0].astype(float)
        return px[:, 0].mean() / px[:, 2].mean()  # red / blue ratio of garment pixels

    neutral = render(_frame((170, 170, 170)))
    warm = render(_frame((230, 180, 120)))
    cool = render(_frame((140, 170, 230)))
    assert warm > neutral * 1.05 and cool < neutral / 1.05, (warm, neutral, cool)
