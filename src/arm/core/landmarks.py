"""MediaPipe Pose 33-landmark format, and its relation to the 22-joint rig.

Landmark container
------------------
``Landmarks.world`` (33,3) metres, origin at the hip midpoint; ``image`` (33,3) with x, y
normalised to the frame width/height (x right, y down) and z a relative depth on the scale
of x; ``visibility`` (33,) in [0,1]. All in the UNMIRRORED camera image.

World axes (verified, T-31: tests/test_pose.py::test_world_axes_verified)
--------------------------------------------------------------------------
Checked with mediapipe 1.3.0 PoseLandmarker ("full" model) on renders of
our own body asset (fixtures/rendered/):
- origin = hip midpoint (mean of 23/24 within 2 cm);
- +x = image right: the person's LEFT shoulder (11) has x > 0 and appears on the image right
  in the unmirrored camera image;
- +y = image down: raising the right hand makes right_wrist (16) y decrease by ~0.7 m;
- +z = away from the camera: the nose of a person facing the camera has z < the hips' z.
Hence ``MP_WORLD_TO_GLTF`` = diag(1, -1, -1) gives the glTF convention (Y up; a person facing
the camera faces +Z; their left side is +X). World z (depth) is noticeably less accurate
than x/y (e.g. nose z is about -0.3 m instead of about -0.15 m).

Landmark <-> joint mapping (used by the synthetic fixtures, T-35)
-----------------------------------------------------------------
- On a joint: shoulders 11/12 = upperarm_l/r, elbows 13/14 = lowerarm_l/r, wrists 15/16 =
  hand_l/r, hips 23/24 = thigh_l/r, knees 25/26 = calf_l/r, ankles 27/28 = foot_l/r.
- Rigid offsets measured on the rest body mesh, carried by one joint (``OFFSET_POINTS``):
  face 0-10 by ``head``; pinky/index/thumb 17-22 (knuckle level) by ``hand_*``; heels 29/30
  by ``foot_*``; foot index (toe tip) 31/32 by ``ball_*``.
MediaPipe's own points are not exactly at the rig's joint centres (e.g. its "hip" lies
outside the thigh pivot); the retarget only uses directions, and the real offset is measured
from T-36 recordings.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from arm.core.rig import Rig

NAMES = (
    "nose", "left_eye_inner", "left_eye", "left_eye_outer", "right_eye_inner", "right_eye",
    "right_eye_outer", "left_ear", "right_ear", "mouth_left", "mouth_right", "left_shoulder",
    "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist", "left_pinky",
    "right_pinky", "left_index", "right_index", "left_thumb", "right_thumb", "left_hip",
    "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle", "left_heel",
    "right_heel", "left_foot_index", "right_foot_index",
)  # fmt: skip
N_LANDMARKS = 33
IDX = {n: i for i, n in enumerate(NAMES)}

MP_WORLD_TO_GLTF = np.diag([1.0, -1.0, -1.0])  # verified, see module docstring

JOINT_POINTS: dict[int, str] = {
    11: "upperarm_l", 12: "upperarm_r", 13: "lowerarm_l", 14: "lowerarm_r",
    15: "hand_l", 16: "hand_r", 23: "thigh_l", 24: "thigh_r",
    25: "calf_l", 26: "calf_r", 27: "foot_l", 28: "foot_r",
}  # fmt: skip

_LEFT_OFFSETS: dict[int, tuple[str, tuple[float, float, float]]] = {
    # index: (carrier joint, rest-pose world position of the point, metres; glTF axes)
    1: ("head", (0.018, 1.650, 0.125)),
    2: ("head", (0.032, 1.652, 0.122)),
    3: ("head", (0.046, 1.650, 0.115)),
    7: ("head", (0.078, 1.635, 0.000)),
    9: ("head", (0.024, 1.580, 0.128)),
    17: ("hand_l", (0.579, 1.002, 0.034)),
    19: ("hand_l", (0.579, 1.002, 0.098)),
    21: ("hand_l", (0.547, 1.031, 0.108)),
    29: ("foot_l", (0.179, 0.030, -0.125)),
    31: ("ball_l", (0.236, 0.020, 0.118)),
}
_MIRROR = {1: 4, 2: 5, 3: 6, 7: 8, 9: 10, 17: 18, 19: 20, 21: 22, 29: 30, 31: 32}


def _build_offsets() -> dict[int, tuple[str, tuple[float, float, float]]]:
    out = {0: ("head", (0.0, 1.600, 0.149))}
    for i, (j, (x, y, z)) in _LEFT_OFFSETS.items():
        out[i] = (j, (x, y, z))
        rj = j[:-2] + "_r" if j.endswith("_l") else j
        out[_MIRROR[i]] = (rj, (-x, y, z))
    return dict(sorted(out.items()))


OFFSET_POINTS = _build_offsets()
assert sorted([*JOINT_POINTS, *OFFSET_POINTS]) == list(range(N_LANDMARKS))


@dataclass
class Landmarks:
    """One person's pose in one frame (see module docstring for units and axes)."""

    world: np.ndarray  # (33,3)
    image: np.ndarray  # (33,3)
    visibility: np.ndarray  # (33,)
    timestamp_ms: float = 0.0
    frame_id: int = 0

    def to_dict(self, decimals: int = 6) -> dict:
        return {
            "frame_id": int(self.frame_id),
            "timestamp_ms": round(float(self.timestamp_ms), 3),
            "world": np.round(self.world, decimals).tolist(),
            "image": np.round(self.image, decimals).tolist(),
            "visibility": np.round(self.visibility, 4).tolist(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> Landmarks:
        return cls(
            world=np.asarray(d["world"], dtype=np.float64).reshape(N_LANDMARKS, 3),
            image=np.asarray(d["image"], dtype=np.float64).reshape(N_LANDMARKS, 3),
            visibility=np.asarray(d["visibility"], dtype=np.float64).reshape(N_LANDMARKS),
            timestamp_ms=float(d.get("timestamp_ms", 0.0)),
            frame_id=int(d.get("frame_id", 0)),
        )

    def world_gltf(self) -> np.ndarray:
        """(33,3) world landmarks in glTF axes (hip midpoint origin)."""
        return self.world @ MP_WORLD_TO_GLTF.T


class LandmarkModel:
    """Precomputed per-landmark carrier joint and local-frame point for one rig."""

    def __init__(self, rig: Rig):
        self.rig = rig
        rest = rig.fk()
        self.joint = np.zeros(N_LANDMARKS, np.int64)
        self.local = np.zeros((N_LANDMARKS, 4))
        self.local[:, 3] = 1.0
        for i, name in JOINT_POINTS.items():
            self.joint[i] = rig.idx(name)
        for i, (name, p) in OFFSET_POINTS.items():
            j = rig.idx(name)
            self.joint[i] = j
            self.local[i] = np.linalg.inv(rest[j]) @ np.array([*p, 1.0])

    def positions(self, rotations=None, root: np.ndarray | None = None) -> np.ndarray:
        """(...,33,3) landmark positions in glTF world."""
        world = self.rig.fk(rotations, root)  # (...,J,4,4)
        m = world[..., self.joint, :, :]  # (...,33,4,4)
        return np.einsum("...ij,...j->...i", m, np.broadcast_to(self.local, m.shape[:-1]))[..., :3]
