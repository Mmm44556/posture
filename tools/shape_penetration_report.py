"""Garment penetration under each shape parameter ±1 across all rom_poses (T-14 acceptance).

Usage: uv run python tools/shape_penetration_report.py [--out reports/shape_penetration.json]
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np

from arm.core.rig import load_rom_poses
from arm.core.shape_basis import load_shape_basis
from arm.tryon.assets import load_body, load_garment
from arm.tryon.geometry import MeshProximity
from arm.tryon.manifest import EXPECTED_GARMENTS
from arm.tryon.metrics import penetration_fraction
from arm.tryon.shape import apply_shape
from arm.tryon.skinning import lbs

_CTX: dict = {}


def _load(assets: Path) -> dict:
    if not _CTX:
        body = load_body(assets)
        _CTX.update(
            body=body,
            basis=load_shape_basis(assets / "body/body_shape_basis.json"),
            poses=load_rom_poses(assets / "body/rom_poses.json", body.rig),
            garments={g: load_garment(assets / "garments" / g) for g in EXPECTED_GARMENTS},
        )
    return _CTX


def _rows_for_shape(args: tuple[Path, dict[str, float]]) -> list[dict]:
    assets, weights = args
    ctx = _load(assets)
    body, garments = ctx["body"], ctx["garments"]
    meshes = [body.meshes[0]] + [m for g in garments.values() for m in g.meshes]
    owner = [g for g, G in garments.items() for _ in G.meshes]
    rig, shaped = apply_shape(body.rig, meshes, ctx["basis"], weights)
    sb, sg = shaped[0], shaped[1:]
    rows = []
    for pose, q in ctx["poses"].items():
        S = rig.skin_matrices(rig.fk(q))
        bp, _ = lbs(sb.positions, sb.mesh.joints, sb.mesh.weights, S)
        prox = MeshProximity(bp, sb.mesh.faces)
        for gid in garments:
            pts = np.concatenate(
                [
                    lbs(s.positions, s.mesh.joints, s.mesh.weights, S)[0]
                    for s, o in zip(sg, owner, strict=True)
                    if o == gid
                ]
            )
            pct = 100 * penetration_fraction(pts, bp, sb.mesh.faces, prox=prox)
            rows.append({"shape": weights, "pose": pose, "garment": gid, "pct": pct})
    return rows


def penetration_table(assets: Path, shapes: list[dict[str, float]], workers: int = 0) -> list[dict]:
    """Rows {shape, pose, garment, pct}. ``workers`` > 1 uses a process pool."""
    jobs = [(Path(assets), w) for w in shapes]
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--out", default="reports/shape_penetration.json")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    args = ap.parse_args(argv)
    t = time.time()
    keys = load_shape_basis(Path(args.assets) / "body/body_shape_basis.json").shape_keys
    rows = penetration_table(Path(args.assets), all_shapes(keys), args.workers)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rows, indent=1))
    bad = check(rows)
    worst = max((r for r in rows if r["shape"]), key=lambda r: r["pct"])
    print(f"{len(rows)} measurements in {time.time() - t:.1f}s; worst shaped: {worst}")
    print("\n".join(bad) if bad else "OK: all within 1.5x neutral + 0.5pp")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
