"""Synthetic landmark generation (T-35): rig FK -> 33 MediaPipe-style landmarks.

Pipeline: rotations (relative to rest, [w,x,y,z]) + root transform -> FK -> 33 points in
glTF world (``landmark_positions``) -> virtual camera (``SyntheticCamera``) -> world
(camera axes, hip-midpoint origin; see ``arm.core.landmarks``) and normalised image coords,
with optional Gaussian noise and occlusion (visibility 0, larger noise). Deterministic given
the seed, so a fixture can be regenerated from the parameters stored in it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from arm.core import quat
from arm.core.capture import CameraIntrinsics
from arm.core.landmarks import JOINT_POINTS, N_LANDMARKS, OFFSET_POINTS, Landmarks
from arm.core.rig import Rig, trs_matrix

# Hinge axes in the joint's local frame, positive angle = flexion (from rom_poses.json:
# elbows_flex_120 and half_squat).
ELBOW_AXIS = np.array([1.0, 0.0, 0.0])
KNEE_AXIS = {
    "calf_l": np.array([-0.994, 0.105, 0.008]),
    "calf_r": np.array([-0.994, -0.105, -0.008]),
}
# Max rotation angle (deg) about a random axis, per joint, for random poses.
SPINE = ("spine_01", "spine_02", "spine_03")
SPINE_CAP_DEG = 30  # whole-spine rotation, split equally (in world terms) over SPINE
RANDOM_CAP_DEG = {
    "neck_01": 15, "head": 25,
    "clavicle_l": 8, "clavicle_r": 8, "upperarm_l": 100, "upperarm_r": 100,
    "hand_l": 35, "hand_r": 35, "thigh_l": 45, "thigh_r": 45, "foot_l": 20, "foot_r": 20,
}  # fmt: skip
ELBOW_MAX_DEG, KNEE_MAX_DEG = 140, 110
HIP_IDX = (23, 24)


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


@dataclass
class SyntheticCamera:
    """Pinhole camera at ``position`` (glTF world) looking along -Z, Y up, unmirrored."""

    intrinsics: CameraIntrinsics
    position: tuple[float, float, float] = (0.0, 1.0, 3.2)

    def to_camera(self, p: np.ndarray) -> np.ndarray:
        """glTF world (...,3) -> OpenCV camera coords (x right, y down, z forward)."""
        d = np.asarray(p, dtype=np.float64) - np.asarray(self.position)
        return d * np.array([1.0, -1.0, -1.0])

    def project(self, pc: np.ndarray) -> np.ndarray:
        """Camera coords (...,3) -> pixel (...,2)."""
        k = self.intrinsics
        return np.stack([k.fx * pc[..., 0] / pc[..., 2] + k.cx,
                         k.fy * pc[..., 1] / pc[..., 2] + k.cy], -1)  # fmt: skip

    def as_dict(self) -> dict:
        k = self.intrinsics
        return {"fx": k.fx, "fy": k.fy, "cx": k.cx, "cy": k.cy, "width": k.width,
                "height": k.height, "position": list(self.position)}  # fmt: skip

    @classmethod
    def from_dict(cls, d: dict) -> SyntheticCamera:
        k = CameraIntrinsics(d["fx"], d["fy"], d["cx"], d["cy"], d["width"], d["height"])
        return cls(k, tuple(d["position"]))


def default_camera() -> SyntheticCamera:
    return SyntheticCamera(CameraIntrinsics.from_hfov(1920, 1080, 60.0))


def observe(
    points_gltf: np.ndarray,
    camera: SyntheticCamera,
    rng: np.random.Generator | None = None,
    world_sigma: float = 0.0,
    image_sigma: float = 0.0,
    occluded: np.ndarray | None = None,
    occluded_sigma: float = 0.03,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(33,3) glTF points -> (world (33,3), image (33,3), visibility (33,)) MediaPipe-style.

    Noise is drawn in a fixed order (world then image) so results are reproducible.
    """
    pc = camera.to_camera(points_gltf)
    hip = pc[list(HIP_IDX)].mean(axis=0)
    world = pc - hip
    k = camera.intrinsics
    px = camera.project(pc)
    z_img = (pc[:, 2] - hip[2]) * k.fx / (hip[2] * k.width)
    image = np.column_stack([px[:, 0] / k.width, px[:, 1] / k.height, z_img])
    vis = np.ones(N_LANDMARKS)
    occ = np.zeros(N_LANDMARKS, bool) if occluded is None else np.asarray(occluded, bool)
    if rng is not None:
        ws = np.where(occ, occluded_sigma, world_sigma)[:, None]
        is_ = np.where(occ, occluded_sigma / 2, image_sigma)[:, None]
        world = world + rng.normal(size=world.shape) * ws
        image = image + rng.normal(size=image.shape) * is_
    vis[occ] = 0.0
    return world, image, vis


def spine_rotations(rig: Rig, total: np.ndarray) -> dict[str, np.ndarray]:
    """Local rotations of SPINE that split the world rotation ``total`` ([w,x,y,z]) into three
    equal world-frame parts (the model the retarget assumes, like rom_poses twist_*_30):
    q_j = W_rest[j]^-1 * total^(1/3) * W_rest[j]."""
    axis, ang = quat.to_axis_angle(total)
    third = quat.from_axis_angle(axis, ang / 3)
    wr = quat.from_matrix(rig.fk()[:, :3, :3])
    return {
        n: quat.mul(quat.conjugate(wr[rig.idx(n)]), quat.mul(third, wr[rig.idx(n)])) for n in SPINE
    }


