"""Streaming to Unity: source -> pose -> One Euro -> retarget -> placement -> UDP (M3), and the
camera frame -> file mmap ring (M4) with the occluder mask (hair, face, hands) in its alpha
(M5; segmentation overlaps pose estimation, ``arm.core.vision.vision_step``).

Tracking and retargeting run on the unmirrored camera image; mirroring is Unity's job, at
display only. ``seq`` is the source frame id and ``t`` its timestamp. Each frame is written to
the ring *before* its pose packet is sent, so when Unity applies pose ``seq`` the frame with
the same ``seq`` is already in the ring.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

import numpy as np

from arm.config import Config
from arm.core.bodyfit import BodyFitEstimator, fit_rig, fitted_model
from arm.core.bridge import PosePacket, PoseSender, make_packet
from arm.core.capture import CameraIntrinsics, open_source
from arm.core.filters import LandmarkSmoother
from arm.core.frame_mmap import FrameMmapWriter
from arm.core.gestures import facing_camera, hand_points
from arm.core.guidance import standing_hint
from arm.core.landmarks import LandmarkModel, Landmarks
from arm.core.placement import Placer
from arm.core.retarget import Retargeter
from arm.core.rig import Rig
from arm.core.segment import occluder_alpha


def camera_intrinsics(cfg: Config, width: int, height: int) -> CameraIntrinsics:
    """Calibrated intrinsics if configured, else estimated from ``camera.hfov_deg``."""
    if cfg.camera.intrinsics_path:
        return CameraIntrinsics.load(cfg.camera.intrinsics_path).scaled(width, height)
    return CameraIntrinsics.from_hfov(width, height, cfg.camera.hfov_deg)


class PoseSolver:
    """Landmarks of one frame -> ``PosePacket`` (filter, retarget, place). No vision model."""

    def __init__(self, cfg: Config, rig: Rig, intrinsics: CameraIntrinsics):
        self.names = list(rig.names)
        self.smoother = LandmarkSmoother(cfg)
        self.retarget = Retargeter(rig)
        self.placer = Placer(LandmarkModel(rig), intrinsics)
        self.rig = rig
        self.fit = BodyFitEstimator(rig, cfg.pose.model) if cfg.bridge.body_fit else None
        self._fit_used: np.ndarray | None = None  # lengths the placement rig was built with
        self.last_placement = None
        k = intrinsics
        self.cam = np.array([k.width, k.height, k.fx, k.fy, k.cx, k.cy], np.float64)

    def _refit(self) -> None:
        """Rebuild the placement rig when the estimated lengths moved by more than 5 mm."""
        ln = self.fit.lengths()
        if ln is None:
            return
        v = np.array(list(ln.values()))
        if self._fit_used is None or np.max(np.abs(v - self._fit_used)) > 0.005:
            self._fit_used = v
            self.placer.model = fitted_model(fit_rig(self.rig, ln), self.rig)

    def add_widths(self, lm: Landmarks | None, person: np.ndarray, fx: float) -> None:
        """Silhouette widths of this frame (``person``: (h,w) probability; ``fx`` in its
        pixels) at the depth of the last placement."""
        if self.fit is not None and lm is not None and self.last_placement is not None:
            self.fit.add_widths(lm, person, float(self.last_placement.t[2]), fx)

    def __call__(self, frame_id: int, timestamp_ms: float, lm: Landmarks | None) -> PosePacket:
        if self.fit is not None:
            self.fit.add_lengths(lm, timestamp_ms)
            self._refit()
        if lm is None:
            self.last_placement = None
            self.smoother.reset()
            pkt = make_packet(frame_id, timestamp_ms, self.names, None, None, self.cam)
            pkt.hint = standing_hint(None, mirror=False) or ""
            return pkt
        raw = lm
        lm = self.smoother(lm)
        q = self.retarget.solve(lm)
        placement = self.placer.place(q, lm)
        self.last_placement = placement
        root = None if placement is None else placement.matrix_gl
        pkt = make_packet(frame_id, timestamp_ms, self.names, q, root, self.cam)
        # gesture menu / guidance inputs from the raw landmarks, as the Python app (D-24)
        pts = hand_points(raw, mirror=False)
        pkt.hands = np.concatenate(pts) if pts else np.zeros(0)
        pkt.facing = facing_camera(raw)
        pkt.hint = standing_hint(raw, mirror=False) or ""
        pkt.lm2d = np.column_stack([raw.image[:, :2], raw.visibility]).ravel()  # overlay (D-25)
        if self.fit is not None:  # body fit (D-26)
            pkt.fit, pkt.girth = self.fit.arrays()
        return pkt


@dataclass
class StreamStats:
    frames: int = 0
    person_frames: int = 0
    sent: int = 0
    dropped: int = 0
    frames_written: int = 0
    masks_written: int = 0
    seconds: float = 0.0

    def to_dict(self) -> dict:
        fps = self.frames / self.seconds if self.seconds > 0 else 0.0
        return {"frames": self.frames, "person_frames": self.person_frames, "sent": self.sent,
                "dropped": self.dropped, "frames_written": self.frames_written,
                "masks_written": self.masks_written,
                "fps": round(fps, 1)}  # fmt: skip


def run_stream(cfg: Config, source: str, *, loop: bool = False, realtime: bool = True,
               max_frames: int | None = None, sender: PoseSender | None = None,
               quiet: bool = False) -> StreamStats:  # fmt: skip
    """Stream a webcam / video / image directory to Unity until the source ends (or Ctrl-C)."""
    from arm.core.lighting import LightEstimator
    from arm.core.pose import MediaPipePose
    from arm.core.rig_gltf import load_body_rig
    from arm.core.segment import BACKGROUND, CLOTHES, Segmenter
    from arm.core.vision import vision_step

    rig = load_body_rig(cfg.assets_dir)
    src = open_source(source, width=cfg.camera.width, height=cfg.camera.height,
                      fps=cfg.camera.fps, loop=loop, realtime=realtime)  # fmt: skip
    own_sender = sender is None
    sender = sender or PoseSender(cfg.bridge.host, cfg.bridge.port)
    pose = MediaPipePose(cfg.models_dir, cfg.pose.model, cfg.pose.num_poses,
                         cfg.pose.lock_lost_frames)  # fmt: skip
    seg = Segmenter(cfg.models_dir) if cfg.bridge.frames and cfg.bridge.mask else None
    light = LightEstimator() if cfg.bridge.light else None
    solver: PoseSolver | None = None
    ring: FrameMmapWriter | None = None
    stats = StreamStats()
    t0 = last_print = time.monotonic()
    try:
        while max_frames is None or stats.frames < max_frames:
            frame = src.read()
            if frame is None:
                break
            fid, ts, rgb = frame
            if solver is None:
                solver = PoseSolver(cfg, rig, camera_intrinsics(cfg, rgb.shape[1], rgb.shape[0]))
                if cfg.bridge.frames:
                    lab = None
                    if seg is not None and cfg.bridge.labels:
                        lh, lw = seg.work_shape(*rgb.shape[:2])
                        lab = (lw, lh)
                    ring = FrameMmapWriter(cfg.bridge.ring_path, rgb.shape[1], rgb.shape[0],
                                           cfg.bridge.ring_slots, lab)  # fmt: skip
            alpha = labels = None
            if seg is not None:
                probs: dict = {}
                lm, occ, _ = vision_step(pose, seg, rgb, ts, fid, probs, (BACKGROUND, CLOTHES))
                alpha = occluder_alpha(occ, cfg.bridge.mask_feather_px)
                if ring is not None and ring.labels is not None:  # person, clothes (D-26)
                    labels = np.stack([1.0 - probs[BACKGROUND], probs[CLOTHES]], -1)
                    labels = np.clip(labels * 255.0 + 0.5, 0, 255).astype(np.uint8)
            else:
                lm = pose.process(rgb, ts, fid)
            if seg is not None and lm is not None:  # widths at the previous frame's depth
                person = 1.0 - probs[BACKGROUND]
                solver.add_widths(lm, person, solver.cam[2] * person.shape[1] / rgb.shape[1])
            pkt = solver(fid, ts, lm)
            if light is not None:  # whole frame, like the Python app (T-52)
                st = light.update(rgb)
                pkt.light = np.array([*st.color, st.intensity], np.float64)
            if ring is not None:  # frame first, then its pose (same seq)
                ring.write(fid, ts, rgb, alpha, labels)
                stats.frames_written += 1
                stats.masks_written += int(alpha is not None)
            sender.send(pkt)
            stats.frames += 1
            stats.person_frames += int(pkt.person)
            now = time.monotonic()
            if not quiet and now - last_print >= 1.0:
                last_print = now
                stats.seconds, stats.sent, stats.dropped = now - t0, sender.sent, sender.dropped
                print(f"[arm-tracker] {stats.to_dict()}", file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        stats.seconds = time.monotonic() - t0
        stats.sent, stats.dropped = sender.sent, sender.dropped
        pose.close()
        if seg is not None:
            seg.close()
        src.close()
        if ring is not None:
            ring.close()
        if own_sender:
            sender.close()
    return stats
