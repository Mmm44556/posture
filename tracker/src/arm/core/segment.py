"""Person segmentation for foreground occlusion (SPEC 4.3).

MediaPipe ImageSegmenter, model ``selfie_multiclass_256x256`` (class ids below are checked
against the model's own ``labels.txt`` in tests). Only foreground occluders are needed: hair,
face and hands. Hands are NOT the "body-skin" class (that includes bare arms and would cut
sleeves away) but body-skin inside circles around each hand (centre = mean of wrist and
pinky/index/thumb landmarks, radius = ``HAND_RADIUS_SCALE`` x palm size).
The model may run every ``every_n`` frames; class probabilities are smoothed over time (EMA).

Work resolution (T-84): the model still gets the full camera frame (its own 256x256 resize
then sees exactly the same pixels as before; feeding a pre-shrunk frame changes the result),
but only the three channels the occluders need (hair, face-skin, body-skin) are read, as
zero-copy views, shrunk to ``work_size`` (short side) and smoothed there. The hand circles and
the occluder sum run at that size; only the final mask is upscaled to the camera.
"""

from __future__ import annotations

import time
import zipfile
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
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
OCCLUDER_CLASSES = (HAIR, FACE_SKIN, BODY_SKIN)  # the only channels the hot path reads


def occluder_alpha(mask: np.ndarray, feather_px: float = 4.0) -> np.ndarray:
    """Occluder mask (H,W) float [0,1] -> uint8 alpha for the frame ring (D-19, M5), feathered
    with a Gaussian of sigma ``feather_px / 2`` (same feather as the Python compositor).
    OpenCV throughout (T-105: 4.6 -> 1.6 ms at 1080x1920); rounds to nearest."""
    lo, hi, _, _ = cv2.minMaxLoc(mask)
    a = mask if 0.0 <= lo and hi <= 1.0 else np.clip(mask, 0.0, 1.0)  # assemble() already clips
    if feather_px > 0:
        sigma = feather_px / 2
        k = int(2 * np.ceil(3 * sigma) + 1)
        a = cv2.GaussianBlur(a, (k, k), sigma, borderType=cv2.BORDER_REPLICATE)
    return cv2.convertScaleAbs(a, alpha=255.0)  # [0,1] in: no negatives, saturates at 255


def read_model_labels(model: str | Path) -> list[str]:
    """Class labels stored in the .tflite metadata (an embedded labels.txt)."""
    with zipfile.ZipFile(model) as z:
        return z.read("labels.txt").decode("utf-8").split()


