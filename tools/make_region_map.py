"""Infer body region names and write assets_meta/region_map.json + region_map.png (T-13).

Usage: uv run python tools/make_region_map.py [--assets assets] [--out assets_meta]
The PNG is for human review ([HUMAN]): check that each colour sits on the named body part.
"""

import argparse
from pathlib import Path

import cv2

from arm.tryon.assets import load_body
from arm.tryon.regions import infer_region_names, render_region_preview, save_region_map


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--out", default="assets_meta")
    args = ap.parse_args(argv)
    body = load_body(args.assets)
    m = body.meshes[0]
    mapping = infer_region_names(m.region, m.joints, m.weights, body.rig, m.positions)
    out = Path(args.out)
    save_region_map(
        mapping,
        out / "region_map.json",
        source="assets/body/tryon_body_v1.glb _REGION",
        method="unique assignment by skin-weight share per joint group (tools/make_region_map.py)",
        human_verified=False,
    )
    img = render_region_preview(m.positions, m.faces, m.region, mapping)
    cv2.imwrite(str(out / "region_map.png"), img[..., ::-1])
    for k, v in sorted(mapping.items()):
        print(f"{k:2d} {v}")
    print(f"wrote {out / 'region_map.json'} and {out / 'region_map.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
