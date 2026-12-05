"""T-50: offscreen renderer (pygfx / wgpu). Marked gpu (needs a wgpu adapter: Metal on Mac).

Golden candidates are written to reports/golden_candidates/; a human promotes them to
tests/golden/ after looking at them ([HUMAN] part of T-50).
"""

from functools import cache

import cv2
import numpy as np
import pytest

from arm.core import quat
from arm.core.capture import CameraIntrinsics
from arm.core.placement import gl_to_cv, project_cv
from arm.core.rig import load_rom_poses
from arm.tryon.assets import SkinnedMesh, load_body, load_garment
from arm.tryon.dress import Dresser
from arm.tryon.regions import load_region_map
from arm.tryon.render import Renderer
from tests.conftest import ASSETS, ROOT

pytestmark = pytest.mark.gpu
OUTFIT = ["top_tee_white_01", "bottom_jeans_blue_01", "shoe_sneaker_white_01"]
K = CameraIntrinsics.from_hfov(960, 540, 60.0)  # small for test speed; same optics as 1080p
CANDIDATES = ROOT / "reports/golden_candidates"


@cache
def dresser() -> Dresser:
    body = load_body(ASSETS)
    garments = [load_garment(ASSETS / "garments" / g, body.rig) for g in OUTFIT]
    return Dresser(body, garments, load_region_map(ROOT / "assets_meta/region_map.json"))


def _root(yaw_deg: float = 0.0) -> np.ndarray:
    """Model -> gl: person 3.2 m in front of a camera at 1.0 m height, optionally turned."""
    m = np.eye(4)
    m[:3, :3] = quat.to_matrix(quat.from_axis_angle([0, 1, 0], np.radians(yaw_deg)))
    m[:3, 3] = [0.0, -1.0, -3.2]
    return m


def _render(pose: str, yaw: float = 0.0, body: bool = True, debug=None, drop_faces=None):
    d = dresser()
    rig = d.body.rig
    q = load_rom_poses(ASSETS / "body/rom_poses.json", rig)[pose]
    posed = d.pose(q)
    r = Renderer(K)
    r.set_root(_root(yaw))
    for key, (p, n) in posed.items():
        m = d.mesh(key)
        if key == "body":
            if body:
                r.set_body(m)
                r.update(key, p, n)
            continue
        if drop_faces is not None:
            m = drop_faces(key, m, p)
        colors = None if debug is None else debug(key, m, p)
        r.add_garment(key, m, debug_colors=colors)
        r.update(key, p, n)
    return r.render()


def test_projection_matches_intrinsics():
    k = CameraIntrinsics(900.0, 905.0, 400.0, 260.0, 960, 540)  # off-centre principal point
    c = np.array([0.3, -0.1, -3.0])
    s = 0.01
    pos = np.array([c + [-s, -s, 0], c + [s, -s, 0], c + [s, s, 0], c + [-s, s, 0]], np.float32)
    z4 = np.zeros((4, 4))
    f32, i32 = np.float32, np.int32
    quad = SkinnedMesh(
        "q", pos, np.tile([0, 0, 1.0], (4, 1)).astype(f32), np.zeros((4, 2), f32),
        np.array([[0, 1, 2], [0, 2, 3]], i32), z4.astype(i32), z4.astype(f32), z4.astype(f32),
        {}, {}, np.zeros(4), np.zeros(4, i32), np.zeros(4, f32), None,
    )  # fmt: skip
    r = Renderer(k)
    r.add_garment("q", quad, debug_colors=np.tile([1, 0, 0, 1.0], (4, 1)))
    img = r.render()
    ys, xs = np.nonzero(img[..., 3] > 0)
    np.testing.assert_allclose([xs.mean() + 0.5, ys.mean() + 0.5],
                               project_cv(k, gl_to_cv(c)), atol=1.0)  # fmt: skip


@pytest.mark.parametrize("pose", ["rest", "elbows_flex_120"])
def test_golden_candidates(pose):
    img = _render(pose)
    assert img.shape == (K.height, K.width, 4)
    cover = (img[..., 3] > 0).mean()
    assert 0.03 < cover < 0.5, cover  # a dressed person, not empty / not full screen
    CANDIDATES.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(CANDIDATES / f"{pose}.png"), cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA))
    # the white tee is bright, the jeans blue-ish
    alpha = img[..., 3] > 0
    ys, xs = np.nonzero(alpha)
    top, bottom = ys.min(), ys.max()
    torso = img[top + (bottom - top) // 5 : top + (bottom - top) // 3][..., :3]
    torso = torso[img[top + (bottom - top) // 5 : top + (bottom - top) // 3][..., 3] > 0]
    assert torso.mean() > 120
    legs = img[top + 2 * (bottom - top) // 3 : bottom - (bottom - top) // 10]
    legs_rgb = legs[..., :3][legs[..., 3] > 0].astype(float)
    assert legs_rgb[:, 2].mean() > legs_rgb[:, 0].mean()  # blue > red


def _front_back_colors(key, mesh, p):
    """Red for vertices on the garment's front (model +Z side of the body), green behind."""
    front = mesh.positions[:, 2] > 0.0
    c = np.zeros((mesh.n_vertices, 4))
    c[:, 3] = 1
    c[front, 0] = 1
    c[~front, 1] = 1
    return c


def _holes_in_back(key, mesh, p):
    """Remove the back panel of the tee's torso: the front panel would show through."""
    if not key.startswith("top_"):
        return mesh
    v = mesh.positions
    keep = ~np.all((v[mesh.faces][:, :, 2] < -0.02) & (v[mesh.faces][:, :, 1] > 1.0), axis=1)
    from dataclasses import replace

    return replace(mesh, faces=mesh.faces[keep])


def test_back_view_hides_front_garment():
    """Back to the camera (root yaw 180): with the depth-only body, the garment front (red)
    does not show through, even where the back panel is missing; without the body it does."""
    with_body = _render("rest", 180, True, _front_back_colors, _holes_in_back)
    without = _render("rest", 180, False, _front_back_colors, _holes_in_back)
    red = lambda im: (im[..., 0] > 200) & (im[..., 1] < 50) & (im[..., 3] > 0)  # noqa: E731
    # interior of what the control exposes (silhouette edges of sleeves/shoes, which are
    # legitimately visible from behind, are eroded away)
    exposed = cv2.erode(red(without).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    assert exposed.sum() > 0.05 * (with_body[..., 3] > 0).sum()  # the control exposes a lot
    leak = (red(with_body) & exposed).sum()
    assert leak < 0.002 * exposed.sum(), (leak, exposed.sum())
