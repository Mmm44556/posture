"""T-13: region id -> name map."""

import json
from functools import cache

import numpy as np

from arm.tryon.assets import load_body
from arm.tryon.regions import (
    REGION_NAMES,
    infer_region_names,
    load_region_map,
    region_ids_for,
    render_region_preview,
)
from tests.conftest import ASSETS, ROOT


@cache
def inferred():
    b = load_body(ASSETS)
    m = b.meshes[0]
    return infer_region_names(m.region, m.joints, m.weights, b.rig, m.positions)


def test_all_16_regions_named_uniquely():
    mapping = inferred()
    assert sorted(mapping) == list(range(16))
    assert sorted(mapping.values()) == sorted(REGION_NAMES)


def test_committed_map_matches_inference():
    assert load_region_map(ROOT / "assets_meta/region_map.json") == inferred()


def test_every_coverage_name_is_known():
    mapping = load_region_map(ROOT / "assets_meta/region_map.json")
    for f in sorted((ASSETS / "garments").glob("*/garment.json")):
        cov = json.loads(f.read_text())["coverage"]
        assert len(region_ids_for(cov, mapping)) == len(cov), f.parent.name


def test_left_regions_on_plus_x():
    b = load_body(ASSETS).meshes[0]
    for rid, name in inferred().items():
        cx = b.positions[b.region == rid, 0].mean()
        if name.endswith("_l"):
            assert cx > 0
        elif name.endswith("_r"):
            assert cx < 0
        else:
            assert abs(cx) < 0.01


def test_preview_png_not_blank():
    b = load_body(ASSETS).meshes[0]
    img = render_region_preview(b.positions, b.faces, b.region, inferred(), height=300)
    colored = np.any(img < 250, axis=2).mean()
    assert img.ndim == 3 and 0.1 < colored < 0.9
    assert len(np.unique(img.reshape(-1, 3), axis=0)) > 16
