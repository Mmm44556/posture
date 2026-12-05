"""T-61: vision process A + watchdog: recovery after kill -9 within 3 s."""

import os
import signal
import time

import cv2
import pytest

from arm.config import Config
from arm.core.shm import FrameRing
from arm.core.vision import VisionProcess, Watchdog
from tests.conftest import ROOT

pytestmark = pytest.mark.slow
needs_model = pytest.mark.skipif(
    not (ROOT / "models/pose_landmarker_full.task").is_file(), reason="models/ not downloaded"
)


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("vclip") / "loop.mp4"
    f = cv2.resize(cv2.imread(str(ROOT / "fixtures/rendered/rest.jpg")), (360, 480))
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (360, 480))
    for _ in range(30):
        w.write(f)
    w.release()
    return path


def _wait_frame(ring, dog, after, timeout):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        dog.check()
        p = ring.wait(after, timeout=0.02)
        if p is not None:
            return p
    return None


@needs_model
def test_watchdog_restarts_killed_vision_process(clip):
    cfg = Config()
    cfg.models_dir = str(ROOT / "models")
    ring = FrameRing.create(480, 360, slots=3)
    vision = VisionProcess(ring, cfg, str(clip), realtime=True, loop=True)
    dog = Watchdog(vision, stale_s=1.0)
    vision.start()
    try:
        first = _wait_frame(ring, dog, 0, 30)
        assert first is not None and first.landmarks is not None
        old_pid = vision.pid
        time.sleep(0.3)
        seq = ring.latest_seq
        os.kill(old_pid, signal.SIGKILL)
        t_kill = time.monotonic()
        p = _wait_frame(ring, dog, seq, 10)
        recovered = time.monotonic() - t_kill
        assert p is not None, "no frame after the kill"
        assert vision.restarts == 1 and vision.pid != old_pid
        assert p.landmarks is not None
        assert recovered < 3.0, recovered
    finally:
        vision.stop()
        ring.close()


def test_watchdog_restarts_stalled_writer():
    """A writer that is alive but stops beating is restarted too (fake process object)."""

    class FakeVision:
        def __init__(self, ring):
            self.ring, self.restarts, self.started, self.killed = ring, 0, [], 0
            self.alive = True

        def kill(self):
            self.killed += 1

        def start(self, start_frame=0):
            self.started.append(start_frame)
            self.ring.beat()

    import numpy as np

    ring = FrameRing.create(8, 8, slots=2, lossless=True)
    try:
        v = FakeVision(ring)
        v.start()
        dog = Watchdog(v, stale_s=0.05, startup_s=0.2)
        assert not dog.check()  # fresh
        for i in range(3):
            if i == 2:
                ring.read_next(0)
            ring.write(i, 0.0, np.zeros((8, 8, 3), np.uint8), timeout=0.01)
        time.sleep(0.1)
        assert dog.check()  # stalled -> restart, resuming after the consumed frame
        assert v.killed == 1 and v.started == [0, 1]
        assert ring.latest_seq == 1
        v.alive = False  # dies again at once: no restart within min_interval_s
        assert not dog.check() and v.killed == 1
        dog._last_restart -= dog.min_interval_s
        assert dog.check() and v.killed == 2
    finally:
        ring.close()
