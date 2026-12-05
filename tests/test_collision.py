"""T-21.a: numpy collision push across all rom_poses x garments.

Penetration threshold per D-11 (human decision 2026-12-05): vertices more than 2 mm inside
the body must be <= 0.1 % (originally 0); mean displacement < 3 mm.
"""

import os
from functools import cache

import numpy as np
import pytest

from arm.tryon.collision import BodyFrame, d_min_from_d0, push_out
from arm.tryon.collision_eval import collision_table
from tests.conftest import ASSETS, ROOT


@cache
def table():
    return collision_table(
        ASSETS, workers=os.cpu_count() or 1, region_map=ROOT / "assets_meta/region_map.json"
    )


def test_covers_all_poses_and_garments():
    rows = table()
    assert len(rows) == 9 * 8


@pytest.mark.parametrize("key", ["pen_pct"])
def test_penetration_within_tolerance(key):
    bad = [r for r in table() if r[key] > 0.1]
    assert not bad, bad


def test_mean_displacement_small():
    bad = [r for r in table() if r["mean_disp_mm"] >= 3.0]
    assert not bad, bad


def test_push_on_synthetic_plane():
    # two triangles forming the plane y=0 (normal +y); points below get pushed to d_min
    verts = np.array([[-1, 0, -1], [1, 0, -1], [1, 0, 1], [-1, 0, 1]], float)
    faces = np.array([[0, 2, 1], [0, 3, 2]])
    frame = BodyFrame.build(verts, faces)
    assert np.allclose(frame.normals, [0, 1, 0])
    pts = np.array([[0.1, -0.05, 0.2], [0.0, 0.001, 0.0], [0.3, 0.5, 0.0]])
    d0 = np.array([0.01, 0.01, 0.5])
    out = push_out(pts, frame, d_min_from_d0(d0))
    np.testing.assert_allclose(out[0], [0.1, 0.005, 0.2], atol=1e-6)
    np.testing.assert_allclose(out[1], [0.0, 0.005, 0.0], atol=1e-6)
    np.testing.assert_allclose(out[2], pts[2], atol=1e-6)  # far outside: untouched


def test_d_min_clamp_and_extra():
    np.testing.assert_allclose(d_min_from_d0([0.0, 0.01, 0.1]), [0.002, 0.005, 0.008])
    np.testing.assert_allclose(d_min_from_d0([0.01], extra=0.02), [0.025])
