"""T-61: FrameRing (SharedMemory ring buffer): overwrite, latest, ordered/lossless, no tearing."""

import multiprocessing as mp
import threading
import time

import numpy as np
import pytest

from arm.core.landmarks import Landmarks
from arm.core.shm import FrameRing

H, W = 48, 64


def _frame(v: int, h: int = H, w: int = W) -> np.ndarray:
    return np.full((h, w, 3), v % 256, np.uint8)


def _lm(v: float) -> Landmarks:
    return Landmarks(np.full((33, 3), v), np.full((33, 3), v + 0.5), np.full(33, 0.9), v, int(v))


@pytest.fixture
def ring():
    r = FrameRing.create(H, W, slots=3)
    yield r
    r.close()


def test_roundtrip(ring):
    occ = np.linspace(0, 1, H * W, dtype=np.float32).reshape(H, W)
    seq = ring.write(
        7, 233.5, _frame(9), _lm(3.0), occ, {"pose": 12.0, "segment": 1.5, "vision": 12.5}
    )
    p = ring.read_latest()
    assert (p.seq, p.frame_id, p.timestamp_ms) == (seq, 7, 233.5) == (1, 7, 233.5)
    assert (p.image == 9).all()
    np.testing.assert_array_equal(p.landmarks.world, 3.0)
    np.testing.assert_array_equal(p.landmarks.image, 3.5)
    np.testing.assert_allclose(p.occluders, occ, atol=0.5 / 255 + 1e-6)
    assert p.timings_ms == {"pose": 12.0, "segment": 1.5, "vision": 12.5}
    ring.write(8, 240.0, _frame(1))
    q = ring.read_latest(p.seq)
    assert q.landmarks is None and q.occluders is None


def test_latest_and_overwrite(ring):
    for i in range(1, 8):  # 7 frames into 3 slots
        ring.write(i, i * 10.0, _frame(i))
    p = ring.read_latest()
    assert p.seq == 7 and p.frame_id == 7 and (p.image == 7).all()
    assert ring.read_latest(after_seq=7) is None  # nothing newer
    assert ring.read_next(1) is None  # seq 2 was overwritten
    assert ring.read_next(5).frame_id == 6  # still in the ring
    assert ring.consumed_seq == 7


def test_read_returns_copies(ring):
    ring.write(1, 0.0, _frame(5))
    p = ring.read_latest()
    for i in range(2, 6):
        ring.write(i, 0.0, _frame(100 + i))
    assert (p.image == 5).all()


def test_lossless_writer_waits_for_reader():
    r = FrameRing.create(H, W, slots=2, lossless=True)
    try:
        assert r.write(0, 0.0, _frame(0)) == 1
        assert r.write(1, 1.0, _frame(1)) == 2
        assert r.write(2, 2.0, _frame(2), timeout=0.05) == -1  # would overwrite unread seq 1
        got = []

        def reader():
            seq = 0
            while len(got) < 6:
                p = r.wait(seq, timeout=2.0)
                assert p is not None
                got.append(p.frame_id)
                seq = p.seq
                time.sleep(0.002)

        t = threading.Thread(target=reader)
        t.start()
        for i in range(2, 6):
            assert r.write(i, float(i), _frame(i), timeout=2.0) > 0
        t.join(5)
        assert got == list(range(6))  # in order, nothing skipped
    finally:
        r.close()


def test_rewind_and_eos(ring):
    for i in range(3):
        ring.write(i, 0.0, _frame(i))
    assert ring.read_next(0).seq == 1
    ring.set_eos()
    assert ring.eos_seq == 3
    assert ring.rewind_to_consumed() == 1
    assert ring.latest_seq == 1 and ring.eos_seq == -1
    assert ring.read_next(1) is None  # unread frames dropped, to be re-published
    assert ring.write(1, 0.0, _frame(42)) == 2
    assert (ring.read_next(1).image == 42).all()


def _writer(ring: FrameRing, n: int) -> None:
    for i in range(1, n + 1):
        ring.write(i, float(i), _frame(i, ring.height, ring.width), _lm(float(i)),
                   np.full((ring.height, ring.width), (i % 256) / 255, np.float32))  # fmt: skip
    ring.set_eos()
    ring.close()


def test_no_tearing_across_processes():
    """A writer process publishes as fast as it can into 2 slots; every frame the reader gets
    is internally consistent (image, mask and landmarks all from the same write)."""
    h, w, n = 360, 640, 400
    ring = FrameRing.create(h, w, slots=2)
    proc = mp.get_context("spawn").Process(target=_writer, args=(ring, n))
    proc.start()
    seen, seq = [], 0
    try:
        t0 = time.monotonic()
        while ring.eos_seq < 0 and time.monotonic() - t0 < 60:
            p = ring.read_latest(seq)
            if p is None:
                continue
            seq = p.seq
            v = p.frame_id % 256
            assert p.frame_id == p.seq
            assert (p.image == v).all()
            assert np.allclose(p.occluders, v / 255, atol=1e-3)
            np.testing.assert_array_equal(p.landmarks.world, float(p.frame_id))
            seen.append(p.frame_id)
        proc.join(10)
    finally:
        ring.close()
    assert proc.exitcode == 0
    assert len(seen) > 10 and seen == sorted(seen)  # read many, never backwards
