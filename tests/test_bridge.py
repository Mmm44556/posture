"""M3 (D-19): pose packet format, UDP sender, and the glTF -> Unity conversion round trip."""

import json
import socket
from functools import cache

import numpy as np
import pytest

from arm.core import quat
from arm.core.bridge import (
    MAX_DATAGRAM,
    PROTOCOL_VERSION,
    PosePacket,
    PoseSender,
    make_packet,
    to_unity_pos,
    to_unity_quat,
)
from arm.core.rig import trs_matrix
from arm.core.synthetic import random_rotations
from arm.tryon.assets import load_body
from tests.conftest import ASSETS

CAM = np.array([1080, 1920, 1500.0, 1500.0, 540.0, 960.0])


@cache
def rig():
    return load_body(ASSETS).rig


def _root_gl(seed=0):
    rng = np.random.default_rng(seed)
    m = np.eye(4)
    m[:3, :3] = quat.to_matrix(quat.random(1, rng)[0])
    m[:3, 3] = [0.1, -0.9, -2.8]
    return m


def _packet(seed=0):
    rng = np.random.default_rng(seed)
    q = random_rotations(rig(), rng)
    return make_packet(17, 566.6667, rig().names, q, _root_gl(seed), CAM), q


# ------------------------------------------------------------------ packet format


def test_encode_decode_roundtrip():
    pkt, q = _packet()
    data = pkt.encode()
    assert len(data) < MAX_DATAGRAM
    d = json.loads(data)
    assert d["v"] == PROTOCOL_VERSION and d["seq"] == 17 and d["person"] is True
    assert d["t"] == pytest.approx(0.566667)
    assert len(d["names"]) == 22 and len(d["rot"]) == 88  # flat arrays (Unity JsonUtility)
    back = PosePacket.decode(data)
    assert back.names == list(rig().names)
    np.testing.assert_allclose(back.rot, q, atol=1e-6)
    np.testing.assert_allclose(back.cam, CAM)
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = quat.to_matrix(back.root_q), back.root_p
    np.testing.assert_allclose(m, _root_gl(), atol=1e-5)


def test_no_person_packet_is_empty():
    pkt = make_packet(3, 100.0, rig().names, None, None, CAM)
    d = json.loads(pkt.encode())
    assert d["person"] is False
    assert d["names"] == d["rot"] == d["root_p"] == d["root_q"] == []
    assert d["cam"] == CAM.tolist()
    assert PosePacket.decode(pkt.encode()).person is False


def test_decode_rejects_bad_packets():
    d = json.loads(_packet()[0].encode())
    with pytest.raises(ValueError, match="version"):
        PosePacket.decode(json.dumps({**d, "v": 99}).encode())
    with pytest.raises(ValueError, match="rotations"):
        PosePacket.decode(json.dumps({**d, "rot": d["rot"][:-4]}).encode())


def test_sender_delivers_over_loopback():
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(2.0)
    try:
        with PoseSender("127.0.0.1", rx.getsockname()[1]) as tx:
            for seq in range(3):
                assert tx.send(make_packet(seq, seq * 33.3, rig().names, None, None, CAM))
            got = [PosePacket.decode(rx.recv(MAX_DATAGRAM)).seq for _ in range(3)]
        assert got == [0, 1, 2] and tx.sent == 3 and tx.dropped == 0
    finally:
        rx.close()


def test_sender_without_receiver_never_raises():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()  # nobody listens on this port now
    with PoseSender("127.0.0.1", port) as tx:
        for seq in range(5):
            tx.send(make_packet(seq, 0.0, rig().names, None, None, CAM))
        assert tx.sent + tx.dropped == 5


# ------------------------------------------------------------------ Unity conversion


def _unity_mul(a, b):
    """Unity Quaternion * (both [x,y,z,w]); same Hamilton product as glTF's."""
    wxyz = lambda q: np.concatenate([q[..., 3:], q[..., :3]], -1)  # noqa: E731
    r = quat.mul(wxyz(a), wxyz(b))
    return np.concatenate([r[..., 1:], r[..., :1]], -1)


def _unity_trs(t, q_xyzw, s):
    return trs_matrix(t, np.concatenate([q_xyzw[..., 3:], q_xyzw[..., :3]], -1), s)


