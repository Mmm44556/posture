"""T-63: lit garment thumbnails, 256x256, not blank."""

import cv2
import numpy as np
import pytest

from arm.core.capture import CameraIntrinsics
from arm.core.placement import gl_to_cv, project_cv
from arm.tryon.assets import load_garment_index
from arm.tryon.hud import load_thumbnails
from arm.tryon.thumbnails import framing, make_thumbnails
from tests.conftest import ASSETS


def test_framing_fits_points_in_view():
    rng = np.random.default_rng(0)
    pts = rng.uniform([-0.3, 0.8, -0.1], [0.3, 1.5, 0.15], (500, 3))
    k = CameraIntrinsics.from_hfov(256, 256, 30.0)
    m = framing(pts, k, yaw_deg=15.0, fill=0.85)
    cam = pts @ m[:3, :3].T + m[:3, 3]
    assert (cam[:, 2] < 0).all()  # in front of the gl camera
    uv = np.array([project_cv(k, gl_to_cv(p)) for p in cam])
    assert (uv >= 0).all() and (uv <= 256).all()
    span = uv.max(0) - uv.min(0)
    assert span.max() > 0.6 * 256  # fills the frame, not a speck


@pytest.mark.gpu
@pytest.mark.slow
def test_thumbnails_for_every_garment(tmp_path):
    paths = make_thumbnails(ASSETS, tmp_path)
    index = load_garment_index(ASSETS)
    assert set(paths) == {g["id"] for g in index}
    for gid, p in paths.items():
        img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
        assert img.shape == (256, 256, 4), gid
        alpha = img[..., 3] > 0
        cover = alpha.mean()
        assert 0.08 < cover < 0.9, (gid, cover)  # garment present and framed
        rgb = img[..., :3][alpha].astype(float)
        assert rgb.std() > 4, gid  # shaded (lit), not a flat silhouette
    thumbs = load_thumbnails(ASSETS, index, tmp_path)
    assert all(t.shape == (256, 256, 4) for t in thumbs.values())
