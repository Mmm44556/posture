"""numpy vs Taichi collision comparison over all rom_poses x garments (T-21.b)."""

from pathlib import Path

import numpy as np

from arm.core.rig import load_rom_poses
from arm.tryon.assets import load_body, load_garment
from arm.tryon.binding import FOOTWEAR_REGIONS, allowed_faces_for, bind
from arm.tryon.collision import BodyFrame, d_min_from_d0, push_out
from arm.tryon.collision_ti import TaichiCollider
from arm.tryon.geometry import MeshProximity
from arm.tryon.manifest import EXPECTED_GARMENTS
from arm.tryon.metrics import signed_distance_to_mesh
from arm.tryon.regions import DEFAULT_PATH, load_region_map, region_ids_for
from arm.tryon.skinning import lbs


def compare(assets: Path, region_map: Path = DEFAULT_PATH) -> dict:
    """Returns max_diff, n_verts, n_mismatch (>1e-5 m), worst_pen_pct_ti, worst_mean_disp_mm_ti."""
    body = load_body(assets)
    B, rig = body.meshes[0], body.rig
    poses = load_rom_poses(assets / "body/rom_poses.json", rig)
    foot = allowed_faces_for(
        B.region, B.faces, region_ids_for(list(FOOTWEAR_REGIONS), load_region_map(region_map))
    )
    cols = {
        "all": TaichiCollider(B.faces, len(B.positions)),
        "foot": TaichiCollider(B.faces, len(B.positions), foot),
    }
    garments = {g: load_garment(assets / "garments" / g) for g in EXPECTED_GARMENTS}
    dmins = {}
    for gid, g in garments.items():
        allowed = foot if g.slot == "footwear" else None
        for m in g.meshes:
            dmins[(gid, m.name)] = d_min_from_d0(
                bind(B.positions, B.faces, m.positions, allowed).d0
            )
    out = {
        "max_diff": 0.0,
        "n_verts": 0,
        "n_mismatch": 0,
        "worst_pen_pct_ti": 0.0,
        "worst_mean_disp_mm_ti": 0.0,
    }
    for q in poses.values():
        S = rig.skin_matrices(rig.fk(q))
        bp, _ = lbs(B.positions, B.joints, B.weights, S)
        frames = {"all": BodyFrame.build(bp, B.faces), "foot": BodyFrame.build(bp, B.faces, foot)}
        for c in cols.values():
            c.set_body(bp)
        full = MeshProximity(bp, B.faces)
        for gid, g in garments.items():
            key = "foot" if g.slot == "footwear" else "all"
            pen = tot = 0
            disp = []
            for m in g.meshes:
                dm = dmins[(gid, m.name)]
                gp, _ = lbs(m.positions, m.joints, m.weights, S)
                ref = push_out(gp, frames[key], dm)
                got = cols[key].push(gp, dm)
                diff = np.abs(got - ref).max(axis=1)
                out["max_diff"] = max(out["max_diff"], float(diff.max()))
                out["n_mismatch"] += int((diff > 1e-5).sum())
                out["n_verts"] += len(gp)
                sd = signed_distance_to_mesh(got, bp, B.faces, full)
                pen += int((sd < -0.002).sum())
                tot += len(got)
                disp.append(np.linalg.norm(got - gp, axis=1))
            out["worst_pen_pct_ti"] = max(out["worst_pen_pct_ti"], 100 * pen / tot)
            out["worst_mean_disp_mm_ti"] = max(
                out["worst_mean_disp_mm_ti"], 1000 * float(np.concatenate(disp).mean())
            )
    return out


if __name__ == "__main__":  # used by the Metal test in a fresh process
    import json
    import sys

    print(json.dumps(compare(Path(sys.argv[1]), Path(sys.argv[2]))))
