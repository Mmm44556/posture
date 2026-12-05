"""T-20: binding preprocessing."""

import time

import numpy as np
import pytest
import trimesh

from arm.tryon.assets import load_body, load_garment
from arm.tryon.binding import bind
from arm.tryon.manifest import EXPECTED_GARMENTS
from tests.conftest import ASSETS


@pytest.mark.parametrize("gid", EXPECTED_GARMENTS)
def test_binding_matches_trimesh_and_is_fast(gid):
    B = load_body(ASSETS).meshes[0]
    tm = trimesh.Trimesh(B.positions, B.faces, process=False)
    t = time.perf_counter()
    meshes = load_garment(ASSETS / "garments" / gid).meshes
    binds = [bind(B.positions, B.faces, m.positions) for m in meshes]
    assert time.perf_counter() - t < 2.0
    for m, b in zip(meshes, binds, strict=True):
        tri = B.positions[B.faces[b.face]].astype(np.float64)
        rebuilt = np.einsum("nk,nkc->nc", b.bary, tri)  # point reconstructed from binding
        ref, d_ref, _ = trimesh.proximity.closest_point(tm, m.positions)
        diff = np.linalg.norm(rebuilt - ref, axis=1)
        d_ours = np.linalg.norm(m.positions - rebuilt, axis=1)
        tie = np.abs(d_ours - d_ref) < 1e-6  # equidistant surfaces: both answers are correct
        assert (diff[~tie] < 5e-4).all(), diff[~tie].max()
        assert (d_ours <= d_ref + 1e-6).all()
        np.testing.assert_allclose(b.bary.sum(1), 1.0, atol=1e-9)
        assert (b.bary >= -1e-9).all()
