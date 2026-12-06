"""M3 (D-19): pose streaming to Unity (``arm.service``)."""

import json
import socket
from functools import cache

import numpy as np
import pytest

from arm.config import Config
from arm.core import quat
from arm.core.bridge import MAX_DATAGRAM, PosePacket, PoseSender
from arm.core.frame_mmap import FLAG_LABELS, FLAG_MASK, FrameMmapReader
from arm.core.landmarks import LandmarkModel, Landmarks
from arm.core.placement import Placer
from arm.core.retarget import Retargeter
from arm.core.rig_gltf import load_body_rig
from arm.core.synthetic import SyntheticCamera
from arm.service.cli import build_parser
from arm.service.stream import PoseSolver, run_stream
from tests.conftest import ASSETS, ROOT


@cache
def rig():
    return load_body_rig(ASSETS)


@cache
def fixture():
    return json.loads((ROOT / "fixtures/synthetic/random_200.json").read_text())


def _root(pkt):
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = quat.to_matrix(pkt.root_q), pkt.root_p
    return m


def test_solver_matches_retarget_and_placement():
    """First frame (filters pass it through): packet = Retargeter + Placer outputs."""
    k = SyntheticCamera.from_dict(fixture()["camera"]).intrinsics
    lm = Landmarks.from_dict(fixture()["frames"][0])
    pkt = PosePacket.decode(PoseSolver(Config(), rig(), k)(5, 166.7, lm).encode())
    q = Retargeter(rig()).solve(lm)
    pl = Placer(LandmarkModel(rig()), k).place(q, lm)
    assert pkt.person and pkt.seq == 5 and pkt.t == pytest.approx(0.1667)
    np.testing.assert_allclose(pkt.rot, q, atol=1e-6)
    np.testing.assert_allclose(_root(pkt), pl.matrix_gl, atol=1e-5)
    np.testing.assert_allclose(pkt.cam, [k.width, k.height, k.fx, k.fy, k.cx, k.cy])


def test_solver_no_person_resets():
    k = SyntheticCamera.from_dict(fixture()["camera"]).intrinsics
    solver = PoseSolver(Config(), rig(), k)
    frames = fixture()["frames"]
    first = solver(0, 0.0, Landmarks.from_dict(frames[0]))
    assert first.facing and len(first.hands) in (0, 2, 4)  # D-24 gesture inputs
    empty = solver(1, 33.3, None)
    assert not empty.person and empty.seq == 1
    assert empty.hint == "no_person" and not empty.facing and len(empty.hands) == 0
    # after a gap the filter restarts: the next packet equals an unfiltered first frame
    lm = Landmarks.from_dict(frames[5])
    again = solver(2, 66.7, lm)
    np.testing.assert_allclose(again.rot, Retargeter(rig()).solve(lm), atol=1e-9)


def test_solver_body_fit_refits_the_placement_rig():
    """D-26: after enough frames the packet carries the lengths, and the placement model is
    rebuilt from them; with body_fit off neither happens."""
    k = SyntheticCamera.from_dict(fixture()["camera"]).intrinsics
    frames = [Landmarks.from_dict(f) for f in fixture()["frames"]]
    solver = PoseSolver(Config(), rig(), k)
    first_model = solver.placer.model
    for i, lm in enumerate(frames[:40]):
        pkt = solver(i, i * 33.3, lm)
    assert pkt.fit.shape == (7,) and np.all(pkt.fit > 0)
    assert solver.placer.model is not first_model
    cfg = Config()
    cfg.bridge.body_fit = False
    off = PoseSolver(cfg, rig(), k)
    model = off.placer.model
    for i, lm in enumerate(frames[:40]):
        pkt = off(i, i * 33.3, lm)
    assert pkt.fit.shape == (0,) and off.placer.model is model


def test_cli_parses_stream():
    a = build_parser().parse_args(["--set", "bridge.port=6000", "stream", "--source", "x.mp4",
                                   "--loop", "--max-frames", "9", "--no-frames",
                                   "--no-light"])  # fmt: skip
    assert a.cmd == "stream" and a.loop and a.max_frames == 9 and a.set == ["bridge.port=6000"]
    assert a.no_frames and a.no_light


def test_config_bridge_defaults_to_loopback():
    assert Config().bridge.host == "127.0.0.1"


needs_model = pytest.mark.skipif(
    not (ROOT / "models/pose_landmarker_full.task").is_file(), reason="models/ not downloaded"
)


