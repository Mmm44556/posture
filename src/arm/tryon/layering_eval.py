"""Evaluate inner-pokes-through-outer for all layer pairs x rom_poses (T-22)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from arm.core.rig import load_rom_poses
from arm.tryon.assets import load_body, load_garment
from arm.tryon.binding import FOOTWEAR_REGIONS, allowed_faces_for, bind
from arm.tryon.collision import BodyFrame, d_min_from_d0, push_out
from arm.tryon.geometry import weld_map, welded_vertex_normals
from arm.tryon.layering import (
    EXCEPTIONS,
    inner_ease_extra,
    layer_pairs,
    outward_face_sign,
    poke_through_fraction,
    push_from_inner,
    ray_origins,
)
from arm.tryon.manifest import EXPECTED_GARMENTS
from arm.tryon.regions import DEFAULT_PATH, load_region_map, region_ids_for
from arm.tryon.skinning import lbs


def _pose_rows(args: tuple[Path, str, Path, bool, bool]) -> list[dict]:
    assets, pose, region_map, ease, garment_push = args
    body = load_body(assets)
    B, rig = body.meshes[0], body.rig
    rmap = load_region_map(region_map)
    garments = {g: load_garment(assets / "garments" / g) for g in EXPECTED_GARMENTS}
    foot = allowed_faces_for(B.region, B.faces, region_ids_for(list(FOOTWEAR_REGIONS), rmap))
    q = load_rom_poses(assets / "body/rom_poses.json", rig)[pose]
    S = rig.skin_matrices(rig.fk(q))
    bp, _ = lbs(B.positions, B.joints, B.weights, S)
    bpd = bp.astype(np.float64)
    rep = weld_map(B.positions.astype(np.float64))
    bn = welded_vertex_normals(bpd, B.faces, rep)
    frames = {"all": BodyFrame.build(bp, B.faces), "foot": BodyFrame.build(bp, B.faces, foot)}
    face_region = B.region[B.faces[:, 0]]

    def posed(gid: str, inner_gid: str | None = None):
        """Posed + body-pushed garment: (verts, faces, bound body region per vertex)."""
        g = garments[gid]
        key = "foot" if g.slot == "footwear" else "all"
        vs, fs, regs, off = [], [], [], 0
        for m in g.meshes:
            b = bind(B.positions, B.faces, m.positions, foot if key == "foot" else None)
            extra = 0.0
            if ease and inner_gid is not None:
                extra = inner_ease_extra(face_region[b.face], garments[inner_gid], rmap)
            gp, _ = lbs(m.positions, m.joints, m.weights, S)
            vs.append(push_out(gp, frames[key], d_min_from_d0(b.d0, extra)))
            fs.append(m.faces + off)
            regs.append(face_region[b.face])
            off += m.n_vertices
        return np.concatenate(vs).astype(np.float64), np.concatenate(fs), np.concatenate(regs)

    def rest_mesh(gid: str):
        ms = garments[gid].meshes
        v = np.concatenate([m.positions for m in ms]).astype(np.float64)
        offs = np.cumsum([0] + [m.n_vertices for m in ms[:-1]])
        return v, np.concatenate([m.faces + o for m, o in zip(ms, offs, strict=True)])

    rows = []
    for pair in layer_pairs(garments):
        shared_ids = region_ids_for(list(pair.shared), rmap)
        skip = region_ids_for(list(EXCEPTIONS.get((pair.inner, pair.outer), ())), rmap)
        iv, if_, _ = posed(pair.inner)
        ov, of, _ = posed(pair.outer, pair.inner)
        if garment_push:
            sign = outward_face_sign(*rest_mesh(pair.inner), B.positions, B.faces)
            ov = push_from_inner(ov, iv, if_, sign)
        inner, outer = (iv, if_), (ov.astype(np.float64), of)
        o, d = ray_origins(bpd, bn, B.region, [i for i in shared_ids if i not in skip])
        frac, n = poke_through_fraction(o, d, inner, outer)
        row = {
            "pose": pose,
            "inner": pair.inner,
            "outer": pair.outer,
            "pct": 100 * frac,
            "rays": n,
            "pct_raw": 100 * frac,
        }
        if skip:
            o, d = ray_origins(bpd, bn, B.region, shared_ids)
            row["pct_raw"] = 100 * poke_through_fraction(o, d, inner, outer)[0]
        rows.append(row)
    return rows


def layering_table(
    assets: Path,
    workers: int = 1,
    region_map: Path = DEFAULT_PATH,
    ease: bool = True,
    garment_push: bool = True,
) -> list[dict]:
    poses = list(load_rom_poses(assets / "body/rom_poses.json", load_body(assets).rig))
    jobs = [(Path(assets), p, Path(region_map), ease, garment_push) for p in poses]
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(workers) as ex:
            parts = list(ex.map(_pose_rows, jobs))
    else:
        parts = [_pose_rows(j) for j in jobs]
    return [r for p in parts for r in p]