def test_unity_conversion_matches_mirror_matrix():
    """Converting a rotation = conjugating its matrix by M = diag(-1, 1, 1)."""
    rng = np.random.default_rng(3)
    q = quat.random(50, rng)
    u = to_unity_quat(q)
    M = np.diag([-1.0, 1.0, 1.0])
    m_u = quat.to_matrix(np.concatenate([u[:, 3:], u[:, :3]], -1))
    np.testing.assert_allclose(m_u, M @ quat.to_matrix(q) @ M, atol=1e-12)
    p = rng.normal(size=(50, 3))
    np.testing.assert_allclose(to_unity_pos(quat.rotate(q, p)), quat.rotate(u[:, [3, 0, 1, 2]],
                               to_unity_pos(p)), atol=1e-12)  # fmt: skip


@pytest.mark.parametrize("seed", range(5))
def test_roundtrip_fk_gltf_vs_unity(seed):
    """FK the way Unity applies a packet (bone.localRotation = rest * Conv(q), root =
    Conv(root)) lands every joint at the mirrored glTF FK position."""
    pkt, q = _packet(seed)
    pkt = PosePacket.decode(pkt.encode())  # what Unity receives (6-decimal JSON)
    r = rig()
    root = np.eye(4)
    root[:3, :3], root[:3, 3] = quat.to_matrix(pkt.root_q), pkt.root_p
    expect = to_unity_pos(r.joint_positions(pkt.rot, root=root))

    M = np.diag([-1.0, 1.0, 1.0, 1.0])
    rest_u = to_unity_quat(r.rest_r)  # what glTFast imports as each bone's localRotation
    local = _unity_trs(to_unity_pos(r.rest_t), _unity_mul(rest_u, to_unity_quat(pkt.rot)),
                       r.rest_s)  # fmt: skip
    root_u = _unity_trs(to_unity_pos(pkt.root_p), to_unity_quat(pkt.root_q), np.ones(3))
    base = root_u @ (M @ r.root_transform @ M)
    world = np.empty_like(local)
    for j in r.order:
        p = int(r.parents[j])
        world[j] = (base if p < 0 else world[p]) @ local[j]
    np.testing.assert_allclose(world[:, :3, 3], expect, atol=1e-9)
    assert np.abs(q - pkt.rot).max() < 1e-6


