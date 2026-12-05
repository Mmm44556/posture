"""T-11: quaternion utilities ([w,x,y,z]) with round-trip tests."""

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from arm.core import quat

RNG = np.random.default_rng(0)
Q = quat.random(500, RNG)
V = RNG.normal(size=(500, 3))


def _scipy(q):
    return Rotation.from_quat(q[..., [1, 2, 3, 0]])


def test_to_matrix_matches_scipy():
    np.testing.assert_allclose(quat.to_matrix(Q), _scipy(Q).as_matrix(), atol=1e-12)


def test_matrix_roundtrip():
    back = quat.from_matrix(quat.to_matrix(Q))
    assert quat.angle_between(back, Q).max() < 1e-9
    assert (back[:, 0] >= 0).all()


def test_mul_matches_matrix_product():
    a, b = Q[:250], Q[250:]
    np.testing.assert_allclose(
        quat.to_matrix(quat.mul(a, b)), quat.to_matrix(a) @ quat.to_matrix(b), atol=1e-12
    )


def test_rotate_matches_matrix():
    np.testing.assert_allclose(
        quat.rotate(Q, V), np.einsum("nij,nj->ni", quat.to_matrix(Q), V), atol=1e-12
    )


def test_inverse():
    np.testing.assert_allclose(
        quat.canonical(quat.mul(Q, quat.inverse(Q))), np.tile(quat.IDENTITY, (500, 1)), atol=1e-12
    )


def test_axis_angle_roundtrip():
    axis, ang = quat.to_axis_angle(Q)
    assert quat.angle_between(quat.from_axis_angle(axis, ang), Q).max() < 1e-9
    q90 = quat.from_axis_angle([0, 0, 1], np.pi / 2)
    np.testing.assert_allclose(quat.rotate(q90, [1, 0, 0]), [0, 1, 0], atol=1e-12)


def test_slerp_endpoints_and_midpoint():
    a, b = Q[:100], Q[100:200]
    assert quat.angle_between(quat.slerp(a, b, 0.0), a).max() < 1e-9
    assert quat.angle_between(quat.slerp(a, b, 1.0), b).max() < 1e-9
    mid = quat.slerp(a, b, 0.5)
    np.testing.assert_allclose(quat.angle_between(a, mid), quat.angle_between(mid, b), atol=1e-9)
    # takes the shorter arc even when b has the opposite sign
    np.testing.assert_allclose(
        quat.angle_between(a, quat.slerp(a, -b, 0.5)) * 2, quat.angle_between(a, b), atol=1e-9
    )
    # nearly identical inputs do not blow up
    assert np.isfinite(quat.slerp(a, a, 0.3)).all()


def test_shortest_arc():
    u = RNG.normal(size=(300, 3))
    v = RNG.normal(size=(300, 3))
    q = quat.shortest_arc(u, v)
    got = quat.rotate(q, u / np.linalg.norm(u, axis=1, keepdims=True))
    np.testing.assert_allclose(got, v / np.linalg.norm(v, axis=1, keepdims=True), atol=1e-12)
    # minimal: rotation angle equals the angle between the vectors
    cos = np.sum(u * v, 1) / np.linalg.norm(u, axis=1) / np.linalg.norm(v, axis=1)
    np.testing.assert_allclose(quat.to_axis_angle(q)[1], np.arccos(cos), atol=1e-9)


@pytest.mark.parametrize("u", [[1, 0, 0], [0, 1, 0], [0.3, -0.2, 0.9]])
def test_shortest_arc_opposite_and_same(u):
    u = np.asarray(u, float)
    q = quat.shortest_arc(u, -u)
    np.testing.assert_allclose(quat.rotate(q, u), -u, atol=1e-12)
    np.testing.assert_allclose(
        quat.canonical(quat.shortest_arc(u, 2 * u)), quat.IDENTITY, atol=1e-12
    )


def test_swing_twist_roundtrip():
    axes = RNG.normal(size=(500, 3))
    axes /= np.linalg.norm(axes, axis=1, keepdims=True)
    swing, twist = quat.swing_twist(Q, axes)
    assert quat.angle_between(quat.mul(swing, twist), Q).max() < 1e-9
    # twist axis is parallel to the given axis
    tw_axis, tw_ang = quat.to_axis_angle(twist)
    ok = tw_ang > 1e-6
    np.testing.assert_allclose(np.abs(np.sum(tw_axis[ok] * axes[ok], 1)), 1.0, atol=1e-9)
    # swing has no component about the axis: it moves the axis but does not spin around it
    sw_axis, sw_ang = quat.to_axis_angle(swing)
    ok = sw_ang > 1e-6
    np.testing.assert_allclose(np.sum(sw_axis[ok] * axes[ok], 1), 0.0, atol=1e-9)


def test_twist_angle_signed():
    for ang in (-2.5, -0.4, 0.0, 0.7, 3.0):
        q = quat.mul(quat.from_axis_angle([1, 0, 0], 0.5), quat.from_axis_angle([0, 1, 0], ang))
        assert quat.twist_angle(q, [0, 1, 0]) == pytest.approx(ang, abs=1e-9)
