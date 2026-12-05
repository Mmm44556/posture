"""Body region id -> name mapping (the asset pack ships ids 0..15 without names; T-13).

Names follow garment.json ``coverage``: torso_upper, torso_lower, neck, head and
upperarm/lowerarm/hand/thigh/calf/foot with _l/_r suffixes.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from arm.core.rig import Rig

# joint -> region name it belongs to
JOINT_GROUP: dict[str, str] = {
    "pelvis": "torso_lower",
    "spine_01": "torso_lower",
    "spine_02": "torso_upper",
    "spine_03": "torso_upper",
    "clavicle_l": "torso_upper",
    "clavicle_r": "torso_upper",
    "neck_01": "neck",
    "head": "head",
    **{
        f"{part}_{s}": f"{part}_{s}"
        for part in ("upperarm", "lowerarm", "hand", "thigh", "calf", "foot")
        for s in "lr"
    },
    "ball_l": "foot_l",
    "ball_r": "foot_r",
}
REGION_NAMES: list[str] = sorted(set(JOINT_GROUP.values()))

DEFAULT_PATH = Path("assets_meta/region_map.json")


def infer_region_names(
    region: np.ndarray,
    joints: np.ndarray,
    weights: np.ndarray,
    rig: Rig,
    positions: np.ndarray | None = None,
) -> dict[int, str]:
    """Assign each region id a unique name maximising its skin-weight share.

    region (V,) int; joints/weights (V,4). Returns {region_id: name}.
    """
    ids = np.unique(region)
    share = np.zeros((len(ids), len(REGION_NAMES)))
    col = {n: k for k, n in enumerate(REGION_NAMES)}
    for r, rid in enumerate(ids):
        sel = region == rid
        mass = np.bincount(joints[sel].ravel(), weights=weights[sel].ravel(), minlength=rig.n)
        for j, m in enumerate(mass):
            share[r, col[JOINT_GROUP[rig.names[j]]]] += m
        share[r] /= max(share[r].sum(), 1e-12)
    rows, cols = linear_sum_assignment(-share)
    mapping = {int(ids[r]): REGION_NAMES[c] for r, c in zip(rows, cols, strict=True)}
    if positions is not None:  # sanity: character's left is +X
        for rid, name in mapping.items():
            cx = positions[region == rid, 0].mean()
            if (name.endswith("_l") and cx <= 0) or (name.endswith("_r") and cx >= 0):
                raise ValueError(f"region {rid} named {name} but centroid x={cx:.3f}")
    return mapping


def save_region_map(mapping: dict[int, str], path: str | Path = DEFAULT_PATH, **extra) -> None:
    data = {"regions": {str(k): v for k, v in sorted(mapping.items())}, **extra}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_region_map(path: str | Path = DEFAULT_PATH) -> dict[int, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {int(k): v for k, v in data["regions"].items()}


def region_ids_for(names: list[str], mapping: dict[int, str]) -> list[int]:
    """Region ids for coverage names (KeyError if a name is unknown)."""
    inv = {v: k for k, v in mapping.items()}
    return [inv[n] for n in names]


# ---------------------------------------------------------------------- preview image

PALETTE = np.array(
    [
        [230, 25, 75],
        [60, 180, 75],
        [255, 225, 25],
        [0, 130, 200],
        [245, 130, 48],
        [145, 30, 180],
        [70, 240, 240],
        [240, 50, 230],
        [210, 245, 60],
        [250, 190, 212],
        [0, 128, 128],
        [220, 190, 255],
        [170, 110, 40],
        [128, 0, 0],
        [170, 255, 195],
        [128, 128, 0],
    ],
    dtype=np.uint8,
)


def render_region_preview(
    positions: np.ndarray,
    faces: np.ndarray,
    region: np.ndarray,
    mapping: dict[int, str],
    height: int = 900,
) -> np.ndarray:
    """Front and back orthographic views with flat-shaded region colours + legend.

    Returns (H, W, 3) uint8 RGB. Painter's algorithm (depth-sorted triangles), cv2 only.
    """
    import cv2

    pad = 20
    span = positions[:, 1].max() - positions[:, 1].min()
    scale = (height - 2 * pad) / span
    half_w = int(2 * np.abs(positions[:, 0]).max() * scale) + 2 * pad
    legend_w = 260
    img = np.full((height, 2 * half_w + legend_w, 3), 255, np.uint8)
    face_region = region[faces[:, 0]]
    tri = positions[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    ids = sorted(mapping)
    for view, (sign, x0) in enumerate([(1.0, 0), (-1.0, half_w)]):
        # front view looks along -Z (character faces +Z); back view mirrors X and Z
        depth = sign * tri[:, :, 2].mean(axis=1)
        order = np.argsort(depth)  # far first
        light = np.clip(sign * normals[:, 2], 0.0, 1.0) * 0.6 + 0.4
        for f in order:
            if sign * normals[f, 2] <= 0:
                continue  # back-facing for this view
            px = x0 + half_w / 2 + sign * tri[f, :, 0] * scale
            py = height - pad - (tri[f, :, 1] - positions[:, 1].min()) * scale
            pts = np.round(np.stack([px, py], 1) * 4).astype(np.int32)  # 2 bits subpixel
            color = (PALETTE[ids.index(face_region[f]) % 16] * light[f]).astype(int).tolist()
            cv2.fillPoly(img, [pts], color, lineType=cv2.LINE_AA, shift=2)
        label = "front" if view == 0 else "back"
        cv2.putText(img, label, (x0 + 10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    for k, rid in enumerate(ids):
        y = 40 + 30 * k
        x = 2 * half_w + 10
        cv2.rectangle(img, (x, y - 15), (x + 22, y + 5), PALETTE[k % 16].tolist(), -1)
        cv2.putText(
            img,
            f"{rid:2d} {mapping[rid]}",
            (x + 30, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (0, 0, 0),
            1,
            cv2.LINE_AA,
        )
    return img
