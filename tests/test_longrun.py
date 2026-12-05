"""T-82: resource monitor, camera reconnect, exception recovery, short soak."""

import os

import cv2
import numpy as np
import pytest

from arm.config import Config
from arm.core.capture import CameraUnavailableError, ReconnectingSource
from arm.core.monitor import ResourceMonitor, footprint_bytes, growth, memory_bytes, rss_bytes
from tests.conftest import ASSETS, ROOT

needs_model = pytest.mark.skipif(
    not (ROOT / "models/pose_landmarker_full.task").is_file(), reason="models/ not downloaded"
)


def test_rss_and_growth():
    r = rss_bytes()
    assert r is not None and r > 10 * 2**20  # a Python process with numpy: > 10 MB
    assert rss_bytes(2**22 + 12345) is None  # no such process
    samples = [{"t": t, "x": 100.0 + (t >= 50) * 4} for t in range(0, 100, 5)]
    assert growth(samples, "x", warmup_s=10, window_s=20) == pytest.approx(0.04)
    assert growth([{"t": 0, "x": 1}], "x", 0, 1) is None


def test_memory_metric_tracks_allocation():
    """footprint (macOS) / RSS (elsewhere) sees a 200 MB allocation and its release."""
    import sys

    import numpy as np

    if sys.platform == "darwin":
        assert footprint_bytes() is not None and footprint_bytes(2**22 + 12345) is None
    else:
        assert footprint_bytes() is None
    before = memory_bytes()
    a = np.ones(200 * 2**20, np.uint8)  # touched pages
    during = memory_bytes()
    assert during - before > 150 * 2**20
    del a
    assert memory_bytes() - before < 50 * 2**20  # released memory leaves the metric
    assert memory_bytes(2**22 + 12345) is None


def test_monitor_samples_named_processes():
    mon = ResourceMonitor(lambda: {"me": os.getpid(), "gone": None}, interval_s=0.05).start()
    import time

    time.sleep(0.2)
    mon.stop()
    assert len(mon.samples) >= 3
    assert all(s["me"] > 0 and s["gone"] is None and s["total"] == s["me"] for s in mon.samples)
    assert all(s["rss_me"] > 0 for s in mon.samples)


class _FakeCam:
    """Yields ``n`` frames, then fails (unplugged)."""

    def __init__(self, n, tag):
        self.n, self.tag, self.i, self.closed = n, tag, 0, False
        self.width, self.height = 8, 6

    def read(self):
        if self.i >= self.n:
            return None
        self.i += 1
        return self.i - 1, self.i * 33.0, np.full((6, 8, 3), self.tag, np.uint8)

    def close(self):
        self.closed = True


def test_reconnecting_source_survives_dropouts():
    opened = []
    plan = iter([3, "fail", "fail", 2, 4])  # first source, 2 failed reopen attempts, ...

    def open_fn():
        n = next(plan)
        if n == "fail":
            raise CameraUnavailableError("unplugged")
        cam = _FakeCam(n, len(opened))
        opened.append(cam)
        return cam

    src = ReconnectingSource(open_fn, retry_s=0.0)
    frames, nones = [], 0
    while len(frames) < 9 and nones < 50:
        fr = src.read()
        if fr is None:
            nones += 1
            continue
        frames.append(fr)
    assert len(frames) == 9
    ids = [f[0] for f in frames]
    ts = [f[1] for f in frames]
    assert ids == list(range(9)) and all(b > a for a, b in zip(ts, ts[1:], strict=False))
    assert [int(f[2][0, 0, 0]) for f in frames] == [0, 0, 0, 1, 1, 2, 2, 2, 2]
    assert src.reconnects == 2 and src.disconnects >= 2
    assert all(c.closed for c in opened[:2])
    with pytest.raises(TypeError):
        iter(src)


def _clip(tmp_path, n=10):
    path = tmp_path / "loop.mp4"
    f = cv2.resize(cv2.imread(str(ROOT / "fixtures/rendered/rest.jpg")), (270, 360))
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (270, 360))
    for _ in range(n):
        w.write(f)
    w.release()
    return path


@pytest.mark.gpu
@pytest.mark.slow
@needs_model
def test_app_recovers_from_exceptions(tmp_path, monkeypatch):
    """The app stage raising for 35 frames: frames still shown (camera only), the pipeline
    is rebuilt once after 30 consecutive errors, then frames render normally again."""
    from arm.tryon import window
    from arm.tryon.app import TryOnPipeline
    from arm.tryon.soak import NullDisplay

    calls = {"n": 0}
    real = TryOnPipeline.step_packet

    def flaky(self, pkt):
        calls["n"] += 1
        if calls["n"] <= 35:
            raise RuntimeError("boom")
        return real(self, pkt)

    monkeypatch.setattr(TryOnPipeline, "step_packet", flaky)
    cfg = Config()
    cfg.assets_dir, cfg.models_dir = str(ASSETS), str(ROOT / "models")
    disp = NullDisplay()
    app = window.MirrorApp(cfg, str(_clip(tmp_path)), disp)
    stats = app.run(max_frames=40, max_seconds=180)
    assert stats.frames == 40 and disp.frames >= 40
    assert stats.errors == 35 and stats.rebuilds == 1


@pytest.mark.gpu
@pytest.mark.slow
@needs_model
def test_short_soak_reports_memory(tmp_path):
    from arm.tryon.soak import run_soak

    cfg = Config()
    cfg.assets_dir, cfg.models_dir = str(ASSETS), str(ROOT / "models")
    rep = run_soak(cfg, str(_clip(tmp_path)), seconds=25, out=tmp_path / "soak.json",
                   interval_s=2.0)  # fmt: skip
    assert rep["frames"] > 5 and rep["errors"] == 0
    assert len(rep["samples"]) >= 8
    assert all(s["app"] and s["vision"] for s in rep["samples"][2:-1])
    assert rep["growth"]["total"] is not None
