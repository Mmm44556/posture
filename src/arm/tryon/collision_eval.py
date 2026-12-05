"""Collision evaluation across rom_poses x garments (used by tests and tools/collision_report)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from arm.core.rig import load_rom_poses
from arm.tryon.assets import load_body, load_garment
from arm.tryon.binding import FOOTWEAR_REGIONS, allowed_faces_for, bind
from arm.tryon.collision import BodyFrame, d_min_from_d0, push_out
from arm.tryon.geometry import MeshProximity
from arm.tryon.manifest import EXPECTED_GARMENTS
from arm.tryon.metrics import signed_distance_to_mesh
from arm.tryon.regions import DEFAULT_PATH, load_region_map, region_ids_for
from arm.tryon.skinning import lbs


def _pose_rows(args: tuple[Path, str, Path]) -> list[dict]:
    assets, pose, region_map = args
    body = load_body(assets)
    B = body.meshes[0]
    rig = body.rig
    q = load_rom_poses(assets / "body/rom_poses.json", rig)[pose]
    rmap = load_region_map(region_map)
    foot = allowed_faces_for(B.region, B.faces, region_ids_for(list(FOOTWEAR_REGIONS), rmap))
    S = rig.skin_matrices(rig.fk(q))
    bp, _ = lbs(B.positions, B.joints, B.weights, S)
    frames = {"all": BodyFrame.build(bp, B.faces), "foot": BodyFrame.build(bp, B.faces, foot)}
    full = MeshProximity(bp, B.faces)
    rows = []
    for gid in EXPECTED_GARMENTS:
        g = load_garment(assets / "garments" / gid)
        key = "foot" if g.slot == "footwear" else "all"
        pen = tot = 0
        disp = []
        t = time.perf_counter()
        for m in g.meshes:
            b = bind(B.positions, B.faces, m.positions, foot if key == "foot" else None)
            gp, _ = lbs(m.positions, m.joints, m.weights, S)
            v = push_out(gp, frames[key], d_min_from_d0(b.d0))
            sd = signed_distance_to_mesh(v, bp, B.faces, full)
            pen += int((sd < -0.002).sum())
            tot += len(v)
            disp.append(np.linalg.norm(v - gp, axis=1))
        d = np.concatenate(disp)
        rows.append(
            {
                "pose": pose,
                "garment": gid,
                "pen_pct": 100 * pen / tot,
                "mean_disp_mm": 1000 * float(d.mean()),
                "max_disp_mm": 1000 * float(d.max()),
                "seconds": time.perf_counter() - t,
            }
        )
    return rows


def collision_table(assets: Path, workers: int = 1, region_map: Path = DEFAULT_PATH) -> list[dict]:
    poses = list(load_rom_poses(assets / "body/rom_poses.json", load_body(assets).rig))
    jobs = [(Path(assets), p, Path(region_map)) for p in poses]
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(workers) as ex:
            parts = list(ex.map(_pose_rows, jobs))
    else:
        parts = [_pose_rows(j) for j in jobs]
    return [r for p in parts for r in p]
