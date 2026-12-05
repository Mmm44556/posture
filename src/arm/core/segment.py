"""Person segmentation for foreground occlusion (SPEC 4.3).

MediaPipe ImageSegmenter, model ``selfie_multiclass_256x256`` (class ids below are checked
against the model's own ``labels.txt`` in tests). Only foreground occluders are needed: hair,
face and hands. Hands are NOT the "body-skin" class (that includes bare arms and would cut
sleeves away) but body-skin inside circles around each hand (centre = mean of wrist and
pinky/index/thumb landmarks, radius = ``HAND_RADIUS_SCALE`` x palm size).
The model may run every ``every_n`` frames; class probabilities are smoothed over time (EMA).
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

BACKGROUND, HAIR, BODY_SKIN, FACE_SKIN, CLOTHES, OTHERS = range(6)
LABELS = ("background", "hair", "body-skin", "face-skin", "clothes", "others")
N_CLASSES = len(LABELS)

HAND_POINTS = {"left": (15, 17, 19, 21), "right": (16, 18, 20, 22)}  # wrist, pinky, index, thumb
HAND_RADIUS_SCALE = 1.8
MIN_HAND_RADIUS_PX = 12.0
MODEL_FILE = "selfie_multiclass_256x256.tflite"


def read_model_labels(model: str | Path) -> list[str]:
    """Class labels stored in the .tflite metadata (an embedded labels.txt)."""
    with zipfile.ZipFile(model) as z:
        return z.read("labels.txt").decode("utf-8").split()


def hand_circles(
    image_lm: np.ndarray, visibility: np.ndarray, width: int, height: int, min_vis: float = 0.3
) -> list[tuple[float, float, float]]:
    """[(cx, cy, r)] in pixels for each visible hand (image_lm (33,>=2) normalised)."""
    out = []
    px = image_lm[:, :2] * [width, height]
    for idx in HAND_POINTS.values():
        if visibility[idx[0]] < min_vis:
            continue
        pts = px[list(idx)]
        palm = np.linalg.norm(pts[0] - (pts[1] + pts[2]) / 2)  # wrist -> knuckle midpoint
        r = max(HAND_RADIUS_SCALE * palm, MIN_HAND_RADIUS_PX)
        c = pts.mean(axis=0)
        out.append((float(c[0]), float(c[1]), float(r)))
    return out


def circles_mask(circles: list[tuple[float, float, float]], height: int, width: int) -> np.ndarray:
    """(H,W) bool union of filled circles (vectorised inside each circle's bounding box)."""
    m = np.zeros((height, width), bool)
    for cx, cy, r in circles:
        x0, x1 = max(int(cx - r), 0), min(int(cx + r) + 1, width)
        y0, y1 = max(int(cy - r), 0), min(int(cy + r) + 1, height)
        if x0 >= x1 or y0 >= y1:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1]
        m[y0:y1, x0:x1] |= (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    return m


def hand_mask(
    probs: np.ndarray, image_lm: np.ndarray | None, visibility: np.ndarray | None
) -> np.ndarray:
    """(H,W) float32 hand probability = body-skin probability inside the hand circles."""
    h, w = probs.shape[:2]
    if image_lm is None or visibility is None:
        return np.zeros((h, w), np.float32)
    region = circles_mask(hand_circles(image_lm, visibility, w, h), h, w)
    return np.where(region, probs[..., BODY_SKIN], 0.0).astype(np.float32)


class Segmenter:
    """Per-frame occluder masks with optional frame skipping and temporal smoothing.

    ``infer(rgb, timestamp_ms) -> (H,W,6) float probabilities``; defaults to MediaPipe.
    """

    def __init__(
        self,
        models_dir: str | Path = "models",
        every_n: int = 2,
        smooth: float = 0.6,
        infer: Callable[[np.ndarray, int], np.ndarray] | None = None,
    ):
        self.every_n = max(1, int(every_n))
        self.smooth = float(smooth)  # weight of the new result in the EMA
        self._probs: np.ndarray | None = None
        self._count = 0
        self._last_ts = -1
        self._seg = None
        if infer is None:
            path = Path(models_dir) / MODEL_FILE
            if not path.is_file():
                raise FileNotFoundError(f"{path} not found: run tools/fetch_models.py first")
            from mediapipe.tasks.python import BaseOptions, vision

            opts = vision.ImageSegmenterOptions(
                base_options=BaseOptions(model_asset_path=str(path)),
                running_mode=vision.RunningMode.VIDEO,
                output_confidence_masks=True,
                output_category_mask=False,
            )
            self._seg = vision.ImageSegmenter.create_from_options(opts)
            infer = self._mediapipe_infer
        self._infer = infer

    def _mediapipe_infer(self, rgb: np.ndarray, ts: int) -> np.ndarray:
        import mediapipe as mp

        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        res = self._seg.segment_for_video(img, ts)
        return np.stack([m.numpy_view().reshape(rgb.shape[:2]) for m in res.confidence_masks], -1)

    def probabilities(self, rgb: np.ndarray, timestamp_ms: float) -> np.ndarray:
        """(H,W,6) smoothed class probabilities (the model runs every ``every_n`` calls)."""
        run = self._probs is None or self._count % self.every_n == 0
        self._count += 1
        if run:
            ts = max(int(round(timestamp_ms)), self._last_ts + 1)
            self._last_ts = ts
            p = np.asarray(self._infer(rgb, ts), np.float32)
            if self._probs is None or self._probs.shape != p.shape:
                self._probs = p
            else:
                self._probs = self.smooth * p + (1 - self.smooth) * self._probs
        return self._probs

    def occluders(
        self,
        rgb: np.ndarray,
        timestamp_ms: float,
        image_lm: np.ndarray | None = None,
        visibility: np.ndarray | None = None,
    ) -> np.ndarray:
        """(H,W) float32 in [0,1]: hair + face + hands, drawn in front of the garments."""
        p = self.probabilities(rgb, timestamp_ms)
        m = p[..., HAIR] + p[..., FACE_SKIN] + hand_mask(p, image_lm, visibility)
        return np.clip(m, 0.0, 1.0)

    @staticmethod
    def resize(mask: np.ndarray, width: int, height: int) -> np.ndarray:
        return cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)

    def close(self) -> None:
        if self._seg is not None:
            self._seg.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()
