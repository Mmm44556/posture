"""T-22: inner garment poking through the outer one, all legal layer pairs x rom_poses.

Acceptance: < 0.5 % of rays (A5 neck rays of hoodie-under-jacket excluded, see EXCEPTIONS).
The elbows_flex_120 x jacket rows do not meet it yet (T-22.b, BLOCKED on a human decision):
they are listed in BLOCKED, asserted strict-xfail (an improvement turns them into XPASS =
failure, so the list must be updated) and regression-locked at their current value.
"""

import os
from functools import cache

import numpy as np
import pytest

from arm.tryon.assets import load_garment
from arm.tryon.layering import (
    EXCEPTIONS,
    layer_pairs,
    poke_through_fraction,
    push_from_inner,
)
from arm.tryon.layering_eval import layering_table
from arm.tryon.manifest import EXPECTED_GARMENTS
from tests.conftest import ASSETS, ROOT

LIMIT_PCT = 0.5
# (pose, inner, outer) -> worst value measured 2026-12-05 (percent of rays)
BLOCKED = {
    ("elbows_flex_120", "top_hoodie_grey_01", "outer_jacket_navy_01"): 2.857,
    ("elbows_flex_120", "top_tee_white_01", "outer_jacket_navy_01"): 1.321,
}


@cache
def table() -> dict[tuple[str, str, str], dict]:
    rows = layering_table(
        ASSETS, workers=os.cpu_count() or 1, region_map=ROOT / "assets_meta/region_map.json"
    )
    return {(r["pose"], r["inner"], r["outer"]): r for r in rows}


@cache
def garments():
    return {g: load_garment(ASSETS / "garments" / g) for g in EXPECTED_GARMENTS}


def test_layer_pairs_are_legal():
    pairs = layer_pairs(garments())
    g = garments()
    assert len(pairs) == 14
    for p in pairs:
        assert g[p.inner].layer < g[p.outer].layer
        assert g[p.inner].slot != g[p.outer].slot
        assert p.shared
    assert set(EXCEPTIONS) <= {(p.inner, p.outer) for p in pairs}


def _sphere(r: float):
    import trimesh

    m = trimesh.creation.icosphere(subdivisions=3, radius=r)
    return np.asarray(m.vertices), np.asarray(m.faces)


def test_poke_through_on_concentric_spheres():
    rng = np.random.default_rng(0)
    d = rng.normal(size=(200, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    o = 0.10 * d
    small, big = _sphere(0.11), _sphere(0.12)
    assert poke_through_fraction(o, d, small, big) == (0.0, 200)
    frac, n = poke_through_fraction(o, d, big, small)
    assert (frac, n) == (1.0, 200)


def test_push_from_inner_plane():
    # inner: plane z=0 (normal +z); outer points at z in [-5, 5] mm above the plane centre
    iv = np.array([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]], float)
    if_ = np.array([[0, 1, 2], [0, 2, 3]])
    z = np.linspace(-0.005, 0.005, 11)
    ov = np.stack([np.zeros_like(z), np.zeros_like(z), z], 1)
    out = push_from_inner(ov, iv, if_, np.ones(2), gap=0.003)
    np.testing.assert_allclose(out[:, 2], np.maximum(z, 0.003), atol=1e-6)
    far = push_from_inner(ov - [0, 0, 0.1], iv, if_, np.ones(2), max_dist=0.03)
    np.testing.assert_allclose(far, ov - [0, 0, 0.1], atol=1e-6)  # beyond max_dist: untouched


@pytest.mark.slow
def test_covers_all_pairs_and_poses():
    assert len(table()) == 9 * 14


@pytest.mark.slow
def test_poke_through_below_limit():
    bad = {k: r["pct"] for k, r in table().items() if k not in BLOCKED and r["pct"] >= LIMIT_PCT}
    assert not bad, bad


@pytest.mark.slow
@pytest.mark.xfail(strict=True, reason="T-22.b: elbow-pit LBS fold, awaiting human decision")
@pytest.mark.parametrize("key", sorted(BLOCKED))
def test_blocked_rows_meet_limit(key):
    assert table()[key]["pct"] < LIMIT_PCT


@pytest.mark.slow
@pytest.mark.parametrize("key", sorted(BLOCKED))
def test_blocked_rows_do_not_regress(key):
    assert table()[key]["pct"] <= BLOCKED[key] + 1e-3
