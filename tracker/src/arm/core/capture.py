"""Frame sources (SPEC 4.1): webcam, video file, image sequence; camera intrinsics.

Unified interface: ``read() -> (frame_id, timestamp_ms, rgb) | None`` where rgb is (H,W,3)
uint8, never mirrored (mirroring happens once, at display). Video timestamps come from the
container PTS (``CAP_PROP_POS_MSEC``), not wall-clock time, so tests are reproducible.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

Frame = tuple[int, float, np.ndarray]
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp")


class CameraUnavailableError(RuntimeError):
    """The webcam cannot be opened (missing, busy, or no permission)."""


@dataclass(frozen=True)
class CameraIntrinsics:
    """Pinhole intrinsics in pixels for an image of ``width`` x ``height``."""

    fx: float
    fy: float
    cx: float
    cy: float
    width: int
    height: int

    @classmethod
    def from_hfov(cls, width: int, height: int, hfov_deg: float = 60.0) -> CameraIntrinsics:
        """Estimate from the horizontal field of view (square pixels, centred principal point)."""
        f = 0.5 * width / math.tan(math.radians(hfov_deg) / 2)
        return cls(f, f, width / 2, height / 2, int(width), int(height))

    @property
    def K(self) -> np.ndarray:  # noqa: N802 - conventional name
        return np.array([[self.fx, 0, self.cx], [0, self.fy, self.cy], [0, 0, 1.0]])

    @property
    def hfov_deg(self) -> float:
        return math.degrees(2 * math.atan(0.5 * self.width / self.fx))

    def scaled(self, width: int, height: int) -> CameraIntrinsics:
        """Same camera at another resolution (same aspect assumed per axis)."""
        sx, sy = width / self.width, height / self.height
        return CameraIntrinsics(
            self.fx * sx, self.fy * sy, self.cx * sx, self.cy * sy, int(width), int(height)
        )

    def save(self, path: str | Path, **extra: Any) -> None:
        Path(path).write_text(json.dumps({**asdict(self), **extra}, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> CameraIntrinsics:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            float(d["fx"]), float(d["fy"]), float(d["cx"]), float(d["cy"]),
            int(d["width"]), int(d["height"]),
        )  # fmt: skip


class FrameSource:
    """Base class: iterable, context manager. Subclasses implement ``read`` and ``close``."""

    width: int = 0
    height: int = 0

    def read(self) -> Frame | None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def intrinsics(self, hfov_deg: float = 60.0) -> CameraIntrinsics:
        return CameraIntrinsics.from_hfov(self.width, self.height, hfov_deg)

    def __iter__(self) -> Iterator[Frame]:
        while (f := self.read()) is not None:
            yield f

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _bgr_to_rgb(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


class VideoSource(FrameSource):
    """Video file. ``loop`` restarts at the end with continuing frame ids and monotonic
    timestamps; ``realtime`` paces ``read`` to the PTS (otherwise as fast as possible)."""

    def __init__(self, path: str | Path, loop: bool = False, realtime: bool = False):
        self.path = Path(path)
        if not self.path.is_file():
            raise FileNotFoundError(f"video not found: {self.path}")
        self.loop, self.realtime = loop, realtime
        self._cap = self._open()
        self.fps = float(self._cap.get(cv2.CAP_PROP_FPS)) or 30.0
        self.width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self._next_id = 0
        self._offset_ms = 0.0  # added to PTS after each loop
        self._last_ms = -1.0
        self._t0: float | None = None

    def _open(self) -> cv2.VideoCapture:
        cap = cv2.VideoCapture(str(self.path))
        if not cap.isOpened():
            raise RuntimeError(f"cannot decode video: {self.path}")
        return cap

    def _grab(self) -> tuple[float, np.ndarray] | None:
        ok, img = self._cap.read()
        if not ok:
            return None
        # POS_MSEC after read() = PTS of the frame just decoded (FFmpeg backend); fall back to
        # the frame counter when the container has no PTS.
        pos = float(self._cap.get(cv2.CAP_PROP_POS_MSEC))
        idx = float(self._cap.get(cv2.CAP_PROP_POS_FRAMES)) - 1
        ms = pos if pos > 0 or idx == 0 else idx * 1000.0 / self.fps
        return ms, img

    def read(self) -> Frame | None:
        got = self._grab()
        if got is None and self.loop and self._next_id > 0:
            self._cap.release()
            self._cap = self._open()
            self._offset_ms = self._last_ms + 1000.0 / self.fps
            got = self._grab()
        if got is None:
            return None
        ms, img = got
        ts = self._offset_ms + ms
        self._last_ms = ts
        if self.realtime:
            now = time.monotonic()
            if self._t0 is None:
                self._t0 = now - ts / 1000.0
            wait = self._t0 + ts / 1000.0 - now
            if wait > 0:
                time.sleep(wait)
        fid = self._next_id
        self._next_id += 1
        return fid, ts, _bgr_to_rgb(img)

    def close(self) -> None:
        self._cap.release()


class ImageSequenceSource(FrameSource):
    """Sorted image files of a directory; timestamps ``i * 1000 / fps``."""

    def __init__(self, directory: str | Path, fps: float = 30.0):
        self.dir = Path(directory)
        if not self.dir.is_dir():
            raise FileNotFoundError(f"image directory not found: {self.dir}")
        self.files = sorted(p for p in self.dir.iterdir() if p.suffix.lower() in IMAGE_EXTS)
        if not self.files:
            raise FileNotFoundError(f"no images ({', '.join(IMAGE_EXTS)}) in {self.dir}")
        self.fps = float(fps)
        first = cv2.imread(str(self.files[0]), cv2.IMREAD_COLOR)
        if first is None:
            raise RuntimeError(f"cannot decode image: {self.files[0]}")
        self.height, self.width = first.shape[:2]
        self._i = 0

    def read(self) -> Frame | None:
        if self._i >= len(self.files):
            return None
        path = self.files[self._i]
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"cannot decode image: {path}")
        i = self._i
        self._i += 1
        return i, i * 1000.0 / self.fps, _bgr_to_rgb(img)


class WebcamSource(FrameSource):
    """Live camera. Timestamps are monotonic milliseconds since the first frame.

    Raises :class:`CameraUnavailableError` (with a hint) instead of crashing when the camera
    cannot be opened. ``capture_factory`` is for tests (defaults to ``cv2.VideoCapture``).
    """

    def __init__(
        self,
        index: int = 0,
        width: int = 1920,
        height: int = 1080,
        fps: int = 30,
        capture_factory: Callable[[int], Any] | None = None,
    ):
        factory = capture_factory or cv2.VideoCapture
        try:
            cap = factory(index)
        except Exception as e:  # backend-specific failures
            raise CameraUnavailableError(f"camera {index}: {e}") from e
        if cap is None or not cap.isOpened():
            raise CameraUnavailableError(
                f"camera {index} could not be opened (not connected, in use by another app, "
                "or camera permission not granted to this terminal: System Settings > "
                "Privacy & Security > Camera). Use --source <video|dir> to run without one."
            )
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, fps)
        self._cap = cap
        self.index = index
        self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or width
        self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or height
        self._next_id = 0
        self._t0: float | None = None

    def read(self) -> Frame | None:
        ok, img = self._cap.read()
        if not ok or img is None:
            return None
        now = time.monotonic()
        if self._t0 is None:
            self._t0 = now
        fid = self._next_id
        self._next_id += 1
        return fid, (now - self._t0) * 1000.0, _bgr_to_rgb(img)

    def close(self) -> None:
        self._cap.release()


class ReconnectingSource(FrameSource):
    """Wraps a live source that can drop out (camera unplugged, driver hiccup).

    ``open_fn()`` opens the underlying source (may raise ``CameraUnavailableError``). When a
    read fails the source is closed and re-opened every ``retry_s``; meanwhile ``read``
    returns None with ``connected`` False (callers keep looping, they do not treat None as
    end of stream). Frame ids and timestamps stay monotonic across reconnects.
    """

    def __init__(self, open_fn: Callable[[], FrameSource], retry_s: float = 0.5):
        self._open_fn, self.retry_s = open_fn, float(retry_s)
        self._src: FrameSource | None = open_fn()
        self.width, self.height = self._src.width, self._src.height
        self.fps = getattr(self._src, "fps", 30.0)
        self.reconnects = 0
        self.disconnects = 0
        self._last_try = 0.0
        self._next_id = 0
        self._ts_offset = 0.0
        self._last_ts = -1.0

    @property
    def connected(self) -> bool:
        return self._src is not None

    def read(self) -> Frame | None:
        if self._src is None:
            now = time.monotonic()
            if now - self._last_try < self.retry_s:
                return None
            self._last_try = now
            try:
                self._src = self._open_fn()
            except (CameraUnavailableError, OSError, RuntimeError):
                return None
            self.reconnects += 1
            self._ts_offset = self._last_ts + 1.0  # new source restarts its clock
        try:
            fr = self._src.read()
        except Exception:  # noqa: BLE001 - any backend failure counts as a dropout
            fr = None
        if fr is None:
            self._drop()
            return None
        _, ts, rgb = fr
        ts = self._ts_offset + ts
        self._last_ts = ts
        fid = self._next_id
        self._next_id += 1
        return fid, ts, rgb

    def _drop(self) -> None:
        try:
            self._src.close()
        except Exception:  # noqa: BLE001
            pass
        self._src = None
        self.disconnects += 1
        self._last_try = time.monotonic()

    def __iter__(self):
        raise TypeError("ReconnectingSource never ends; loop on read() and check connected")

    def close(self) -> None:
        if self._src is not None:
            self._src.close()
            self._src = None


def open_source(
    spec: str | Path,
    *,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    loop: bool = False,
    realtime: bool = False,
    reconnect: bool = False,
) -> FrameSource:
    """``webcam`` / ``webcam:N`` / video file / image directory -> FrameSource."""
    s = str(spec)
    if s == "webcam" or s.startswith("webcam:"):
        idx = int(s.split(":", 1)[1]) if ":" in s else 0
        if reconnect:
            return ReconnectingSource(lambda: WebcamSource(idx, width, height, fps))
        return WebcamSource(idx, width, height, fps)
    p = Path(s)
    if p.is_dir():
        return ImageSequenceSource(p, fps)
    return VideoSource(p, loop=loop, realtime=realtime)