def random_rotations(rig: Rig, rng: np.random.Generator) -> np.ndarray:
    """(J,4) a random plausible pose: capped random-axis rotations, a smoothly bent spine
    (one rotation split over three segments), hinge elbows and knees."""
    q = np.tile(quat.IDENTITY, (rig.n, 1))
    total = quat.from_axis_angle(rng.normal(size=3), np.radians(rng.uniform(0, SPINE_CAP_DEG)))
    for name, qs in spine_rotations(rig, total).items():
        q[rig.idx(name)] = qs
    for name, cap in RANDOM_CAP_DEG.items():
        axis = rng.normal(size=3)
        q[rig.idx(name)] = quat.from_axis_angle(axis, np.radians(rng.uniform(0, cap)))
    for name in ("lowerarm_l", "lowerarm_r"):
        q[rig.idx(name)] = quat.from_axis_angle(
            ELBOW_AXIS, np.radians(rng.uniform(0, ELBOW_MAX_DEG))
        )
    for name, axis in KNEE_AXIS.items():
        q[rig.idx(name)] = quat.from_axis_angle(axis, np.radians(rng.uniform(0, KNEE_MAX_DEG)))
    return q


def root_matrix(yaw_deg: float = 0.0, offset: tuple[float, float, float] = (0, 0, 0)) -> np.ndarray:
    """(4,4) placement of the whole rig: yaw about +Y, then translation (metres)."""
    r = quat.from_axis_angle([0.0, 1.0, 0.0], np.radians(yaw_deg))
    return trs_matrix(np.asarray(offset, float), r, np.ones(3))


def smoothstep(t: np.ndarray) -> np.ndarray:
    return t * t * (3 - 2 * t)


def keyframe_sequence(
    keys: np.ndarray, roots: np.ndarray, frames_per_key: int
) -> tuple[np.ndarray, np.ndarray]:
    """Interpolate K key poses (K,J,4) and root params (K,4: yaw_deg, x, y, z) with eased
    slerp / lerp -> ((T,J,4), (T,4)), T = (K-1)*frames_per_key + 1."""
    qs, rs = [], []
    for k in range(len(keys) - 1):
        for f in range(frames_per_key):
            t = smoothstep(f / frames_per_key)
            qs.append(quat.slerp(keys[k], keys[k + 1], t))
            rs.append((1 - t) * roots[k] + t * roots[k + 1])
    qs.append(quat.normalize(keys[-1]))
    rs.append(roots[-1])
    return np.asarray(qs), np.asarray(rs)


def frames_to_landmarks(
    model: LandmarkModel,
    rotations: np.ndarray,
    roots: np.ndarray,
    camera: SyntheticCamera,
    fps: float = 30.0,
    seed: int | None = None,
    world_sigma: float = 0.0,
    image_sigma: float = 0.0,
    occlusion: np.ndarray | None = None,
) -> list[Landmarks]:
    """rotations (T,J,4), roots (T,4: yaw_deg, x, y, z), occlusion (T,33) bool -> landmarks."""
    rng = np.random.default_rng(seed) if seed is not None else None
    out = []
    for t in range(len(rotations)):
        root = root_matrix(roots[t][0], tuple(roots[t][1:]))
        p = model.positions(rotations[t], root)
        occ = None if occlusion is None else occlusion[t]
        w, im, vis = observe(p, camera, rng, world_sigma, image_sigma, occ)
        out.append(Landmarks(w, im, vis, timestamp_ms=t * 1000.0 / fps, frame_id=t))
    return out


# --------------------------------------------------------------------------- fixture files

FIXTURE_VERSION = 1


def fixture_dict(
    name: str,
    rig: Rig,
    rotations: np.ndarray,
    roots: np.ndarray,
    camera: SyntheticCamera,
    fps: float,
    noise: dict,
    occlusion: np.ndarray | None,
    landmarks: list[Landmarks],
    labels: list[str] | None = None,
) -> dict:
    """JSON-ready fixture. ``noise`` = {seed, world_sigma, image_sigma} (seed None = clean)."""
    occ = [] if occlusion is None else [[int(t), int(i)] for t, i in np.argwhere(occlusion)]
    frames = []
    for t, lm in enumerate(landmarks):
        f = lm.to_dict()
        f["rotations"] = np.round(rotations[t], 9).tolist()
        f["root"] = np.round(roots[t], 9).tolist()
        if labels is not None:
            f["label"] = labels[t]
        frames.append(f)
    return {
        "version": FIXTURE_VERSION,
        "name": name,
        "fps": fps,
        "joint_order": list(rig.names),
        "camera": camera.as_dict(),
        "noise": noise,
        "occlusion": occ,  # [frame, landmark] pairs with visibility 0
        "frames": frames,
    }


def regenerate(fixture: dict, model: LandmarkModel) -> list[Landmarks]:
    """Recompute the landmarks of a fixture from its stored generation parameters."""
    if list(model.rig.names) != fixture["joint_order"]:
        raise ValueError("fixture joint_order differs from the rig")
    rot = np.array([f["rotations"] for f in fixture["frames"]])
    roots = np.array([f["root"] for f in fixture["frames"]])
    occ = None
    if fixture["occlusion"]:
        occ = np.zeros((len(rot), N_LANDMARKS), bool)
        for t, i in fixture["occlusion"]:
            occ[t, i] = True
    n = fixture["noise"]
    return frames_to_landmarks(
        model, rot, roots, SyntheticCamera.from_dict(fixture["camera"]), fixture["fps"],
        n.get("seed"), n.get("world_sigma", 0.0), n.get("image_sigma", 0.0), occ,
    )  # fmt: skip


def load_fixture_landmarks(fixture: dict) -> list[Landmarks]:
    return [Landmarks.from_dict(f) for f in fixture["frames"]]
