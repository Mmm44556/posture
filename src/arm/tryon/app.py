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
from arm.tryon.assets import load_body, load_garment
from arm.tryon.compositor import Compositor
from arm.tryon.dress import Dresser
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
                 mirror: bool | None = None, region_map: Path = DEFAULT_PATH):  # fmt: skip
        assets = Path(cfg.assets_dir)
        self.body = load_body(assets)
        garments = [load_garment(assets / "garments" / g, self.body.rig) for g in outfit]
        self.dresser = Dresser(self.body, garments, load_region_map(region_map))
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

    def step(self, frame_id: int, ts: float, rgb: np.ndarray) -> tuple[np.ndarray, FrameLog]:
        log = FrameLog(frame_id, round(ts, 3))
        with log.stage("pose"):
            lm = self.pose.process(rgb, ts, frame_id)
        if lm is None:
            self.smoother.reset()
            with log.stage("segment"):
                fg = self.segmenter.occluders(rgb, ts)
            with log.stage("composite"):
                out = self.compositor.composite(rgb, np.zeros((*rgb.shape[:2], 4), np.uint8), fg)
            return out, log
        log.person = True
        with log.stage("filter"):
            lm = self.smoother(lm)
        with log.stage("segment"):
            fg = self.segmenter.occluders(rgb, ts, lm.image, lm.visibility)
        with log.stage("retarget"):
            q = self.retarget.solve(lm)
        with log.stage("place"):
            placement = self.placer.place(q, lm)
        if placement is None:
            log.person = False
            with log.stage("composite"):
                out = self.compositor.composite(rgb, np.zeros((*rgb.shape[:2], 4), np.uint8), fg)
            return out, log
        with log.stage("dress"):
            posed = self.dresser.pose(q)
        with log.stage("render"):
            self.renderer.set_root(placement.matrix_gl)
            for key, (p, n) in posed.items():
                self.renderer.update(key, p, n)
            self.light.update(rgb)
            self.light.apply(self.renderer)
            garment = self.renderer.render()
        with log.stage("composite"):
            out = self.compositor.composite(rgb, garment, fg)
        return out, log

    def close(self) -> None:
        self.pose.close()
        self.segmenter.close()


def camera_intrinsics(cfg: Config, width: int, height: int) -> CameraIntrinsics:
    if cfg.camera.intrinsics_path:
        return CameraIntrinsics.load(cfg.camera.intrinsics_path).scaled(width, height)
    return CameraIntrinsics.from_hfov(width, height, cfg.camera.hfov_deg)


def run_headless(
    cfg: Config,
    source: str,
    out_path: str,
    outfit=DEFAULT_OUTFIT,
    log_path: str | None = None,
    max_frames: int | None = None,
    mirror: bool | None = None,
) -> dict:
    """Run the whole pipeline on ``source`` and write ``out_path`` (MP4 or PNG of the last
    frame) plus a JSON-lines log (default ``<out>.log.jsonl``). Returns a summary."""
    out_path = str(out_path)
    log_path = log_path or str(Path(out_path).with_suffix("")) + ".log.jsonl"
    src = open_source(source, width=cfg.camera.width, height=cfg.camera.height, fps=cfg.camera.fps)
    fps = float(getattr(src, "fps", cfg.camera.fps)) or 30.0
    k = camera_intrinsics(cfg, src.width, src.height)
    pipe = TryOnPipeline(cfg, k, outfit, mirror)
    writer, n, n_person, t0 = None, 0, 0, time.perf_counter()
    last = None
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    with src, open(log_path, "w", encoding="utf-8") as logf:
        for fid, ts, rgb in src:
            t = time.perf_counter()
            out, log = pipe.step(fid, ts, rgb)
            log.stages_ms["total"] = round((time.perf_counter() - t) * 1000, 3)
            if out_path.lower().endswith((".mp4", ".avi", ".mov")):
                if writer is None:
                    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                    writer = cv2.VideoWriter(out_path, fourcc, fps, (out.shape[1], out.shape[0]))
                writer.write(cv2.cvtColor(out, cv2.COLOR_RGB2BGR))
            last = out
            logf.write(json.dumps(log.__dict__) + "\n")
            n += 1
            n_person += int(log.person)
            if max_frames is not None and n >= max_frames:
                break
    pipe.close()
    if writer is not None:
        writer.release()
    elif last is not None:
        cv2.imwrite(out_path, cv2.cvtColor(last, cv2.COLOR_RGB2BGR))
    return {"frames": n, "person_frames": n_person, "seconds": round(time.perf_counter() - t0, 2),
            "out": out_path, "log": log_path}  # fmt: skip
