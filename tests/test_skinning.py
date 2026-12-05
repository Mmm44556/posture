"""T-12: numpy LBS reference."""

from functools import cache

import numpy as np
import pytest

from arm.core.rig import load_rom_poses
from arm.tryon.assets import load_body, load_garment
from arm.tryon.geometry import MeshProximity
from arm.tryon.manifest import EXPECTED_GARMENTS
from arm.tryon.metrics import penetration_fraction
from arm.tryon.skinning import lbs, skin_mesh
from tests.conftest import ASSETS


@cache
def body():
    return load_body(ASSETS)


@cache
def poses():
    return load_rom_poses(ASSETS / "body/rom_poses.json", body().rig)


@cache
def garment(gid):
    return load_garment(ASSETS / "garments" / gid)


def _skin(pose):
    rig = body().rig
    return rig.skin_matrices(rig.fk(poses()[pose]))


def test_rest_pose_is_identity():
    rig = body().rig
    S = rig.skin_matrices(rig.fk())
    for m in [body().meshes[0], *garment("top_tee_white_01").meshes]:
        p, n = skin_mesh(m, S)
        assert np.abs(p - m.positions).max() < 1e-6
        assert np.abs(n - m.normals).max() < 1e-5


def test_all_rom_poses_run():
    assert len(poses()) == 9
    for name in poses():
        S = _skin(name)
        for m in [body().meshes[0], *[mm for g in EXPECTED_GARMENTS for mm in garment(g).meshes]]:
            p, n = skin_mesh(m, S)
            assert np.isfinite(p).all() and np.isfinite(n).all(), name
            np.testing.assert_allclose(np.linalg.norm(n, axis=1), 1.0, atol=1e-5)


def test_arms_up_wrists_above_head_top():
    rig = body().rig
    b = body().meshes[0]
    world = rig.fk(poses()["arms_up_160"])
    p, _ = skin_mesh(b, rig.skin_matrices(world))
    head = rig.idx("head")
    head_top = p[b.joints[:, 0] == head, 1].max()  # vertices mainly driven by head
    for wrist in ("hand_l", "hand_r"):
        assert world[rig.idx(wrist), 1, 3] > head_top


def test_rigid_single_joint_matches_matrix():
    """A vertex fully weighted to one joint moves exactly by that joint's skin matrix."""
    rng = np.random.default_rng(1)
    S = np.tile(np.eye(4), (3, 1, 1))
    S[1, :3, 3] = [0.1, 0.2, 0.3]
    S[2, :3, :3] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
    pos = rng.normal(size=(10, 3))
    joints = np.array([[1, 0, 0, 0]] * 5 + [[2, 0, 0, 0]] * 5)
    weights = np.array([[1, 0, 0, 0]] * 10, float)
    p, _ = lbs(pos, joints, weights, S)
    np.testing.assert_allclose(p[:5], pos[:5] + [0.1, 0.2, 0.3], atol=1e-6)
    np.testing.assert_allclose(p[5:], pos[5:] @ S[2, :3, :3].T, atol=1e-6)


# ASSETS.md "已知瑕疵" table (pure LBS, no collision fix), in percent of vertices >1 mm inside.
KNOWN = [
    ("elbows_flex_120", "top_tee_white_01", 1.5),
    ("elbows_flex_120", "top_hoodie_grey_01", 1.7),
    ("elbows_flex_120", "outer_jacket_navy_01", 2.4),
    ("half_squat", "bottom_jeans_blue_01", 0.5),
    ("half_squat", "bottom_trousers_beige_01", 0.5),
    ("half_squat", "bottom_trousers_black_01", 0.5),
    ("rest", "outer_jacket_navy_01", 100 * 22 / 9028),  # A1: 22 collar vertices
]


@pytest.mark.parametrize("pose,gid,expected", KNOWN)
def test_penetration_matches_assets_table(pose, gid, expected):
    S = _skin(pose)
    b = body().meshes[0]
    bp, _ = skin_mesh(b, S)
    prox = MeshProximity(bp, b.faces)
    pts = np.concatenate([skin_mesh(m, S)[0] for m in garment(gid).meshes])
    pct = 100 * penetration_fraction(pts, bp, b.faces, prox=prox)
    assert pct == pytest.approx(expected, abs=0.5), f"{gid} @ {pose}: {pct:.2f}%"


def test_signed_distance_sign():
    from arm.tryon.metrics import signed_distance_to_mesh

    b = body().meshes[0]
    rng = np.random.default_rng(2)
    idx = rng.choice(b.n_vertices, 200, replace=False)
    p = b.positions[idx].astype(np.float64)
    n = b.normals[idx].astype(np.float64)
    sd = signed_distance_to_mesh(
        np.concatenate([p + 0.002 * n, p - 0.002 * n]), b.positions, b.faces
    )
    assert (sd[:200] > 0).mean() > 0.97 and (sd[200:] < 0).mean() > 0.97
