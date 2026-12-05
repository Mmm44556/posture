"""Skeleton (TRYON_RIG_v1) and forward kinematics.

Joints are indexed in *skin order* (the order JOINTS_0 refers to). joints_v1.json and
rom_poses.json use a different order: always map by name (``Rig.index``), never by index.
Rotations are ``[w, x, y, z]`` relative to each joint's rest pose in its own local frame:
node rotation = rest_r * q (rom_poses.json convention).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from arm.core import quat

RIG_NAME = "TRYON_RIG_v1"
N_JOINTS = 22


def trs_matrix(t: np.ndarray, r_wxyz: np.ndarray, s: np.ndarray) -> np.ndarray:
    """(...,4,4) = T @ R @ S for t (...,3), r (...,4 [w,x,y,z]), s (...,3)."""
    t = np.asarray(t, dtype=np.float64)
    s = np.asarray(s, dtype=np.float64)
    rot = quat.to_matrix(r_wxyz)
    shape = np.broadcast_shapes(t.shape[:-1], rot.shape[:-2], s.shape[:-1])
    m = np.zeros((*shape, 4, 4))
    m[..., :3, :3] = rot * s[..., None, :]
    m[..., :3, 3] = t
    m[..., 3, 3] = 1.0
    return m


@dataclass
class Rig:
    """Skeleton in skin joint order.

    names: joint names (index = JOINTS_0 index).
    parents: (J,) parent joint index, -1 for roots. Parents always precede children
        after ``order`` (topological order) is applied.
    rest_t / rest_r / rest_s: (J,3) metres / (J,4) [w,x,y,z] / (J,3) rest local TRS.
    ibm: (J,4,4) inverse bind matrices (row-major numpy).
    root_transform: (4,4) world transform of the root joints' non-joint ancestors (armature).
    """

    name: str
    names: list[str]
    parents: np.ndarray
    rest_t: np.ndarray
    rest_r: np.ndarray
    rest_s: np.ndarray
    ibm: np.ndarray
    root_transform: np.ndarray = field(default_factory=lambda: np.eye(4))

    def __post_init__(self) -> None:
        self.parents = np.asarray(self.parents, dtype=np.int32)
        self._index = {n: i for i, n in enumerate(self.names)}
        order: list[int] = []
        placed: set[int] = set()
        remaining = list(range(len(self.names)))
        while remaining:
            progressed = False
            for j in list(remaining):
                p = int(self.parents[j])
                if p == -1 or p in placed:
                    order.append(j)
                    placed.add(j)
                    remaining.remove(j)
                    progressed = True
            if not progressed:
                raise ValueError("rig parent graph has a cycle")
        self.order = np.asarray(order, dtype=np.int32)

    @property
    def n(self) -> int:
        return len(self.names)

    @property
    def index(self) -> dict[str, int]:
        return dict(self._index)

    def idx(self, name: str) -> int:
        try:
            return self._index[name]
        except KeyError as exc:
            raise KeyError(f"unknown joint {name!r}; known: {self.names}") from exc

    def children(self, j: int) -> list[int]:
        return [int(c) for c in np.nonzero(self.parents == j)[0]]

    # ------------------------------------------------------------------ name mapping

    def rotations_array(self, rotations: dict[str, np.ndarray] | np.ndarray | None) -> np.ndarray:
        """Dict {name: [w,x,y,z]} (missing = identity) or (...,J,4) array -> (...,J,4)."""
        if rotations is None:
            return np.tile(quat.IDENTITY, (self.n, 1))
        if isinstance(rotations, dict):
            out = np.tile(quat.IDENTITY, (self.n, 1))
            for name, q in rotations.items():
                out[self.idx(name)] = q
            return quat.normalize(out)
        arr = np.asarray(rotations, dtype=np.float64)
        if arr.shape[-2:] != (self.n, 4):
            raise ValueError(f"rotations array must be (...,{self.n},4), got {arr.shape}")
        return quat.normalize(arr)

    def from_ordered(self, order: list[str], values: np.ndarray) -> np.ndarray:
        """Reorder per-joint values listed in ``order`` (e.g. rom_poses) to skin order."""
        values = np.asarray(values)
        if len(order) != values.shape[0] or sorted(order) != sorted(self.names):
            raise ValueError("order must be a permutation of the rig joint names")
        out = np.empty_like(values)
        for k, name in enumerate(order):
            out[self.idx(name)] = values[k]
        return out

    def as_dict(self, values: np.ndarray) -> dict[str, np.ndarray]:
        return {n: np.asarray(values[i]) for i, n in enumerate(self.names)}

    # ------------------------------------------------------------------ kinematics

    def local_matrices(self, rotations=None) -> np.ndarray:
        """(...,J,4,4) local matrices with node rotation = rest_r * q."""
        q = self.rotations_array(rotations)
        r = quat.mul(self.rest_r, q)
        return trs_matrix(self.rest_t, r, self.rest_s)

    def fk(self, rotations=None, root: np.ndarray | None = None) -> np.ndarray:
        """World matrices (...,J,4,4).

        rotations: dict {name: [w,x,y,z]} or (...,J,4) in skin order (relative to rest).
        root: optional (...,4,4) transform applied on top (e.g. placement in camera space).
        """
        local = self.local_matrices(rotations)
        world = np.empty_like(local)
        base = self.root_transform if root is None else root @ self.root_transform
        for j in self.order:
            p = int(self.parents[j])
            parent = base if p == -1 else world[..., p, :, :]
            world[..., j, :, :] = parent @ local[..., j, :, :]
        return world

    def joint_positions(self, rotations=None, root: np.ndarray | None = None) -> np.ndarray:
        """(...,J,3) world joint positions."""
        return self.fk(rotations, root)[..., :3, 3]

    def skin_matrices(self, world: np.ndarray) -> np.ndarray:
        """(...,J,4,4) = world @ ibm: maps bind-pose vertices to posed vertices."""
        return world @ self.ibm

    def rest_world(self) -> np.ndarray:
        """(J,4,4) rest-pose world matrices."""
        return self.fk()

    def with_rest_positions(self, positions: np.ndarray, scale: float = 1.0) -> Rig:
        """New rig whose rest joints sit at ``positions`` (J,3, world, before ``scale``).

        Rest rotations/scales are kept; local translations and inverse bind matrices are
        recomputed so that world @ ibm = I at rest. ``scale`` uniformly scales the skeleton
        about the world origin (feet at y=0 stay on the floor).
        """
        target = np.asarray(positions, dtype=np.float64) * scale
        rest_t = self.rest_t.copy()
        world = np.empty((self.n, 4, 4))
        root_tf = self.root_transform
        for j in self.order:
            p = int(self.parents[j])
            parent_w = root_tf if p == -1 else world[p]
            rest_t[j] = (np.linalg.inv(parent_w) @ np.append(target[j], 1.0))[:3]
            world[j] = parent_w @ trs_matrix(rest_t[j], self.rest_r[j], self.rest_s[j])
        return Rig(
            name=self.name,
            names=list(self.names),
            parents=self.parents.copy(),
            rest_t=rest_t,
            rest_r=self.rest_r.copy(),
            rest_s=self.rest_s.copy(),
            ibm=np.linalg.inv(world),
            root_transform=root_tf.copy(),
        )

    def differences(self, other: Rig, atol: float = 1e-6) -> list[str]:
        """Human-readable mismatches against ``other`` (empty list = identical)."""
        if self.names != other.names:
            return [f"joint order differs: {self.names} vs {other.names}"]
        diffs: list[str] = []
        if not np.array_equal(self.parents, other.parents):
            diffs.append("parent indices differ")
        for attr in ("rest_t", "rest_r", "rest_s", "ibm", "root_transform"):
            d = float(np.max(np.abs(getattr(self, attr) - getattr(other, attr))))
            if d > atol:
                diffs.append(f"{attr} differs (max abs {d:.3g})")
        return diffs


# ---------------------------------------------------------------------- asset JSON helpers


def load_joints_json(path: str | Path) -> dict[str, dict]:
    """joints_v1.json -> {name: entry} (entry has parent, gltf position, ...)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {e["name"]: e for e in data}


def load_rom_poses(path: str | Path, rig: Rig) -> dict[str, np.ndarray]:
    """rom_poses.json -> {pose_name: (J,4) rotations in skin order}."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("rig") != RIG_NAME:
        raise ValueError(f"rom_poses rig must be {RIG_NAME}")
    order = data["joint_order"]
    return {
        p["name"]: quat.normalize(rig.from_ordered(order, np.asarray(p["rotations"], float)))
        for p in data["poses"]
    }
