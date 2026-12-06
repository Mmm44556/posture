"""D-28: face landmarks for the face_tracking app (packet, stream wiring, model loading)."""

import json
import socket

import numpy as np
import pytest

from arm.config import Config
from arm.core.bridge import MAX_DATAGRAM, PoseSender
from arm.core.face import N_FACE, FacePacket, MediaPipeFace, make_face_packet
from arm.service.cli import build_parser
from tests.conftest import ASSETS, ROOT

needs_models = pytest.mark.skipif(
    not all((ROOT / "models" / f).is_file()
            for f in ("face_landmarker.task", "pose_landmarker_full.task")),
    reason="models/ not downloaded",
)  # fmt: skip


def _points(seed=0):
    return np.random.default_rng(seed).random((N_FACE, 3))


def test_packet_round_trip_and_rounding():
    p = make_face_packet(12, 400.0, _points())
    got = FacePacket.decode(p.encode())
    assert got.face and got.seq == 12 and got.t == pytest.approx(0.4)
    assert got.lm.shape == (N_FACE, 2)
    np.testing.assert_allclose(got.lm, _points()[:, :2], atol=5e-5)  # 4 decimals, x/y only
    d = json.loads(p.encode())
    assert d["kind"] == "face" and d["v"] == 1 and len(d["lm"]) == 2 * N_FACE


def test_no_face_is_empty():
    p = make_face_packet(3, 100.0, None)
    d = json.loads(p.encode())
    assert d["face"] is False and d["lm"] == []
    assert not FacePacket.decode(p.encode()).face


def test_worst_case_packet_fits_one_datagram():
    """Every coordinate negative with 4 decimals (the longest text), still one datagram."""
    p = FacePacket(2**31, 1e6, True, np.full((N_FACE, 2), -0.1234))
    assert len(p.encode()) <= MAX_DATAGRAM


def test_decode_rejects_other_packets():
    with pytest.raises(ValueError):
        FacePacket.decode(b'{"v":1,"seq":0,"t":0,"person":false}')  # a pose packet
    with pytest.raises(ValueError):
        FacePacket.decode(b'{"v":1,"kind":"face","seq":0,"t":0,"face":true,"lm":[0.1,0.2]}')


def test_cli_face_flag_and_config_default():
    assert build_parser().parse_args(["stream", "--face"]).face
    assert not Config().bridge.face and Config().bridge.face_port == 50556


@needs_models
def test_model_loads_and_finds_no_face_on_the_featureless_body():
    """The CC0 body has no facial features: the model runs and reports no face."""
    import cv2

    rgb = cv2.cvtColor(cv2.imread(str(ROOT / "fixtures/rendered/rest.jpg")), cv2.COLOR_BGR2RGB)
    with MediaPipeFace(ROOT / "models") as f:
        assert f.process(rgb, 0.0) is None
        assert f.process(rgb, 0.0) is None  # repeated timestamp is bumped, not rejected


class _FakeFace:
    """Stands in for MediaPipeFace: a face in odd frames only."""

    def __init__(self, *a, **k):
        self.calls = 0

    def process(self, rgb, ts):
        self.calls += 1
        return _points(self.calls) if self.calls % 2 else None

    def close(self):
        pass


@pytest.mark.slow
@needs_models
def test_stream_sends_face_packets_with_the_frame_seq(tmp_path, monkeypatch):
    import cv2

    import arm.core.face as face_mod
    from arm.service.stream import run_stream

    monkeypatch.setattr(face_mod, "MediaPipeFace", _FakeFace)
    for i in range(3):
        cv2.imwrite(
            str(tmp_path / f"{i:02d}.png"), cv2.imread(str(ROOT / "fixtures/rendered/rest.jpg"))
        )
    rx_face = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_face.bind(("127.0.0.1", 0))
    rx_face.settimeout(5.0)
    rx_pose = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_pose.bind(("127.0.0.1", 0))
    cfg = Config(assets_dir=str(ASSETS), models_dir=str(ROOT / "models"))
    cfg.bridge.face, cfg.bridge.face_port = True, rx_face.getsockname()[1]
    cfg.bridge.mask = False
    cfg.bridge.ring_path = str(tmp_path / "r.ring")
    timings = []
    try:
        with PoseSender("127.0.0.1", rx_pose.getsockname()[1]) as tx:
            stats = run_stream(cfg, str(tmp_path), sender=tx, quiet=True, on_frame=timings.append)
            pkts = [FacePacket.decode(rx_face.recv(MAX_DATAGRAM)) for _ in range(3)]
    finally:
        rx_face.close()
        rx_pose.close()
    assert [p.seq for p in pkts] == [0, 1, 2]
    assert [p.face for p in pkts] == [True, False, True] and stats.face_frames == 2
    np.testing.assert_allclose(pkts[0].lm, _points(1)[:, :2], atol=5e-5)
    assert all("face" in t for t in timings)
