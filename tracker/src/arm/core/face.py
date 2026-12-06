"""Face landmarks for the face_tracking app (D-28): MediaPipe FaceLandmarker (478 points) and the
face packet, a second UDP datagram per frame on its own port (``bridge.face_port``).

The face packet is separate from the pose packet: 478 points would push the pose packet past
the datagram limit, and apps that do not want faces never pay for them (``--face`` turns the
model on). Packet (protocol ``v`` = 1, ``kind`` = "face"):

- ``seq`` / ``t``: same frame id and timestamp (seconds) as the pose packet and ring slot.
- ``face``: false when no face was found (then ``lm`` is empty).
- ``lm``: flat ``[x, y] * 478`` normalised UNMIRRORED image coordinates (x right, y down,
  0..1; may leave the range a little at the image border), MediaPipe Face Mesh order, 4 decimals.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from arm.core.bridge import MAX_DATAGRAM, PROTOCOL_VERSION

N_FACE = 478  # MediaPipe Face Mesh V2 points (468 mesh + 10 iris)
FACE_MODEL = "face_landmarker.task"
DEFAULT_FACE_PORT = 50556


class FaceModelMissingError(FileNotFoundError):
    pass


@dataclass
class FacePacket:
    """One frame of face landmarks (see module docstring)."""

    seq: int
    t: float
    face: bool
    lm: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))  # (478,2) unmirrored, 0..1

    def to_dict(self) -> dict:
        lm = np.round(np.asarray(self.lm, np.float64).ravel(), 4).tolist() if self.face else []
        return {"v": PROTOCOL_VERSION, "kind": "face", "seq": int(self.seq),
                "t": round(float(self.t), 6), "face": bool(self.face), "lm": lm}  # fmt: skip

    def encode(self) -> bytes:
        data = json.dumps(self.to_dict(), separators=(",", ":")).encode("utf-8")
        if len(data) > MAX_DATAGRAM:
            raise ValueError(f"face packet is {len(data)} bytes (max {MAX_DATAGRAM})")
        return data

    @classmethod
    def decode(cls, data: bytes) -> FacePacket:
        d = json.loads(data.decode("utf-8"))
        if d.get("v") != PROTOCOL_VERSION or d.get("kind") != "face":
            raise ValueError(
                f"not a v{PROTOCOL_VERSION} face packet: {d.get('v')!r} {d.get('kind')!r}"
            )
        lm = np.asarray(d["lm"], np.float64).reshape(-1, 2)
        if d["face"] and len(lm) != N_FACE:
            raise ValueError(f"{len(lm)} face points, expected {N_FACE}")
        return cls(int(d["seq"]), float(d["t"]), bool(d["face"]), lm)


def make_face_packet(seq: int, timestamp_ms: float, points: np.ndarray | None) -> FacePacket:
    """Packet from ``MediaPipeFace.process`` output ((478,3) normalised, or None)."""
    t = timestamp_ms / 1000.0
    if points is None:
        return FacePacket(seq, t, False)
    return FacePacket(seq, t, True, np.asarray(points, np.float64)[:, :2])


def face_model_path(models_dir: str | Path) -> Path:
    p = Path(models_dir) / FACE_MODEL
    if not p.is_file():
        raise FaceModelMissingError(
            f"{p} not found: run `uv run python tools/fetch_models.py` first"
        )
    return p


class MediaPipeFace:
    """MediaPipe Tasks FaceLandmarker in VIDEO mode, one face. Timestamps must increase; a
    non-increasing one is bumped by 1 ms (MediaPipe rejects it)."""

    def __init__(self, models_dir: str | Path = "models", min_confidence: float = 0.5):
        from mediapipe.tasks.python import BaseOptions, vision

        opts = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(face_model_path(models_dir))),
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=min_confidence,
            min_face_presence_confidence=min_confidence,
            min_tracking_confidence=min_confidence,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(opts)
        self._last_ts = -1

    def process(self, rgb: np.ndarray, timestamp_ms: float) -> np.ndarray | None:
        """(478,3) normalised image points (x, y in 0..1 unmirrored, z relative depth) of the
        face in an (H,W,3) uint8 RGB frame, or None."""
        import mediapipe as mp

        ts = max(int(round(timestamp_ms)), self._last_ts + 1)
        self._last_ts = ts
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        res = self._landmarker.detect_for_video(img, ts)
        if not res.face_landmarks:
            return None
        pts = np.array([[p.x, p.y, p.z] for p in res.face_landmarks[0]], np.float64)
        return pts if pts.shape == (N_FACE, 3) else None

    def close(self) -> None:
        self._landmarker.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()
