"""Vision process A (SPEC 2): FrameSource -> pose -> segmentation -> ``FrameRing``.

``VisionProcess`` starts the worker (``spawn`` context) and ``Watchdog`` restarts it when it
dies or stops beating. A finite source sets ``eos`` on the ring when it ends. In lossless
mode a restart resumes from the frame after the last one the reader consumed (the pose
tracker restarts cold, so poses right after a restart may differ slightly).
"""

from __future__ import annotations

import multiprocessing as mp
import os
import time
from dataclasses import dataclass

from arm.config import Config
from arm.core.shm import FrameRing


def vision_step(pose, seg, rgb, ts: float, frame_id: int, probs_out: dict | None = None,
                extra: tuple[int, ...] = ()):  # fmt: skip
    """Pose and segmentation of one frame, segmentation inference overlapping pose (T-84).
    Returns (landmarks or None, occluders (H,W) float32, timings ms: pose, segment, vision).
    ``vision`` is the wall time of both; ``segment`` is the inference + assembly time.
    ``probs_out`` receives the work-resolution class probabilities (``extra`` classes too)."""
    t0 = time.perf_counter()
    fut = seg.submit(rgb, ts, extra) if extra else seg.submit(rgb, ts)
    lm = pose.process(rgb, ts, frame_id)
    t_pose = (time.perf_counter() - t0) * 1000
    probs = fut.result()
    if probs_out is not None:
        probs_out.update(probs)
    t = time.perf_counter()
    occ = seg.assemble(probs, rgb.shape[:2], *((lm.image, lm.visibility) if lm else ()))
    t_end = time.perf_counter()
    t_seg = seg.last_run_ms + (t_end - t) * 1000
    return lm, occ, {"pose": t_pose, "segment": t_seg, "vision": (t_end - t0) * 1000}


def vision_main(ring: FrameRing, cfg: Config, source: str, start_frame: int = 0,
                realtime: bool = False, loop: bool = False) -> None:  # fmt: skip
    """Worker entry point (runs in process A)."""
    from arm.core.capture import ReconnectingSource, open_source
    from arm.core.pose import MediaPipePose
    from arm.core.segment import Segmenter

    pid = os.getpid()
    ring.beat(pid)
    c = cfg.camera
    src = open_source(source, width=c.width, height=c.height, fps=c.fps, loop=loop,
                      realtime=realtime, reconnect=True)  # fmt: skip
    live = isinstance(src, ReconnectingSource)
    pose = MediaPipePose(cfg.models_dir, cfg.pose.model, cfg.pose.num_poses,
                         cfg.pose.lock_lost_frames)  # fmt: skip
    seg = Segmenter(cfg.models_dir)
    try:
        for _ in range(start_frame):  # resume a finite source after a restart
            if src.read() is None:
                break
            ring.beat()
        i = 0
        while not ring.closed:
            fr = src.read()
            if fr is None:
                if live:  # camera dropped out: keep the heartbeat, retry (T-82)
                    ring.beat()
                    time.sleep(0.01)
                    continue
                break  # end of a finite source
            _, ts, rgb = fr
            fid = start_frame + i
            i += 1
            lm, occ, timings = vision_step(pose, seg, rgb, ts, fid)
            if ring.write(fid, ts, rgb, lm, occ, timings) < 0:
                return  # closed while waiting
        if not ring.closed:
            ring.set_eos()
    finally:
        pose.close()
        seg.close()
        src.close()
        ring.close()


class VisionProcess:
    """Owns process A. ``start(start_frame)``, ``kill()``, ``stop()``, ``alive``."""

    def __init__(self, ring: FrameRing, cfg: Config, source: str, realtime: bool = False,
                 loop: bool = False, ctx=None):  # fmt: skip
        self.ring, self.cfg, self.source = ring, cfg, source
        self.realtime, self.loop = realtime, loop
        self.ctx = ctx or mp.get_context("spawn")
        self.proc: mp.Process | None = None
        self.restarts = 0

    def start(self, start_frame: int = 0) -> None:
        self.ring.beat()  # grace period starts now
        self.proc = self.ctx.Process(
            target=vision_main, name="arm-vision", daemon=True,
            args=(self.ring, self.cfg, self.source, start_frame, self.realtime, self.loop),
        )  # fmt: skip
        self.proc.start()

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.is_alive()

    @property
    def pid(self) -> int | None:
        return None if self.proc is None else self.proc.pid

    def kill(self) -> None:
        if self.proc is not None and self.proc.is_alive():
            self.proc.kill()
        if self.proc is not None:
            self.proc.join(2.0)

    def stop(self, timeout: float = 3.0) -> None:
        self.ring.close_writer()
        if self.proc is not None:
            self.proc.join(timeout)
        self.kill()


@dataclass
class Watchdog:
    """Restart process A when it died (before the end of its source) or its heartbeat is
    older than ``stale_s``. ``startup_s`` covers model loading after a (re)start."""

    vision: VisionProcess
    stale_s: float = 1.0
    startup_s: float = 15.0
    min_interval_s: float = 1.0  # between restarts (a worker that dies at once is not spun)
    _started: float = 0.0
    _last_restart: float = -1e9

    def __post_init__(self):
        self._started = time.monotonic()

    def check(self) -> bool:
        """Call regularly from process B; True when a restart happened (show 'reconnecting')."""
        ring, v = self.vision.ring, self.vision
        if ring.eos_seq >= 0:
            return False
        now = time.monotonic()
        dead = not v.alive
        published = ring.latest_seq > 0 and ring.heartbeat > self._started
        limit = self.stale_s if published else self.startup_s
        if not dead and now - ring.heartbeat < limit:
            return False
        if now - self._last_restart < self.min_interval_s:
            return False
        self._last_restart = now
        v.kill()
        # lossless: seq s carries source frame s-1, so resume at frame index = consumed seq
        v.start(ring.rewind_to_consumed() if ring.lossless else 0)
        v.restarts += 1
        self._started = time.monotonic()
        return True
