"""SharedMemory ring buffer of ``FramePacket`` between vision (A) and app (B) processes (SPEC 2).

Layout (one ``SharedMemory`` block): a global header + ``slots`` fixed-size slots, each with
meta (seq, frame id, timestamp, timings), landmarks (33 x [world 3, image 3, visibility]),
the RGB frame (H,W,3 uint8) and the occluder mask (H,W uint8, 0..255).

Concurrency: one writer, one reader. Each slot has its own lock and the header has one;
the locks are POSIX semaphores, which are full memory barriers (needed on ARM, where plain
stores may be observed out of order by another process). The writer fills slot
``(seq-1) % slots`` under that slot's lock, then publishes ``latest = seq`` under the header
lock; a reader locks the slot and checks its seq, so it never sees a half-written frame.

Modes:
- realtime: the writer never waits; ``read_latest`` returns the newest frame (older ones are
  overwritten, frames may be skipped);
- lossless (headless runs): the writer waits until the reader has consumed far enough that no
  unread slot is overwritten; ``read_next`` returns frames in order.
"""

from __future__ import annotations

import multiprocessing as mp
import time
from dataclasses import dataclass, field
from multiprocessing import shared_memory

import numpy as np

from arm.core.landmarks import N_LANDMARKS, Landmarks

_H_LATEST, _H_CONSUMED, _H_EOS, _H_PID, _H_BEAT, _H_CLOSED = range(6)
_HEADER_BYTES = 64
_META = 8  # float64: seq, frame_id, ts, has_lm, has_mask, pose_ms, seg_ms, vision_ms
_LM = N_LANDMARKS * 7


@dataclass
class FramePacket:
    seq: int
    frame_id: int
    timestamp_ms: float
    image: np.ndarray  # (H,W,3) uint8 RGB, unmirrored
    landmarks: Landmarks | None
    occluders: np.ndarray | None  # (H,W) float32 in [0,1]
    timings_ms: dict[str, float] = field(default_factory=dict)


