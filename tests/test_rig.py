"""T-11: Rig + forward kinematics against joints_v1.json and the inverse bind matrices."""

from functools import cache

import numpy as np
import pytest

from arm.core import quat
from arm.core.rig import load_joints_json, load_rom_poses
from arm.tryon.assets import load_body, load_garment
from arm.tryon.manifest import EXPECTED_GARMENTS
from tests.conftest import ASSETS


@cache
def rig():
    return load_body(ASSETS).rig


def test_rest_world_times_ibm_is_identity():
    r = rig()
    skin = r.skin_matrices(r.fk())
    err = np.abs(skin - np.eye(4)).max()
    assert err < 1e-5, err


def test_rest_joint_positions_match_joints_json():
    r = rig()
    joints = load_joints_json(ASSETS / "body/joints_v1.json")
    pos = r.joint_positions()
    assert set(joints) == set(r.names)
    for name, entry in joints.items():
        d = np.linalg.norm(pos[r.idx(name)] - np.asarray(entry["gltf"]))
        assert d < 1e-3, f"{name}: {d * 1000:.2f} mm"


def test_parents_match_joints_json():
    r = rig()
    joints = load_joints_json(ASSETS / "body/joints_v1.json")
    for name, entry in joints.items():
        p = r.parents[r.idx(name)]
        assert (r.names[p] if p >= 0 else None) == entry["parent"]


@pytest.mark.parametrize("gid", EXPECTED_GARMENTS)
def test_garment_rig_identical_to_body(gid):
    g = load_garment(ASSETS / "garments" / gid)
    assert g.asset.rig.differences(rig(), atol=0.0) == []


def test_two_joint_orders_map_by_name():
    import json

    r = rig()
    data = json.loads((ASSETS / "body/rom_poses.json").read_text())
    order = data["joint_order"]
    assert order != r.names  # the files really use a different order
    rest_rot = r.from_ordered(order, np.asarray(data["rest_node_rotation"], float))
    assert quat.angle_between(rest_rot, r.rest_r).max() < 1e-4
    poses = load_rom_poses(ASSETS / "body/rom_poses.json", r)
    q = poses["arms_up_160"]
    moved = [r.names[j] for j in range(r.n) if quat.angle_between(q[j], quat.IDENTITY) > 1e-3]
    assert sorted(moved) == ["upperarm_l", "upperarm_r"]


def test_rotation_dict_and_array_equivalent():
    r = rig()
    poses = load_rom_poses(ASSETS / "body/rom_poses.json", r)
    q = poses["elbows_flex_120"]
    np.testing.assert_allclose(r.fk(q), r.fk(r.as_dict(q)), atol=1e-12)
    with pytest.raises(KeyError):
        r.fk({"not_a_joint": quat.IDENTITY})


def test_fk_batched_matches_single():
    r = rig()
    poses = load_rom_poses(ASSETS / "body/rom_poses.json", r)
    stack = np.stack(list(poses.values()))
    batched = r.fk(stack)
    for k, q in enumerate(poses.values()):
        np.testing.assert_allclose(batched[k], r.fk(q), atol=1e-12)


def test_arms_up_raises_wrists_above_head():
    r = rig()
    q = load_rom_poses(ASSETS / "body/rom_poses.json", r)["arms_up_160"]
    p = r.joint_positions(q)
    assert p[r.idx("hand_l"), 1] > p[r.idx("head"), 1]
    assert p[r.idx("hand_r"), 1] > p[r.idx("head"), 1]
    # bone lengths are preserved by FK
    for j in range(r.n):
        par = r.parents[j]
        if par >= 0:
            rest = np.linalg.norm(r.joint_positions()[j] - r.joint_positions()[par])
            posed = np.linalg.norm(p[j] - p[par])
            assert posed == pytest.approx(rest, abs=1e-6)  # node scales are 0.99999994


def test_root_transform_applies():
    r = rig()
    root = np.eye(4)
    root[:3, 3] = [1.0, 2.0, 3.0]
    np.testing.assert_allclose(r.joint_positions(root=root), r.joint_positions() + [1, 2, 3])
