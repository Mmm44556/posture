"""Pose backends (SPEC 4.2): ``process(rgb, timestamp_ms) -> Landmarks | None``.

``MediaPipePose`` runs MediaPipe Tasks PoseLandmarker (VIDEO mode, up to ``num_poses``
people) and returns only the main subject, chosen by ``SubjectLock``:
- score = torso-box area x closeness to the horizontal image centre;
- detections carry no identity, so the locked person is followed frame to frame by matching
  torso centre (constant-velocity prediction) and torso size;
- the lock changes only if the locked person is unmatched for ``lost_frames`` consecutive
  frames, or another person outscores them by ``switch_ratio`` for ``lost_frames`` frames.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from arm.core.landmarks import N_LANDMARKS, Landmarks

TORSO = (11, 12, 23, 24)  # shoulders + hips


def torso_box(image: np.ndarray) -> tuple[np.ndarray, float]:
    """(centre (2,), area) of the torso bounding box in normalised image coords."""
    p = image[list(TORSO), :2]
    lo, hi = p.min(axis=0), p.max(axis=0)
    return (lo + hi) / 2, float(np.prod(np.maximum(hi - lo, 1e-6)))


def subject_score(image: np.ndarray, centre_sigma: float = 0.25) -> float:
    c, area = torso_box(image)
    return area * float(np.exp(-(((c[0] - 0.5) / centre_sigma) ** 2)))


@dataclass
class _Track:
    centre: np.ndarray
    velocity: np.ndarray
    area: float
    score: float
    missing: int = 0
    outscored: int = 0


@dataclass
class SubjectLock:
    """Chooses and keeps the main subject among per-frame detections (no identities given)."""

    lost_frames: int = 15
    switch_ratio: float = 1.5
    max_jump: float = 0.15  # normalised image units per frame (beyond: not the same person)
    max_gate: float = 0.2  # cap of the match radius while the subject is missing
    track: _Track | None = field(default=None, init=False)

    def reset(self) -> None:
        self.track = None

    def _new_track(self, image: np.ndarray) -> _Track:
        c, area = torso_box(image)
        return _Track(c, np.zeros(2), area, subject_score(image))

    def _match(self, images: list[np.ndarray]) -> int | None:
        t = self.track
        assert t is not None
        pred = t.centre + t.velocity * (t.missing + 1)
        best, best_cost = None, np.inf
        for k, im in enumerate(images):
            c, area = torso_box(im)
            dist = float(np.linalg.norm(c - pred))
            if dist > min(self.max_jump * (t.missing + 1), self.max_gate):
                continue
            cost = dist / max(np.sqrt(t.area), 1e-3) + abs(np.log(area / max(t.area, 1e-9)))
            if cost < best_cost:
                best, best_cost = k, cost
        return best

    def update(self, images: list[np.ndarray]) -> int | None:
        """``images``: per-detection (33,>=2) image landmarks. Returns the subject's index."""
        if self.track is None:
            if not images:
                return None
            k = int(np.argmax([subject_score(im) for im in images]))
            self.track = self._new_track(images[k])
            return k
        k = self._match(images) if images else None
        t = self.track
        if k is None:
            t.missing += 1
            if t.missing >= self.lost_frames:
                self.track = None
                return self.update(images)  # pick a new subject now (if anyone is there)
            return None
        c, area = torso_box(images[k])
        t.velocity = 0.5 * t.velocity + 0.5 * (c - t.centre) / (t.missing + 1)
        t.centre, t.area, t.score, t.missing = c, area, subject_score(images[k]), 0
        others = [subject_score(im) for j, im in enumerate(images) if j != k]
        if others and max(others) > self.switch_ratio * t.score:
            t.outscored += 1
            if t.outscored >= self.lost_frames:
                j = [i for i in range(len(images)) if i != k][int(np.argmax(others))]
                self.track = self._new_track(images[j])
                return j
        else:
            t.outscored = 0
        return k


class PoseModelMissingError(FileNotFoundError):
    pass


def model_path(models_dir: str | Path, variant: str = "full") -> Path:
    p = Path(models_dir) / f"pose_landmarker_{variant}.task"
    if not p.is_file():
        raise PoseModelMissingError(
            f"{p} not found: run `uv run python tools/fetch_models.py` first"
        )
    return p


class MediaPipePose:
    """MediaPipe Tasks PoseLandmarker in VIDEO mode + ``SubjectLock``.

    Timestamps must increase; a non-increasing one is bumped by 1 ms (MediaPipe rejects it).
    """

    def __init__(
        self,
        models_dir: str | Path = "models",
        variant: str = "full",
        num_poses: int = 2,
        lost_frames: int = 15,
        min_detection_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
    ):
        from mediapipe.tasks.python import BaseOptions, vision

        opts = vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path(models_dir, variant))),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=num_poses,
            min_pose_detection_confidence=min_detection_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )
        self._landmarker = vision.PoseLandmarker.create_from_options(opts)
        self.lock = SubjectLock(lost_frames=lost_frames)
        self._last_ts = -1
        self.last_all: list[Landmarks] = []  # every detection of the last frame

    def process(self, rgb: np.ndarray, timestamp_ms: float, frame_id: int = 0) -> Landmarks | None:
        import mediapipe as mp

        ts = max(int(round(timestamp_ms)), self._last_ts + 1)
        self._last_ts = ts
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        res = self._landmarker.detect_for_video(img, ts)
        people = []
        for norm, world in zip(res.pose_landmarks, res.pose_world_landmarks, strict=True):
            im = np.array([[p.x, p.y, p.z] for p in norm])
            vis = np.array([p.visibility for p in norm])
            w = np.array([[p.x, p.y, p.z] for p in world])
            people.append(Landmarks(w, im, vis, float(timestamp_ms), frame_id))
        assert all(p.world.shape == (N_LANDMARKS, 3) for p in people)
        self.last_all = people
        k = self.lock.update([p.image for p in people])
        return None if k is None else people[k]

    def close(self) -> None:
        self._landmarker.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()
