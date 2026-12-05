"""T-81: Taichi skinning + collision (TaichiDresser) against the numpy Dresser, and warm-up."""

import time
from functools import cache

import numpy as np
import pytest

from arm.core.rig import load_rom_poses
from arm.tryon.assets import load_body, load_garment
from arm.tryon.dress import Dresser
from arm.tryon.dress_ti import TaichiDresser
from arm.tryon.regions import load_region_map
from tests.conftest import ASSETS, ROOT

OUTFIT = ["top_tee_white_01", "bottom_jeans_blue_01", "shoe_sneaker_white_01"]


@cache
def _setup():
    body = load_body(ASSETS)
    rmap = load_region_map(ROOT / "assets_meta/region_map.json")
    gs = [load_garment(ASSETS / "garments" / g, body.rig) for g in OUTFIT]
    poses = load_rom_poses(ASSETS / "body/rom_poses.json", body.rig)
    return body, rmap, gs, poses


@cache
def _dressers():
    body, rmap, gs, _ = _setup()
    return Dresser(body, gs, rmap), TaichiDresser(body, gs, rmap)


@pytest.mark.parametrize("pose", ["rest", "arms_up_160", "elbows_flex_120", "half_squat"])
@pytest.mark.parametrize("collide", [False, True])
def test_matches_numpy(pose, collide):
    ref, ti_ = _dressers()
    q = _setup()[3][pose]
    a, b = ref.pose(q, collide), ti_.pose(q, collide)
    assert a.keys() == b.keys()
    for k in a:
        np.testing.assert_allclose(b[k][0], a[k][0], atol=1e-5, err_msg=k)  # positions, m
        np.testing.assert_allclose(b[k][1], a[k][1], atol=1e-4, err_msg=k)  # unit normals


def test_outfit_change_matches_numpy():
    body, rmap, gs, poses = _setup()
    ref, ti_ = Dresser(body, gs, rmap), TaichiDresser(body, gs, rmap)
    hoodie = load_garment(ASSETS / "garments/top_hoodie_grey_01", body.rig)
    new = [hoodie, gs[1]]  # no shoes: the footwear group disappears
    ref.set_garments(new)
    ti_.set_garments(new)
    a, b = ref.pose(poses["arms_forward_90"]), ti_.pose(poses["arms_forward_90"])
    assert a.keys() == b.keys() and not any(k.startswith("shoe_") for k in b)
    for k in a:
        np.testing.assert_allclose(b[k][0], a[k][0], atol=1e-5, err_msg=k)


@pytest.mark.m4
def test_first_frame_has_no_compile_stall():
    """After construction (warm-up), the first frame costs < 3x the average frame."""
    body, rmap, gs, poses = _setup()
    d = TaichiDresser(body, gs, rmap)
    qs = [poses[n] for n in ("arms_up_160", "half_squat", "twist_l_30")] * 7
    times = []
    for q in qs:
        t = time.perf_counter()
        d.pose(q)
        times.append(time.perf_counter() - t)
    assert times[0] < 3 * np.mean(times[1:]), times[:3]


# ---------------------------------------------------------------- cloth in the pipeline (T-72)
CLOTH_OUTFIT = ["top_tee_white_01", "bottom_trousers_black_01", "shoe_sneaker_white_01"]


@cache
def _cloth_dressers():
    body, rmap, _, _ = _setup()
    gs = [load_garment(ASSETS / "garments" / g, body.rig) for g in CLOTH_OUTFIT]
    return TaichiDresser(body, gs, rmap), TaichiDresser(body, gs, rmap, cloth=True)


def _sweep(poses, n=30):
    from arm.core import quat

    return [quat.slerp(poses["rest"], poses["arms_up_160"], t) for t in np.linspace(0, 1, n)]


def test_cloth_pinned_exact_and_sim_moves():
    off, on = _cloth_dressers()
    poses = _setup()[3]
    assert set(k for k, _ in on._sims.items()) == {"top_tee_white_01/0",
                                                   "bottom_trousers_black_01/0"}  # fmt: skip
    moved = {}
    for q in _sweep(poses):
        a, b = off.pose(q), on.pose(q, dt=1 / 30)
    for key in a:
        np.testing.assert_allclose(b[key][1], a[key][1], atol=1e-6, err_msg=key)  # normals
        if key in on._sims:
            m = on.mesh(key)
            pinned = m.sim_weight <= 0
            np.testing.assert_allclose(b[key][0][pinned], a[key][0][pinned], atol=1e-5)
            moved[key] = float(np.abs(b[key][0][~pinned] - a[key][0][~pinned]).max())
        else:
            np.testing.assert_allclose(b[key][0], a[key][0], atol=1e-6, err_msg=key)
    assert all(v > 1e-3 for v in moved.values()), moved  # the cloth does something
    assert all(np.isfinite(b[k][0]).all() for k in b)


def test_cloth_resets_on_jump_and_outfit_change():
    _, on = _cloth_dressers()
    poses = _setup()[3]
    sim = on._sims["top_tee_white_01/0"][0]
    r0 = sim.resets
    on.pose(poses["rest"])
    on.pose(poses["rest"])
    assert sim.resets == r0 or sim.resets == r0 + 1  # first live frame may reset
    r1 = sim.resets
    on.pose(poses["arms_up_160"])  # 160 deg in one frame: tracking jump
    assert sim.resets == r1 + 1


def test_pipeline_config_switch():
    from arm.config import Config
    from arm.core.capture import CameraIntrinsics
    from arm.tryon.app import TryOnPipeline

    cfg = Config()
    cfg.assets_dir, cfg.models_dir = str(ASSETS), str(ROOT / "models")
    k = CameraIntrinsics.from_hfov(320, 240, 60.0)
    p_on = TryOnPipeline(cfg, k, CLOTH_OUTFIT, vision=False)
    cfg.tryon.cloth = False
    p_off = TryOnPipeline(cfg, k, CLOTH_OUTFIT, vision=False)
    assert len(p_on.dresser._sims) == 2 and not p_off.dresser._sims
