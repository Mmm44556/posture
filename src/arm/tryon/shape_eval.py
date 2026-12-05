"""Garment penetration under each shape parameter ±1 across all rom_poses (T-14 acceptance).

Penetration = fraction of garment vertices more than 1 mm inside the body (ASSETS.md).
With ``push=True`` the collision push (T-21.a) is applied first (T-14.c).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from arm.core.rig import load_rom_poses
from arm.core.shape_basis import load_shape_basis
from arm.tryon.assets import load_body, load_garment
from arm.tryon.binding import FOOTWEAR_REGIONS, allowed_faces_for, bind
from arm.tryon.collision import BodyFrame, d_min_from_d0, push_out
from arm.tryon.geometry import MeshProximity
from arm.tryon.manifest import EXPECTED_GARMENTS
from arm.tryon.metrics import penetration_fraction
from arm.tryon.regions import DEFAULT_PATH, load_region_map, region_ids_for
from arm.tryon.shape import apply_shape
from arm.tryon.skinning import lbs

_CTX: dict = {}


def _load(assets: Path, region_map: Path) -> dict:
    if not _CTX:
        body = load_body(assets)
        B = body.meshes[0]
        rmap = load_region_map(region_map)
        _CTX.update(
            body=body,
            basis=load_shape_basis(assets / "body/body_shape_basis.json"),
            poses=load_rom_poses(assets / "body/rom_poses.json", body.rig),
            garments={g: load_garment(assets / "garments" / g) for g in EXPECTED_GARMENTS},
            foot=allowed_faces_for(B.region, B.faces, region_ids_for(list(FOOTWEAR_REGIONS), rmap)),
        )
    return _CTX


def _rows_for_shape(args: tuple[Path, dict[str, float], bool, Path]) -> list[dict]:
    assets, weights, push, region_map = args
    ctx = _load(assets, region_map)
    body, garments, foot = ctx["body"], ctx["garments"], ctx["foot"]
    meshes = [body.meshes[0]] + [m for g in garments.values() for m in g.meshes]
    owner = [g for g, G in garments.items() for _ in G.meshes]
    rig, shaped = apply_shape(body.rig, meshes, ctx["basis"], weights)
    sb, sg = shaped[0], shaped[1:]
    faces = sb.mesh.faces
    allowed = {gid: (foot if G.slot == "footwear" else None) for gid, G in garments.items()}
    dmin = []
    if push:
        for s, o in zip(sg, owner, strict=True):
            dmin.append(d_min_from_d0(bind(sb.positions, faces, s.positions, allowed[o]).d0))
    rows = []
    for pose, q in ctx["poses"].items():
        S = rig.skin_matrices(rig.fk(q))
        bp, _ = lbs(sb.positions, sb.mesh.joints, sb.mesh.weights, S)
        prox = MeshProximity(bp, faces)
        frames = {}
        if push:
            frames = {"all": BodyFrame.build(bp, faces), "foot": BodyFrame.build(bp, faces, foot)}
        for gid in garments:
            parts = []
            for k, (s, o) in enumerate(zip(sg, owner, strict=True)):
                if o != gid:
                    continue
                v = lbs(s.positions, s.mesh.joints, s.mesh.weights, S)[0]
                if push:
                    frame = frames["foot" if allowed[gid] is not None else "all"]
                    v = push_out(v, frame, dmin[k])
                parts.append(v)
            pct = 100 * penetration_fraction(np.concatenate(parts), bp, faces, prox=prox)
            rows.append({"shape": weights, "pose": pose, "garment": gid, "pct": pct})
    return rows


def penetration_table(
    assets: Path,
    shapes: list[dict[str, float]],
    workers: int = 0,
    push: bool = False,
    region_map: Path = DEFAULT_PATH,
) -> list[dict]:
    """Rows {shape, pose, garment, pct}. ``workers`` > 1 uses a process pool."""
    jobs = [(Path(assets), w, push, Path(region_map)) for w in shapes]
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(workers) as ex:
            parts = list(ex.map(_rows_for_shape, jobs))
    else:
        parts = [_rows_for_shape(j) for j in jobs]
    return [r for part in parts for r in part]


def all_shapes(basis_keys) -> list[dict[str, float]]:
    return [{}] + [{k: s} for k in basis_keys for s in (-1.0, 1.0)]


def check(rows: list[dict]) -> list[str]:
    """T-14 rule: shaped pct <= 1.5 * neutral pct + 0.5 (percentage points)."""
    neutral = {(r["pose"], r["garment"]): r["pct"] for r in rows if not r["shape"]}
    bad = []
    for r in rows:
        if not r["shape"]:
            continue
        limit = 1.5 * neutral[(r["pose"], r["garment"])] + 0.5
        if r["pct"] > limit:
            bad.append(f"{r['shape']} {r['pose']} {r['garment']}: {r['pct']:.2f}% > {limit:.2f}%")
    return bad
