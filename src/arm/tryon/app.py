"""Try-on application pipeline (SPEC 4.14). ``run_headless``: single-process synchronous run.

Per frame: read -> pose (MediaPipe + subject lock) -> One Euro filter -> segmentation
(occluders) -> retarget -> placement (solvePnP) -> skin + collision (Dresser) -> render ->
light estimate -> composite (mirror last) -> write. Each stage is timed; one JSON line per
frame goes to the log. Frames without a detected person pass the camera image through.
"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from arm.config import Config
from arm.core.capture import CameraIntrinsics, open_source
from arm.core.filters import OneEuroFilter, OneEuroParams
from arm.core.landmarks import LandmarkModel, Landmarks
from arm.core.placement import Placer
from arm.core.pose import MediaPipePose
from arm.core.retarget import Retargeter
from arm.core.segment import Segmenter
from arm.core.shm import FramePacket, FrameRing
from arm.core.vision import VisionProcess, Watchdog
from arm.tryon.assets import load_body, load_garment
from arm.tryon.compositor import Compositor
from arm.tryon.dress import Dresser
from arm.tryon.dress_ti import TaichiDresser
from arm.tryon.lighting import LightEstimator
from arm.tryon.regions import DEFAULT_PATH, load_region_map
from arm.tryon.render import Renderer

DEFAULT_OUTFIT = ("top_tee_white_01", "bottom_jeans_blue_01", "shoe_sneaker_white_01")


@dataclass
class FrameLog:
    frame_id: int
    timestamp_ms: float
    person: bool = False
    stages_ms: dict[str, float] = field(default_factory=dict)
    landmarks: Landmarks | None = None  # filtered; not part of the JSON log line

    def to_json(self) -> str:
        return json.dumps({"frame_id": self.frame_id, "timestamp_ms": self.timestamp_ms,
                           "person": self.person, "stages_ms": self.stages_ms})  # fmt: skip

    @contextmanager
    def stage(self, name: str):
        t = time.perf_counter()
        try:
            yield
        finally:
            self.stages_ms[name] = round((time.perf_counter() - t) * 1000, 3)


class LandmarkSmoother:
    """One Euro filters on world and image landmarks (SPEC 4.4)."""

    def __init__(self, cfg: Config):
        f = cfg.filter
        self.world = OneEuroFilter(OneEuroParams(f.world_min_cutoff, f.world_beta, f.d_cutoff))
        self.image = OneEuroFilter(OneEuroParams(f.image_min_cutoff, f.image_beta, f.d_cutoff))

    def __call__(self, lm: Landmarks) -> Landmarks:
        w = self.world(lm.world, lm.timestamp_ms, lm.visibility)
        im = self.image(lm.image, lm.timestamp_ms, lm.visibility)
        return Landmarks(w, im, lm.visibility, lm.timestamp_ms, lm.frame_id)

    def reset(self) -> None:
        self.world.reset()
        self.image.reset()


class TryOnPipeline:
    """Holds every stage; ``step(frame_id, ts, rgb) -> (output rgb, FrameLog)``."""

    def __init__(self, cfg: Config, intrinsics: CameraIntrinsics, outfit=DEFAULT_OUTFIT,
                 mirror: bool | None = None, region_map: Path = DEFAULT_PATH,
                 vision: bool = True, dress_backend: str | None = None):  # fmt: skip
        self.assets = Path(cfg.assets_dir)
        self.body = load_body(self.assets)
        self._garments: dict = {}
        self.outfit = tuple(outfit)
        backend = dress_backend or cfg.tryon.dress_backend
        rmap = load_region_map(region_map)
        if backend == "taichi":
            self.dresser = TaichiDresser(self.body, self._load(self.outfit), rmap,
                                         cloth=cfg.tryon.cloth)  # fmt: skip
        elif backend == "numpy":
            self.dresser = Dresser(self.body, self._load(self.outfit), rmap)
        else:
            raise ValueError(f"unknown dress backend {backend!r}")
        self._last_ts: float | None = None
        self.pose = self.segmenter = None
        if vision:  # single-process mode; otherwise process A does pose + segmentation
            self.pose = MediaPipePose(cfg.models_dir, cfg.pose.model, cfg.pose.num_poses,
                                      cfg.pose.lock_lost_frames)  # fmt: skip
            self.segmenter = Segmenter(cfg.models_dir)
        self.smoother = LandmarkSmoother(cfg)
        self.retarget = Retargeter(self.body.rig)
        self.placer = Placer(LandmarkModel(self.body.rig), intrinsics)
        self.renderer = Renderer(intrinsics)
        self.light = LightEstimator()
        self.compositor = Compositor(mirror=cfg.display.mirror if mirror is None else mirror)
        self.renderer.set_body(self.body.meshes[0])
        for it in self.dresser.items:
            self.renderer.add_garment(it.key, it.garment.meshes[it.index])

    def _load(self, ids):
        for g in ids:
            if g not in self._garments:
                self._garments[g] = load_garment(self.assets / "garments" / g, self.body.rig)
        return [self._garments[g] for g in ids]

    def set_outfit(self, outfit) -> None:
        """Switch garments at runtime (loads/binds on first use, then cached)."""
        outfit = tuple(outfit)
        if outfit == self.outfit:
            return
        old = {it.key for it in self.dresser.items}
        self.dresser.set_garments(self._load(outfit))
        new = {it.key: it for it in self.dresser.items}
        for key in old - new.keys():
            self.renderer.remove(key)
        for key in new.keys() - old:
            it = new[key]
            self.renderer.add_garment(key, it.garment.meshes[it.index])
        self.outfit = outfit

    def step(self, frame_id: int, ts: float, rgb: np.ndarray) -> tuple[np.ndarray, FrameLog]:
        """Synchronous: vision stages here, then ``apply``."""
        log = FrameLog(frame_id, round(ts, 3))
        with log.stage("pose"):
            lm = self.pose.process(rgb, ts, frame_id)
        with log.stage("segment"):
            fg = self.segmenter.occluders(rgb, ts, *((lm.image, lm.visibility) if lm else ()))
        return self.apply(rgb, lm, fg, log), log

    def step_packet(self, pkt: FramePacket) -> tuple[np.ndarray, FrameLog]:
        """App side of the multi-process pipeline: vision results come from process A."""
        log = FrameLog(pkt.frame_id, round(pkt.timestamp_ms, 3))
        log.stages_ms.update({k: round(v, 3) for k, v in pkt.timings_ms.items()})
        return self.apply(pkt.image, pkt.landmarks, pkt.occluders, log), log

    def apply(self, rgb: np.ndarray, lm: Landmarks | None, fg: np.ndarray | None,
              log: FrameLog) -> np.ndarray:  # fmt: skip
        """Filter -> retarget -> place -> dress -> render -> composite. Records ``log.person``
        and ``log.landmarks`` (filtered)."""
        empty = np.zeros((*rgb.shape[:2], 4), np.uint8)
        if lm is None:
            self.smoother.reset()
            with log.stage("composite"):
                return self.compositor.composite(rgb, empty, fg)
        log.person = True
        with log.stage("filter"):
            lm = self.smoother(lm)
        log.landmarks = lm
        with log.stage("retarget"):
            q = self.retarget.solve(lm)
        with log.stage("place"):
            placement = self.placer.place(q, lm)
        if placement is None:
            log.person = False
            with log.stage("composite"):
                return self.compositor.composite(rgb, empty, fg)
        ts = log.timestamp_ms
        dt = None if self._last_ts is None else float(np.clip((ts - self._last_ts) / 1000,
                                                              1 / 120, 1 / 15))  # fmt: skip
        self._last_ts = ts
        with log.stage("dress"):
            posed = self.dresser.pose(q, dt=dt)
        with log.stage("render"):
            self.renderer.set_root(placement.matrix_gl)
            for key, (p, n) in posed.items():
                self.renderer.update(key, p, n)
            self.light.update(rgb)
            self.light.apply(self.renderer)
            garment = self.renderer.render()
        with log.stage("composite"):
            return self.compositor.composite(rgb, garment, fg)

    def close(self) -> None:
        if self.pose is not None:
            self.pose.close()
            self.segmenter.close()


def camera_intrinsics(cfg: Config, width: int, height: int) -> CameraIntrinsics:
    if cfg.camera.intrinsics_path:
        return CameraIntrinsics.load(cfg.camera.intrinsics_path).scaled(width, height)
    return CameraIntrinsics.from_hfov(width, height, cfg.camera.hfov_deg)


class _Output:
    """MP4 writer (or PNG of the last frame), JSON-lines log, optional landmark dump."""

    def __init__(self, out_path: str, log_path: str, fps: float, landmarks_path: str | None):
        self.out_path, self.fps = str(out_path), fps
        self.video = self.out_path.lower().endswith((".mp4", ".avi", ".mov"))
        self.writer = None
        self.last = None
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        self.log = open(log_path, "w", encoding="utf-8")  # noqa: SIM115
        self.lms = open(landmarks_path, "w", encoding="utf-8") if landmarks_path else None  # noqa: SIM115
        self.frames = self.person_frames = 0

    def write(self, out: np.ndarray, log: FrameLog) -> None:
        if self.video:
            if self.writer is None:
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                size = (out.shape[1], out.shape[0])
                self.writer = cv2.VideoWriter(self.out_path, fourcc, self.fps, size)
            self.writer.write(cv2.cvtColor(out, cv2.COLOR_RGB2BGR))
        self.last = out
        self.log.write(log.to_json() + "\n")
        if self.lms is not None:
            d = {"frame_id": log.frame_id, "timestamp_ms": log.timestamp_ms, "landmarks": None}
            if log.landmarks is not None:
                d["landmarks"] = log.landmarks.to_dict()
            self.lms.write(json.dumps(d) + "\n")
        self.frames += 1
        self.person_frames += int(log.person)

    def close(self) -> None:
        if self.writer is not None:
            self.writer.release()
        elif self.last is not None and not self.video:
            cv2.imwrite(self.out_path, cv2.cvtColor(self.last, cv2.COLOR_RGB2BGR))
        self.log.close()
        if self.lms is not None:
            self.lms.close()


def run_headless(
    cfg: Config,
    source: str,
    out_path: str,
    outfit=DEFAULT_OUTFIT,
    log_path: str | None = None,
    max_frames: int | None = None,
    mirror: bool | None = None,
    sync: bool = True,
    landmarks_path: str | None = None,
    frame_timeout_s: float = 30.0,
) -> dict:
    """Run the whole pipeline on ``source`` and write ``out_path`` (MP4 or PNG of the last
    frame), a JSON-lines log (default ``<out>.log.jsonl``) and optionally the filtered
    landmarks per frame (JSON lines). ``sync=False``: vision in process A over a lossless
    ``FrameRing`` with a watchdog (same frames, same results as ``sync``)."""
    out_path = str(out_path)
    log_path = log_path or str(Path(out_path).with_suffix("")) + ".log.jsonl"
    c = cfg.camera
    src = open_source(source, width=c.width, height=c.height, fps=c.fps)
    fps = float(getattr(src, "fps", c.fps)) or 30.0
    width, height = src.width, src.height
    k = camera_intrinsics(cfg, width, height)
    t0 = time.perf_counter()
    out = _Output(out_path, log_path, fps, landmarks_path)
    restarts = 0
    if sync:
        pipe = TryOnPipeline(cfg, k, outfit, mirror)
        try:
            with src:
                for fid, ts, rgb in src:
                    t = time.perf_counter()
                    img, log = pipe.step(fid, ts, rgb)
                    log.stages_ms["total"] = round((time.perf_counter() - t) * 1000, 3)
                    out.write(img, log)
                    if max_frames is not None and out.frames >= max_frames:
                        break
        finally:
            pipe.close()
            out.close()
    else:
        src.close()
        ring = FrameRing.create(height, width, slots=4, lossless=True)
        vision = VisionProcess(ring, cfg, source)
        dog = Watchdog(vision)
        vision.start()
        pipe = TryOnPipeline(cfg, k, outfit, mirror, vision=False)
        seq = 0
        try:
            last_new = time.monotonic()
            while max_frames is None or out.frames < max_frames:
                pkt = ring.wait(seq, timeout=0.05)
                if pkt is None:
                    if dog.check():
                        restarts += 1
                    if 0 <= ring.eos_seq <= seq:
                        break
                    if time.monotonic() - last_new > frame_timeout_s:
                        raise TimeoutError("no frame from the vision process")
                    continue
                last_new = time.monotonic()
                seq = pkt.seq
                t = time.perf_counter()
                img, log = pipe.step_packet(pkt)
                log.stages_ms["total"] = round((time.perf_counter() - t) * 1000, 3)
                out.write(img, log)
        finally:
            vision.stop()
            pipe.close()
            out.close()
            ring.close()
    return {"frames": out.frames, "person_frames": out.person_frames,
            "seconds": round(time.perf_counter() - t0, 2), "restarts": restarts,
            "out": out_path, "log": log_path}  # fmt: skip