def hand_circles(
    image_lm: np.ndarray,
    visibility: np.ndarray,
    width: int,
    height: int,
    min_vis: float = 0.3,
    min_radius_px: float = MIN_HAND_RADIUS_PX,
) -> list[tuple[float, float, float]]:
    """[(cx, cy, r)] in pixels for each visible hand (image_lm (33,>=2) normalised)."""
    out = []
    px = image_lm[:, :2] * [width, height]
    for idx in HAND_POINTS.values():
        if visibility[idx[0]] < min_vis:
            continue
        pts = px[list(idx)]
        palm = np.linalg.norm(pts[0] - (pts[1] + pts[2]) / 2)  # wrist -> knuckle midpoint
        r = max(HAND_RADIUS_SCALE * palm, min_radius_px)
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
    probs: np.ndarray,
    image_lm: np.ndarray | None,
    visibility: np.ndarray | None,
    min_radius_px: float = MIN_HAND_RADIUS_PX,
) -> np.ndarray:
    """(H,W) float32 hand probability = body-skin probability inside the hand circles.
    ``min_radius_px`` is in pixels of ``probs`` (scale it when probs are downsampled)."""
    h, w = probs.shape[:2]
    if image_lm is None or visibility is None:
        return np.zeros((h, w), np.float32)
    circles = hand_circles(image_lm, visibility, w, h, min_radius_px=min_radius_px)
    region = circles_mask(circles, h, w)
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
        work_size: int | None = 256,
    ):
        self.work_size = work_size  # short side of the inference image; None = camera size
        self.every_n = max(1, int(every_n))
        self.smooth = float(smooth)  # weight of the new result in the EMA
        self._probs: dict[int, np.ndarray] | None = None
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
        self._pool: ThreadPoolExecutor | None = None
        self.last_run_ms = 0.0  # duration of the last ``submit`` job (inference + smoothing)

    def _mediapipe_infer(self, rgb: np.ndarray, ts: int) -> list[np.ndarray]:
        """Six (H,W) float32 confidence masks (views into MediaPipe's buffers, no copy)."""
        import mediapipe as mp

        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        res = self._seg.segment_for_video(img, ts)
        return [m.numpy_view().reshape(rgb.shape[:2]) for m in res.confidence_masks]

    def work_shape(self, h: int, w: int) -> tuple[int, int]:
        """(h, w) of the work resolution for an (h, w) frame."""
        return self._work_shape(h, w)

    def _work_shape(self, h: int, w: int) -> tuple[int, int]:
        if self.work_size is None or min(h, w) <= self.work_size:
            return h, w
        s = self.work_size / min(h, w)
        return max(1, round(h * s)), max(1, round(w * s))

    def _run(self, rgb: np.ndarray, timestamp_ms: float, classes) -> dict[int, np.ndarray]:
        """{class: (h,w) float32 smoothed probability} at the work resolution; the model runs
        every ``every_n`` calls (and whenever a class is asked for the first time)."""
        run = (self._probs is None or self._count % self.every_n == 0
               or any(c not in self._probs for c in classes))  # fmt: skip
        self._count += 1
        if run:
            ts = max(int(round(timestamp_ms)), self._last_ts + 1)
            self._last_ts = ts
            out = self._infer(rgb, ts)
            chans = [out[..., c] for c in range(out.shape[-1])] if isinstance(out, np.ndarray) \
                else list(out)  # fmt: skip
            h, w = chans[0].shape
            wh, ww = self._work_shape(h, w)
            new = {}
            for c in classes:
                m = chans[c]
                if (wh, ww) != (h, w):
                    m = cv2.resize(m, (ww, wh), interpolation=cv2.INTER_LINEAR)
                new[c] = np.ascontiguousarray(m, np.float32)
            prev = self._probs or {}
            for c, m in new.items():
                if c in prev and prev[c].shape == m.shape:
                    cv2.accumulateWeighted(m, prev[c], self.smooth)
                else:
                    prev[c] = m.copy()
            self._probs = prev
        return self._probs

    def probabilities(self, rgb: np.ndarray, timestamp_ms: float) -> np.ndarray:
        """(H,W,6) smoothed class probabilities at camera resolution (tests / tools only)."""
        p = self._run(rgb, timestamp_ms, range(N_CLASSES))
        h, w = rgb.shape[:2]
        return np.stack([self.resize(p[c], w, h) if p[c].shape != (h, w) else p[c]
                         for c in range(N_CLASSES)], -1)  # fmt: skip

    def occluders(
        self,
        rgb: np.ndarray,
        timestamp_ms: float,
        image_lm: np.ndarray | None = None,
        visibility: np.ndarray | None = None,
    ) -> np.ndarray:
        """(H,W) float32 in [0,1]: hair + face + hands, drawn in front of the garments.
        Computed at the work resolution, upscaled once."""
        p = self._run(rgb, timestamp_ms, OCCLUDER_CLASSES)
        return self.assemble(p, rgb.shape[:2], image_lm, visibility)

    def submit(self, rgb: np.ndarray, timestamp_ms: float, extra: tuple[int, ...] = ()) -> Future:
        """Start inference + smoothing in a worker thread (MediaPipe releases the GIL), so it
        overlaps pose estimation; finish with ``assemble(future.result(), ...)``. ``extra``:
        more classes to read besides the occluders (e.g. BACKGROUND, CLOTHES for D-26)."""
        if self._pool is None:
            self._pool = ThreadPoolExecutor(1, thread_name_prefix="arm-segment")
        return self._pool.submit(self._timed_run, rgb, timestamp_ms, extra)

    def _timed_run(self, rgb: np.ndarray, timestamp_ms: float, extra=()) -> dict[int, np.ndarray]:
        t = time.perf_counter()
        p = self._run(rgb, timestamp_ms, (*OCCLUDER_CLASSES, *extra))
        self.last_run_ms = (time.perf_counter() - t) * 1000
        return p

    def assemble(
        self,
        p: dict[int, np.ndarray],
        shape: tuple[int, int],
        image_lm: np.ndarray | None = None,
        visibility: np.ndarray | None = None,
    ) -> np.ndarray:
        """Occluder mask (H,W) = clip(hair + face + body-skin inside the hand circles)."""
        h, w = shape
        skin = p[BODY_SKIN]
        hand = np.zeros_like(skin)
        if image_lm is not None and visibility is not None:
            ph, pw = skin.shape
            circles = hand_circles(image_lm, visibility, pw, ph,
                                   min_radius_px=MIN_HAND_RADIUS_PX * pw / w)  # fmt: skip
            region = circles_mask(circles, ph, pw)
            hand[region] = skin[region]
        m = cv2.add(p[HAIR], p[FACE_SKIN])
        m = cv2.add(m, hand)
        if m.shape != (h, w):
            m = self.resize(m, w, h)
        return np.clip(m, 0.0, 1.0, out=m)

    @staticmethod
    def resize(mask: np.ndarray, width: int, height: int) -> np.ndarray:
        return cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True)
            self._pool = None
        if self._seg is not None:
            self._seg.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()
