"""T-15: npz cache keyed by sha1 + optional vertex welding."""

import shutil
import time

import numpy as np
import pytest

from arm.tryon.asset_cache import load_glb_cached, weld_mesh
from arm.tryon.assets import load_glb
from tests.conftest import ASSETS

SHOE = ASSETS / "garments/shoe_boot_brown_01/garment.glb"


def _best_time(fn, n=7):
    best = float("inf")
    for _ in range(n):
        t = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t)
    return best


@pytest.mark.parametrize(
    "path",
    [SHOE, ASSETS / "garments/top_tee_white_01/garment.glb", ASSETS / "body/tryon_body_v1.glb"],
)
def test_second_load_5x_faster(tmp_path, path):
    load_glb_cached(path, tmp_path)  # populate
    uncached = _best_time(lambda: load_glb(path))
    cached = _best_time(lambda: load_glb_cached(path, tmp_path))
    assert uncached / cached > 5.0, f"{uncached * 1e3:.1f} ms vs {cached * 1e3:.1f} ms"


def test_cached_equals_uncached(tmp_path):
    a = load_glb(SHOE)
    load_glb_cached(SHOE, tmp_path)
    b = load_glb_cached(SHOE, tmp_path)
    assert b.rig.differences(a.rig, atol=0.0) == []
    for ma, mb in zip(a.meshes, b.meshes, strict=True):
        assert ma.name == mb.name
        for attr in (
            "positions",
            "normals",
            "uv",
            "faces",
            "joints",
            "weights",
            "region",
            "sim_weight",
        ):
            np.testing.assert_array_equal(getattr(ma, attr), getattr(mb, attr))
        assert list(ma.morph_positions) == list(mb.morph_positions)
        for k in ma.morph_positions:
            np.testing.assert_array_equal(ma.morph_positions[k], mb.morph_positions[k])
            np.testing.assert_array_equal(ma.morph_normals[k], mb.morph_normals[k])
        assert ma.material.base_color.data == mb.material.base_color.data
        assert ma.material.normal_scale == mb.material.normal_scale


def test_cache_key_follows_content(tmp_path):
    src = tmp_path / "a.glb"
    shutil.copy(SHOE, src)
    cache = tmp_path / "cache"
    load_glb_cached(src, cache)
    assert len(list(cache.glob("*.npz"))) == 1
    shutil.copy(ASSETS / "body/tryon_body_v1.glb", src)  # same path, new content
    assert load_glb_cached(src, cache).meshes[0].n_vertices == 6183
    assert len(list(cache.glob("*.npz"))) == 2


def test_corrupt_cache_is_rebuilt(tmp_path):
    load_glb_cached(SHOE, tmp_path)
    (npz,) = tmp_path.glob("*.npz")
    npz.write_bytes(b"garbage")
    assert load_glb_cached(SHOE, tmp_path).meshes[0].n_vertices == 14465


def test_weld_reduces_shoe_vertices_and_keeps_geometry():
    for m in load_glb(SHOE).meshes:
        w = weld_mesh(m, normal_angle_deg=30.0)
        assert w.n_vertices < 0.5 * m.n_vertices
        assert w.n_faces == m.n_faces
        # every face keeps its corner positions, uvs and weights
        np.testing.assert_array_equal(w.positions[w.faces], m.positions[m.faces])
        np.testing.assert_array_equal(w.uv[w.faces], m.uv[m.faces])
        np.testing.assert_array_equal(w.weights[w.faces], m.weights[m.faces])
        for k in m.morph_positions:
            np.testing.assert_array_equal(
                w.morph_positions[k][w.faces], m.morph_positions[k][m.faces]
            )
        cos = np.einsum("fki,fki->fk", w.normals[w.faces], m.normals[m.faces])
        assert cos.min() > np.cos(np.radians(30.0)) - 1e-4


def test_strict_weld_only_merges_exact_duplicates():
    m = load_glb(SHOE).meshes[0]
    assert weld_mesh(m).n_vertices == m.n_vertices  # flat-shaded: normals all differ
    # duplicate a vertex exactly: strict weld removes it
    from dataclasses import replace

    dup = replace(
        m,
        positions=np.vstack([m.positions, m.positions[:1]]),
        normals=np.vstack([m.normals, m.normals[:1]]),
        uv=np.vstack([m.uv, m.uv[:1]]),
        joints=np.vstack([m.joints, m.joints[:1]]),
        weights=np.vstack([m.weights, m.weights[:1]]),
        weights_raw=np.vstack([m.weights_raw, m.weights_raw[:1]]),
        region_raw=np.append(m.region_raw, m.region_raw[0]),
        region=np.append(m.region, m.region[0]),
        sim_weight=np.append(m.sim_weight, m.sim_weight[0]),
        morph_positions={k: np.vstack([v, v[:1]]) for k, v in m.morph_positions.items()},
        morph_normals={k: np.vstack([v, v[:1]]) for k, v in m.morph_normals.items()},
    )
    assert weld_mesh(dup).n_vertices == m.n_vertices
