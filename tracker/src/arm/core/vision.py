"""One vision step of the tracker: pose, with segmentation inference overlapping it (T-84)."""

from __future__ import annotations

import time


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
