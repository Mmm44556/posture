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
from collections.abc import Callable
from dataclasses import dataclass

import cv2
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

# Per-frame stage timings (ms) reported to ``run_stream(on_frame=...)`` (T-101). ``vision`` is
# the wall time of pose + segmentation, which overlap (``pose`` and ``segment`` are each part of
# it); ``filter`` .. ``packet`` are the PoseSolver's parts; ``face`` the face model (``--face``,
# D-28); ``send`` both packets; ``total`` is the whole frame.
STAGES = ("read", "pose", "segment", "vision", "mask", "widths", "bodyfit", "filter", "retarget",
          "placement", "packet", "light", "face", "ring", "send", "total")  # fmt: skip


FrameCallback = Callable[[dict[str, float]], None]


def person_clothes_labels(background: np.ndarray, clothes: np.ndarray) -> np.ndarray:
    """Label plane (h,w,2) uint8 for the ring: person = 1 - background, clothes; x255, rounded
    to nearest and saturated (``background``/``clothes``: (h,w) float32 probabilities in [0,1])."""
    return cv2.merge([cv2.convertScaleAbs(background, alpha=-255.0, beta=255.0),
                      cv2.convertScaleAbs(clothes, alpha=255.0)])  # fmt: skip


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
        self.timings: dict[str, float] = {}  # ms of the last call: bodyfit, filter, ... (T-101)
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
        tm = self.timings
        tm.clear()
        t = time.perf_counter()
        if self.fit is not None:
            self.fit.add_lengths(lm, timestamp_ms)
            self._refit()
        t = _lap(tm, "bodyfit", t)
        if lm is None:
            self.last_placement = None
            self.smoother.reset()
            pkt = make_packet(frame_id, timestamp_ms, self.names, None, None, self.cam)
            pkt.hint = standing_hint(None, mirror=False) or ""
            _lap(tm, "packet", t)
            return pkt
        raw = lm
        lm = self.smoother(lm)
        t = _lap(tm, "filter", t)
        q = self.retarget.solve(lm)
        t = _lap(tm, "retarget", t)
        placement = self.placer.place(q, lm)
        t = _lap(tm, "placement", t)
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
        _lap(tm, "packet", t)
        return pkt


def _lap(timings: dict[str, float], name: str, t0: float) -> float:
    """Add the ms since ``t0`` to ``timings[name]``; returns now (the next lap's start)."""
    t = time.perf_counter()
    timings[name] = timings.get(name, 0.0) + (t - t0) * 1000.0
    return t


@dataclass
class StreamStats:
    frames: int = 0
    person_frames: int = 0
    sent: int = 0
    dropped: int = 0
    frames_written: int = 0
    masks_written: int = 0
    face_frames: int = 0  # frames with a face (``--face``)
    seconds: float = 0.0
    width: int = 0  # source frame size, set on the first frame
    height: int = 0

    def to_dict(self) -> dict:
        fps = self.frames / self.seconds if self.seconds > 0 else 0.0
        return {"frames": self.frames, "person_frames": self.person_frames, "sent": self.sent,
                "dropped": self.dropped, "frames_written": self.frames_written,
                "masks_written": self.masks_written, "face_frames": self.face_frames,
                "fps": round(fps, 1)}  # fmt: skip


def run_stream(cfg: Config, source: str, *, loop: bool = False, realtime: bool = True,
               max_frames: int | None = None, sender: PoseSender | None = None,
               quiet: bool = False,
               on_frame: FrameCallback | None = None) -> StreamStats:  # fmt: skip
    """Stream a webcam / video / image directory to Unity until the source ends (or Ctrl-C).
    ``on_frame`` receives each frame's stage timings in ms (keys of ``STAGES``; stages that did
    not run are absent), e.g. for ``tools/bench.py``."""
    from arm.core.face import MediaPipeFace, make_face_packet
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
    face = MediaPipeFace(cfg.models_dir) if cfg.bridge.face else None
    face_tx = PoseSender(cfg.bridge.host, cfg.bridge.face_port) if face is not None else None
    solver: PoseSolver | None = None
    ring: FrameMmapWriter | None = None
    stats = StreamStats()
    t0 = last_print = time.monotonic()
    try:
        while max_frames is None or stats.frames < max_frames:
            tm: dict[str, float] = {}
            t_frame = t = time.perf_counter()
            frame = src.read()
            if frame is None:
                break
            fid, ts, rgb = frame
            t = _lap(tm, "read", t)
            if solver is None:
                stats.height, stats.width = rgb.shape[:2]
                solver = PoseSolver(cfg, rig, camera_intrinsics(cfg, rgb.shape[1], rgb.shape[0]))
                if cfg.bridge.frames:
                    lab = None
                    if seg is not None and cfg.bridge.labels:
                        lh, lw = seg.work_shape(*rgb.shape[:2])
                        lab = (lw, lh)
                    ring = FrameMmapWriter(cfg.bridge.ring_path, rgb.shape[1], rgb.shape[0],
                                           cfg.bridge.ring_slots, lab)  # fmt: skip
                    if not quiet:
                        print(f"[arm-tracker] ring {ring.path}", file=sys.stderr, flush=True)
                t = time.perf_counter()  # setup is not a stage
            alpha = labels = None
            if seg is not None:
                probs: dict = {}
                lm, occ, vt = vision_step(pose, seg, rgb, ts, fid, probs, (BACKGROUND, CLOTHES))
                tm.update(vt)
                t = time.perf_counter()
                alpha = occluder_alpha(occ, cfg.bridge.mask_feather_px)
                if ring is not None and ring.labels is not None:  # person, clothes (D-26)
                    labels = person_clothes_labels(probs[BACKGROUND], probs[CLOTHES])
                t = _lap(tm, "mask", t)
            else:
                lm = pose.process(rgb, ts, fid)
                t = _lap(tm, "pose", t)
                tm["vision"] = tm["pose"]
            if seg is not None and lm is not None:  # widths at the previous frame's depth
                person = 1.0 - probs[BACKGROUND]
                solver.add_widths(lm, person, solver.cam[2] * person.shape[1] / rgb.shape[1])
                t = _lap(tm, "widths", t)
            pkt = solver(fid, ts, lm)
            tm.update(solver.timings)
            t = time.perf_counter()
            if light is not None:  # whole frame, like the Python app (T-52)
                st = light.update(rgb)
                pkt.light = np.array([*st.color, st.intensity], np.float64)
                t = _lap(tm, "light", t)
            face_pkt = None
            if face is not None:  # face_tracking (D-28)
                face_pkt = make_face_packet(fid, ts, face.process(rgb, ts))
                stats.face_frames += int(face_pkt.face)
                t = _lap(tm, "face", t)
            if ring is not None:  # frame first, then its pose (same seq)
                ring.write(fid, ts, rgb, alpha, labels)
                stats.frames_written += 1
                stats.masks_written += int(alpha is not None)
                t = _lap(tm, "ring", t)
            sender.send(pkt)
            if face_pkt is not None:
                face_tx.send(face_pkt)
            _lap(tm, "send", t)
            tm["total"] = (time.perf_counter() - t_frame) * 1000.0
            if on_frame is not None:
                on_frame(tm)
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
        if face is not None:
            face.close()
            face_tx.close()
        if seg is not None:
            seg.close()
        src.close()
        if ring is not None:
            ring.close()
        if own_sender:
            sender.close()
    return stats