@pytest.mark.slow
@needs_model
def test_stream_rendered_fixtures_end_to_end(tmp_path):
    """MediaPipe on the rendered fixtures -> UDP: one packet per frame, in order, and the
    raised arm is raised in the streamed pose (FK of the received packet)."""
    import cv2

    names = ("rest", "raise_r", "raise_l")
    for i, n in enumerate(names):  # image dir source, sorted by file name
        img = cv2.imread(str(ROOT / f"fixtures/rendered/{n}.jpg"))
        cv2.imwrite(str(tmp_path / f"{i:02d}_{n}.png"), img)
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(5.0)
    cfg = Config(assets_dir=str(ASSETS), models_dir=str(ROOT / "models"))
    ring_path = tmp_path / "ring" / "armirror.ring"
    ring_path.parent.mkdir()
    cfg.bridge.ring_path, cfg.bridge.ring_slots = str(ring_path), 2
    cfg.camera.hfov_deg = 2 * np.degrees(np.arctan(np.tan(np.radians(20)) * 1080 / 1440))
    try:
        with PoseSender("127.0.0.1", rx.getsockname()[1]) as tx:
            stats = run_stream(cfg, str(tmp_path), sender=tx, quiet=True)
            pkts = [PosePacket.decode(rx.recv(MAX_DATAGRAM)) for _ in names]
    finally:
        rx.close()
    assert stats.frames == stats.sent == stats.frames_written == 3 and stats.person_frames == 3
    # the ring holds the last frames, tagged with the same seq as their pose packets
    seq, _, px, flags = FrameMmapReader(ring_path).read()
    assert seq == pkts[-1].seq == 2
    assert stats.masks_written == 3 and flags == FLAG_MASK | FLAG_LABELS  # mask in alpha (M5)
    lab = FrameMmapReader(ring_path).read(labels=True)[4]  # person, clothes (D-26)
    assert lab.shape[2] == 2 and min(lab.shape[:2]) == 256
    assert lab[..., 0].max() > 200 and lab[..., 0].mean() < 0.5 * 255  # a person, not all
    assert lab[..., 1].max() > 200  # wearing clothes
    assert px[..., 3].max() > 128 and px[..., 3].mean() < 0.1 * 255  # face/hands, small area
    want = cv2.cvtColor(cv2.imread(str(tmp_path / "02_raise_l.png")), cv2.COLOR_BGR2RGB)
    np.testing.assert_array_equal(px[..., :3], want)  # unmirrored, row 0 = top
    assert FrameMmapReader(ring_path).read(seq=1) is not None
    assert [p.seq for p in pkts] == [0, 1, 2]
    r = rig()
    for name, p in zip(names, pkts, strict=True):
        assert p.person and p.names == list(r.names)
        assert p.light.shape == (4,) and p.light[:3].max() == pytest.approx(1.0, abs=1e-6)  # D-23
        assert 0.4 <= p.light[3] <= 1.8
        assert p.facing and len(p.hands) == 4  # both hands visible, facing the mirror (D-24)
        assert p.lm2d.shape == (99,) and 0 <= p.lm2d[0::3].min() and p.lm2d[0::3].max() <= 1  # D-25
        assert p.fit.shape == (0,)  # D-26: too few frames for an estimate yet
        P = r.joint_positions(p.rot, root=_root(p))  # renderer camera space, Y up
        assert -6 < P[r.idx("pelvis"), 2] < -1  # in front of the camera
        up = {s: P[r.idx(f"hand_{s}"), 1] > P[r.idx(f"upperarm_{s}"), 1] for s in "lr"}
        assert up == {"l": name == "raise_l", "r": name == "raise_r"}, name


def test_label_plane_matches_the_numpy_reference():
    """T-105: the OpenCV label plane equals the former numpy formula within rounding."""
    from arm.service.stream import person_clothes_labels

    rng = np.random.default_rng(5)
    bg, cl = (rng.random((9, 7)).astype(np.float32) for _ in range(2))
    bg[0, 0], cl[0, 0] = 1.0, 0.0
    old = np.stack([1.0 - bg, cl], -1)
    old = np.clip(old * 255.0 + 0.5, 0, 255).astype(np.uint8)
    got = person_clothes_labels(bg, cl)
    assert got.shape == (9, 7, 2) and got.dtype == np.uint8
    assert np.abs(got.astype(int) - old).max() <= 1 and tuple(got[0, 0]) == (0, 0)