class FrameRing:
    """Create in the parent with ``FrameRing.create``; pass the object to a child process as
    a ``Process`` argument (it pickles to name + locks and re-attaches there)."""

    def __init__(self, name: str, height: int, width: int, slots: int, lossless: bool,
                 locks, create: bool):  # fmt: skip
        self.height, self.width, self.slots, self.lossless = height, width, slots, lossless
        self._locks = locks  # [header, slot0, slot1, ...]
        self._owner = create
        self.slot_bytes = _META * 8 + _LM * 8 + height * width * 4
        size = _HEADER_BYTES + slots * self.slot_bytes
        self.shm = shared_memory.SharedMemory(name=name, create=create, size=size if create else 0)
        buf = self.shm.buf
        self._header = np.ndarray((8,), np.float64, buf, 0)
        self._meta, self._lm, self._img, self._mask = [], [], [], []
        hw = height * width
        for i in range(slots):
            o = _HEADER_BYTES + i * self.slot_bytes
            self._meta.append(np.ndarray((_META,), np.float64, buf, o))
            o += _META * 8
            self._lm.append(np.ndarray((N_LANDMARKS, 7), np.float64, buf, o))
            o += _LM * 8
            self._img.append(np.ndarray((height, width, 3), np.uint8, buf, o))
            o += hw * 3
            self._mask.append(np.ndarray((height, width), np.uint8, buf, o))
        if create:
            self._header[:] = 0
            self._header[_H_EOS] = -1
            for m in self._meta:
                m[:] = 0

    @classmethod
    def create(cls, height: int, width: int, slots: int = 4, lossless: bool = False,
               ctx=None) -> FrameRing:  # fmt: skip
        if slots < 2:
            raise ValueError("need at least 2 slots")
        ctx = ctx or mp.get_context("spawn")
        locks = [ctx.Lock() for _ in range(slots + 1)]
        probe = shared_memory.SharedMemory(create=True, size=1)  # unique name
        name = probe.name
        probe.close()
        probe.unlink()
        return cls(name, height, width, slots, lossless, locks, create=True)

    def __getstate__(self):
        return (self.shm.name, self.height, self.width, self.slots, self.lossless, self._locks)

    def __setstate__(self, s):
        name, h, w, slots, lossless, locks = s
        self.__init__(name, h, w, slots, lossless, locks, create=False)

    # ---------------------------------------------------------------- header
    def _get(self, i: int) -> float:
        with self._locks[0]:
            return float(self._header[i])

    def _set(self, i: int, v: float) -> None:
        with self._locks[0]:
            self._header[i] = v

    @property
    def latest_seq(self) -> int:
        return int(self._get(_H_LATEST))

    @property
    def consumed_seq(self) -> int:
        return int(self._get(_H_CONSUMED))

    @property
    def eos_seq(self) -> int:
        """Seq of the last frame of a finite source, -1 while it is still running."""
        return int(self._get(_H_EOS))

    @property
    def heartbeat(self) -> float:
        """``time.monotonic()`` of the writer's last sign of life (system-wide clock)."""
        return self._get(_H_BEAT)

    @property
    def writer_pid(self) -> int:
        return int(self._get(_H_PID))

    @property
    def closed(self) -> bool:
        return bool(self._get(_H_CLOSED))

    def beat(self, pid: int | None = None) -> None:
        with self._locks[0]:
            self._header[_H_BEAT] = time.monotonic()
            if pid is not None:
                self._header[_H_PID] = pid

    def set_eos(self) -> None:
        with self._locks[0]:
            self._header[_H_EOS] = self._header[_H_LATEST]

    def clear_eos(self) -> None:
        self._set(_H_EOS, -1)

    def close_writer(self) -> None:
        """Ask the writer to stop (it checks ``closed``)."""
        self._set(_H_CLOSED, 1)

    def rewind_to_consumed(self) -> int:
        """Drop published-but-unread frames (call only while no writer runs): a restarted
        lossless writer then re-publishes them. Returns the consumed seq."""
        with self._locks[0]:
            c = int(self._header[_H_CONSUMED])
            self._header[_H_LATEST] = c
            self._header[_H_EOS] = -1
        for i, m in enumerate(self._meta):
            with self._locks[1 + i]:
                if int(m[0]) > c or m[0] < 0:
                    m[0] = 0
        return c

    def mark_consumed(self, seq: int) -> None:
        with self._locks[0]:
            self._header[_H_CONSUMED] = max(self._header[_H_CONSUMED], seq)

    # ---------------------------------------------------------------- writer
    def write(
        self,
        frame_id: int,
        timestamp_ms: float,
        image: np.ndarray,
        landmarks: Landmarks | None = None,
        occluders: np.ndarray | None = None,
        timings_ms: dict[str, float] | None = None,
        timeout: float | None = None,
    ) -> int:
        """Publish one frame and return its seq. Lossless mode waits for the reader (returns
        -1 on timeout or when the ring is closed)."""
        with self._locks[0]:
            seq = int(self._header[_H_LATEST]) + 1
        if self.lossless:
            t0 = time.monotonic()
            while self.consumed_seq < seq - self.slots:
                if self.closed or (timeout is not None and time.monotonic() - t0 > timeout):
                    return -1
                self.beat()
                time.sleep(0.0005)
        if image.shape != (self.height, self.width, 3):
            raise ValueError(f"image {image.shape} != ring ({self.height}, {self.width}, 3)")
        i = (seq - 1) % self.slots
        t = timings_ms or {}
        with self._locks[1 + i]:
            m = self._meta[i]
            m[0] = -seq  # being written
            np.copyto(self._img[i], image)
            if landmarks is not None:
                lm = self._lm[i]
                lm[:, 0:3] = landmarks.world
                lm[:, 3:6] = landmarks.image
                lm[:, 6] = landmarks.visibility
            if occluders is not None:
                np.copyto(self._mask[i], np.clip(occluders * 255.0 + 0.5, 0, 255).astype(np.uint8))
            m[1:] = [frame_id, timestamp_ms, landmarks is not None, occluders is not None,
                     t.get("pose", 0.0), t.get("segment", 0.0), t.get("vision", 0.0)]  # fmt: skip
            m[0] = seq
        with self._locks[0]:
            self._header[_H_LATEST] = seq
            self._header[_H_BEAT] = time.monotonic()
        return seq

    # ---------------------------------------------------------------- reader
    def _read(self, seq: int) -> FramePacket | None:
        if seq <= 0:
            return None
        i = (seq - 1) % self.slots
        with self._locks[1 + i]:
            m = self._meta[i]
            if int(m[0]) != seq:  # overwritten (or not yet written)
                return None
            lm = None
            if m[3]:
                a = self._lm[i]
                lm = Landmarks(a[:, 0:3].copy(), a[:, 3:6].copy(), a[:, 6].copy(),
                               float(m[2]), int(m[1]))  # fmt: skip
            occ = self._mask[i].astype(np.float32) / 255.0 if m[4] else None
            return FramePacket(seq, int(m[1]), float(m[2]), self._img[i].copy(), lm, occ,
                               {"pose": float(m[5]), "segment": float(m[6]),
                                "vision": float(m[7])})  # fmt: skip

    def read_latest(self, after_seq: int = 0) -> FramePacket | None:
        """Newest frame if it is newer than ``after_seq``, else None (marks it consumed)."""
        for _ in range(4):  # the slot may be overwritten between the two locks: retry
            seq = self.latest_seq
            if seq <= after_seq:
                return None
            p = self._read(seq)
            if p is not None:
                self.mark_consumed(seq)
                return p
        return None

    def read_next(self, after_seq: int) -> FramePacket | None:
        """Frame ``after_seq + 1`` if it is published (and not overwritten), else None."""
        if self.latest_seq <= after_seq:
            return None
        p = self._read(after_seq + 1)
        if p is not None:
            self.mark_consumed(p.seq)
        return p

    def wait(self, after_seq: int, timeout: float, ordered: bool | None = None,
             poll_s: float = 0.0005) -> FramePacket | None:  # fmt: skip
        """Block up to ``timeout`` s for a frame after ``after_seq`` (in order when lossless)."""
        ordered = self.lossless if ordered is None else ordered
        t0 = time.monotonic()
        while True:
            p = self.read_next(after_seq) if ordered else self.read_latest(after_seq)
            if p is not None or time.monotonic() - t0 >= timeout:
                return p
            time.sleep(poll_s)

    # ---------------------------------------------------------------- cleanup
    def close(self) -> None:
        self._header = self._meta = self._lm = self._img = self._mask = None  # release views
        try:
            self.shm.close()
        except BufferError:
            pass
        if self._owner:
            try:
                self.shm.unlink()
            except FileNotFoundError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()