def test_unity_fixture_up_to_date():
    """fixtures/unity/pose_roundtrip.json (read by the Unity EditMode test) matches the
    current rig; regenerate with tools/export_unity_fixture.py."""
    import importlib.util

    from tests.conftest import ROOT

    spec = importlib.util.spec_from_file_location("euf", ROOT / "tools/export_unity_fixture.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    stored = json.loads((ROOT / "fixtures/unity/pose_roundtrip.json").read_text())
    fresh = json.loads(json.dumps(mod.build(ASSETS)))
    assert stored["names"] == fresh["names"]
    np.testing.assert_allclose(stored["rest_r"], fresh["rest_r"], atol=1e-7)
    for a, b in zip(stored["cases"], fresh["cases"], strict=True):
        np.testing.assert_allclose(a["expected"], b["expected"], atol=1e-6)
        assert a["packet"] == b["packet"]


def test_unity_ring_fixture_up_to_date(tmp_path):
    """fixtures/unity/ring_fixture.bytes (read by the C# FrameRingReader test) is what the
    current FrameMmapWriter produces."""
    import importlib.util

    from tests.conftest import ROOT

    spec = importlib.util.spec_from_file_location("euf", ROOT / "tools/export_unity_fixture.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fresh = mod.build_ring(tmp_path / "ring.bytes")
    assert (ROOT / "fixtures/unity/ring_fixture.bytes").read_bytes() == fresh


def test_unity_cloth_fixture_up_to_date():
    """fixtures/unity/cloth_fixture.json (read by the C# ClothSolver parity test) is what the
    current Python ClothSim produces (ti.cpu f64 from conftest)."""
    import importlib.util

    from tests.conftest import ROOT

    spec = importlib.util.spec_from_file_location("euf", ROOT / "tools/export_unity_fixture.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    stored = json.loads((ROOT / "fixtures/unity/cloth_fixture.json").read_text())
    fresh = json.loads(json.dumps(mod.build_cloth()))
    assert stored["edges"] == fresh["edges"] and stored["colors"] == fresh["colors"]
    assert stored["resets"] == fresh["resets"] == 2
    np.testing.assert_allclose(stored["expected"], fresh["expected"], atol=1e-6)


def test_light_field_roundtrip_and_optional():
    """D-23: ``light`` [r,g,b,intensity] travels in the packet; packets without it decode."""
    p = make_packet(3, 100.0, ["a"], np.array([[1.0, 0, 0, 0]]), np.eye(4), np.zeros(6))
    p.light = np.array([1.0, 0.8, 0.6, 1.2])
    q = PosePacket.decode(p.encode())
    np.testing.assert_allclose(q.light, p.light)
    d = p.to_dict()
    del d["light"]
    old = PosePacket.decode(json.dumps(d).encode())
    assert old.light.shape == (0,)


def test_gesture_fields_roundtrip_and_optional():
    """D-24: ``hands`` / ``facing`` / ``hint`` travel in the packet and are optional."""
    p = make_packet(4, 100.0, ["a"], np.array([[1.0, 0, 0, 0]]), np.eye(4), np.zeros(6))
    p.hands, p.facing, p.hint = np.array([0.2, 0.3, 0.7, 0.4]), True, "move_left"
    q = PosePacket.decode(p.encode())
    np.testing.assert_allclose(q.hands, p.hands)
    assert q.facing and q.hint == "move_left"
    d = p.to_dict()
    for k in ("hands", "facing", "hint"):
        del d[k]
    old = PosePacket.decode(json.dumps(d).encode())
    assert old.hands.shape == (0,) and not old.facing and old.hint == ""


def test_unity_gesture_fixture_up_to_date():
    """fixtures/unity/gesture_fixture.json (C# DwellSelector parity) matches Python, and the
    timeline covers its cases: exactly the dwell on top_a, the dropout dwell on bottom_a and
    the tile-to-tile dwell on top_b trigger."""
    import importlib.util

    from tests.conftest import ROOT

    spec = importlib.util.spec_from_file_location("euf", ROOT / "tools/export_unity_fixture.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    stored = json.loads((ROOT / "fixtures/unity/gesture_fixture.json").read_text())
    assert stored == json.loads(json.dumps(mod.build_gestures()))
    assert [f["trigger"] for f in stored["frames"] if f["trigger"]] == [
        "top_a",
        "bottom_a",
        "top_b",
    ]


def test_lm2d_roundtrip_and_optional():
    """D-25: the 2D landmarks (x, y, visibility per point) travel in the packet, optional."""
    p = make_packet(5, 100.0, ["a"], np.array([[1.0, 0, 0, 0]]), np.eye(4), np.zeros(6))
    p.lm2d = np.linspace(0, 1, 99)
    q = PosePacket.decode(p.encode())
    np.testing.assert_allclose(q.lm2d, p.lm2d, atol=1e-4)
    assert len(p.encode()) < MAX_DATAGRAM
    d = p.to_dict()
    del d["lm2d"]
    assert PosePacket.decode(json.dumps(d).encode()).lm2d.shape == (0,)


def test_body_fit_fields_roundtrip_and_optional():
    """D-26: segment lengths and silhouette widths travel in the packet, optional."""
    p = make_packet(5, 100.0, ["a"], np.array([[1.0, 0, 0, 0]]), np.eye(4), np.zeros(6))
    p.fit = np.array([0.2, 0.26, 0.22, 0.13, 0.39, 0.42, 0.53])
    p.girth = np.array([0.41, 0.33, 0.38, 0.0, 0.11, 0.17, 0.08])
    q = PosePacket.decode(p.encode())
    np.testing.assert_allclose(q.fit, p.fit, atol=1e-4)
    np.testing.assert_allclose(q.girth, p.girth, atol=1e-4)
    d = p.to_dict()
    del d["fit"], d["girth"]
    q = PosePacket.decode(json.dumps(d).encode())
    assert q.fit.shape == (0,) and q.girth.shape == (0,)
