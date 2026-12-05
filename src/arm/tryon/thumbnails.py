"""Lit garment thumbnails for the gesture menu (T-63; replaces the unlit previews, ASSETS A10).

Each garment is dressed on the rest-pose body (collision on), the body is kept as a depth-
only occluder (inside faces hidden), and the camera is framed on the garment's bounding box
with a slight turn. Output: RGBA (transparent background), ``size`` x ``size``.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from arm.core import quat
from arm.core.capture import CameraIntrinsics
from arm.core.rig import load_rom_poses
from arm.tryon.assets import load_body, load_garment, load_garment_index
from arm.tryon.dress import Dresser
from arm.tryon.regions import DEFAULT_PATH, load_region_map
from arm.tryon.render import Renderer

HFOV_DEG = 30.0


def framing(points: np.ndarray, k: CameraIntrinsics, yaw_deg: float = 15.0,
            fill: float = 0.85) -> np.ndarray:  # fmt: skip
    """Model -> gl 4x4 that turns the points by ``yaw_deg`` about +Y and puts their bounding
    box centre on the optical axis, at a distance where it fills ``fill`` of the frame."""
    r = quat.to_matrix(quat.from_axis_angle([0, 1, 0], np.radians(yaw_deg)))
    p = points @ r.T
    lo, hi = p.min(0), p.max(0)
    centre, ext = (lo + hi) / 2, hi - lo
    half = max(ext[0] * k.fx / k.width, ext[1] * k.fy / k.height) / 2 / fill  # in focal units
    dist = half * 2 + ext[2] / 2
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = np.array([0.0, 0.0, -dist]) - centre
    return m


def _left_only(mesh):
    """Faces of the left shoe of a pair (rest x > 0: the character's left)."""
    keep = (mesh.positions[mesh.faces][:, :, 0] > 0).all(axis=1)
    return replace(mesh, faces=mesh.faces[keep])


def render_thumbnail(dresser: Dresser, rest_q: np.ndarray, size: int = 256,
                     yaw_deg: float | None = None) -> np.ndarray:  # fmt: skip
    """RGBA uint8 (size,size,4) of the dresser's current outfit. Footwear shows the left
    shoe only, turned to a three-quarter view of its outer side."""
    k = CameraIntrinsics.from_hfov(size, size, HFOV_DEG)
    posed = dresser.pose(rest_q)
    meshes, pts = {}, []
    for it in dresser.items:
        m = it.garment.meshes[it.index]
        p = posed[it.key][0]
        if it.footwear:
            m = _left_only(m)  # shoes are one mesh per foot: the right one ends up empty
            if len(m.faces) == 0:
                continue
            p_sel = p[np.unique(m.faces)]
        else:
            p_sel = p
        meshes[it.key] = m
        pts.append(p_sel)
    foot = all(it.footwear for it in dresser.items)
    yaw = (-45.0 if foot else 15.0) if yaw_deg is None else yaw_deg
    r = Renderer(k)
    r.set_root(framing(np.concatenate(pts), k, yaw))
    r.set_body(dresser.mesh("body"))
    r.update("body", *posed["body"])
    for key, m in meshes.items():
        r.add_garment(key, m)
        r.update(key, *posed[key])
    return r.render()


def make_thumbnails(assets_dir: str | Path, out_dir: str | Path, size: int = 256,
                    region_map: Path = DEFAULT_PATH) -> dict[str, Path]:  # fmt: skip
    """Write ``<out_dir>/<garment id>.png`` for every garment in the index."""
    assets_dir, out_dir = Path(assets_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    body = load_body(assets_dir)
    rest = load_rom_poses(assets_dir / "body/rom_poses.json", body.rig)["rest"]
    dresser = Dresser(body, [], load_region_map(region_map))
    out = {}
    for g in load_garment_index(assets_dir):
        dresser.set_garments([load_garment(assets_dir / "garments" / g["id"], body.rig)])
        img = render_thumbnail(dresser, rest, size)
        path = out_dir / f"{g['id']}.png"
        cv2.imwrite(str(path), cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA))
        out[g["id"]] = path
    return out
