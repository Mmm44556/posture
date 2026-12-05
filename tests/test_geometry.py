import numpy as np
import trimesh

from arm.tryon.assets import load_body
from arm.tryon.geometry import (
    TIE_EPS,
    MeshProximity,
    closest_point_on_triangles,
    vertex_normals,
    weld_map,
)
from tests.conftest import ASSETS


def test_closest_point_matches_trimesh():
    b = load_body(ASSETS).meshes[0]
    rng = np.random.default_rng(0)
    pts = b.positions[rng.choice(b.n_vertices, 3000)] + rng.normal(scale=0.03, size=(3000, 3))
    cp, d, f = MeshProximity(b.positions, b.faces).query(pts)
    tm = trimesh.Trimesh(b.positions, b.faces, process=False)
    _, d_ref, _ = trimesh.proximity.closest_point(tm, pts)
    # never farther than trimesh; trimesh is occasionally up to ~15 um worse than exact
    assert (d <= d_ref + TIE_EPS + 1e-9).all()  # ties within TIE_EPS pick the smaller face id
    assert np.abs(d - d_ref).max() < 1e-4
    np.testing.assert_allclose(np.linalg.norm(cp - pts, axis=1), d, atol=1e-9)


def test_closest_point_regions_of_a_triangle():
    a, b, c = np.array([[0.0, 0, 0]]), np.array([[1.0, 0, 0]]), np.array([[0.0, 1, 0]])
    cases = {
        (0.2, 0.2, 1.0): ([0.2, 0.2, 0], [0.6, 0.2, 0.2]),  # interior
        (-1.0, -1.0, 0.0): ([0, 0, 0], [1, 0, 0]),  # vertex a
        (2.0, -0.5, 0.0): ([1, 0, 0], [0, 1, 0]),  # vertex b
        (0.5, -1.0, 0.0): ([0.5, 0, 0], [0.5, 0.5, 0]),  # edge ab
        (1.0, 1.0, 0.0): ([0.5, 0.5, 0], [0, 0.5, 0.5]),  # edge bc
    }
    for p, (exp_pt, exp_bary) in cases.items():
        pt, bary = closest_point_on_triangles(np.array([p]), a, b, c)
        np.testing.assert_allclose(pt[0], exp_pt, atol=1e-12)
        np.testing.assert_allclose(bary[0], exp_bary, atol=1e-12)


def test_weld_and_normals():
    b = load_body(ASSETS).meshes[0]
    rep = weld_map(b.positions.astype(np.float64))
    assert len(np.unique(rep)) == 5462  # trimesh merged count; body is watertight after welding
    n = vertex_normals(b.positions.astype(np.float64), rep[b.faces])[rep]
    assert np.all(np.einsum("ij,ij->i", n, b.normals) > 0.5)
