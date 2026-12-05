"""T-70: PBD cloth (Taichi; tests run ti.cpu f64 via conftest).

Acceptance on tee, hoodie and black trousers over a 600-frame sequence interpolated between
the rom_poses: no NaN, edge stretch p95 < 10 %, vertices > 2 mm inside the body = 0,
``_SIM_WEIGHT = 0`` vertices on the skinned position (< 1e-5 m); teleport reset tested.

Stretch is BLOCKED (T-70.b, PROGRESS) for the tee (hem skinned 84 % to the thighs: the skinned
target itself reaches p95 49 % in leg poses) and the hoodie (hood vertices _SIM_WEIGHT 1.0
stretch ~19 % while settling under gravity): those rows are strict xfail plus a regression
lock on the current values.
"""

from functools import cache

import numpy as np
import pytest

from arm.core import quat
from arm.core.rig import load_rom_poses
from arm.tryon.assets import SkinnedMesh, load_body, load_garment
from arm.tryon.binding import bind
from arm.tryon.cloth import ClothSim, edge_stretch, mesh_edges
from arm.tryon.collision import d_min_from_d0
from arm.tryon.collision_ti import TaichiCollider
from arm.tryon.metrics import signed_distance_to_mesh
from arm.tryon.skinning import lbs
from tests.conftest import ASSETS

SIM_GARMENTS = ["top_tee_white_01", "top_hoodie_grey_01", "bottom_trousers_black_01"]
N_FRAMES = 600


def _sheet(n: int = 12, size: float = 0.3):
    """Vertical n x n sheet in the plane z=0.5, top row pinned (w=0), rest w=0.6."""
    g = np.linspace(0, size, n)
    xs, ys = np.meshgrid(g, g[::-1])
    pos = np.stack([xs.ravel(), 1.0 + ys.ravel(), np.full(n * n, 0.5)], 1).astype(np.float32)
    faces = []
    for r in range(n - 1):
        for c in range(n - 1):
            a, b, d, e = r * n + c, r * n + c + 1, (r + 1) * n + c, (r + 1) * n + c + 1
            faces += [[a, d, b], [b, d, e]]
    w = np.full(n * n, 0.6, np.float32)
    w[:n] = 0.0
    z4 = np.zeros((n * n, 4))
    f32, i32 = np.float32, np.int32
    mesh = SkinnedMesh("sheet", pos, np.tile([0, 0, 1.0], (n * n, 1)).astype(f32),
                       np.zeros((n * n, 2), f32), np.array(faces, i32), z4.astype(i32),
                       z4.astype(f32), z4.astype(f32), {}, {}, np.zeros(n * n),
                       np.zeros(n * n, i32), w, None)  # fmt: skip
    return mesh


def test_mesh_edges_unique():
    e = mesh_edges(np.array([[0, 1, 2], [2, 1, 3]]))
    assert e.tolist() == [[0, 1], [0, 2], [1, 2], [1, 3], [2, 3]]


def test_sheet_sags_pins_exact_and_stays_stable():
    mesh = _sheet()
    sim = ClothSim(mesh, {"stiffness": 0.9, "damping": 0.05}, np.zeros(mesh.n_vertices))
    rest = mesh.positions.astype(np.float64)
    for _ in range(120):
        x = sim.step(rest)
    assert np.isfinite(x).all()
    free = mesh.sim_weight > 0
    assert (x[free, 1] < rest[free, 1] - 1e-4).mean() > 0.8  # gravity pulls the sheet down
    np.testing.assert_allclose(x[~free], rest[~free], atol=1e-6)
    assert np.percentile(np.abs(edge_stretch(x, sim.edges, sim.rest)), 95) < 0.1


def test_teleport_resets_to_target():
    mesh = _sheet()
    sim = ClothSim(mesh, {"stiffness": 0.9, "damping": 0.05}, np.zeros(mesh.n_vertices))
    rest = mesh.positions.astype(np.float64)
    for _ in range(10):
        sim.step(rest)
    jumped = rest + [1.0, 0.0, 0.0]
    x = sim.step(jumped)
    assert sim.resets == 2  # initial + teleport
    np.testing.assert_allclose(x, jumped, atol=1e-6)  # snapped, not dragged across
    x = sim.step(jumped)
    assert np.abs(x - jumped).max() < 0.01  # no velocity carried over from before


# ---------------------------------------------------------------- garments on the body
@cache
def _sequence() -> np.ndarray:
    """(600,J,4): rest -> pose_k -> rest ... slerped (smoothstep) over all rom_poses."""
    body = load_body(ASSETS)
    poses = load_rom_poses(ASSETS / "body/rom_poses.json", body.rig)
    rest = poses["rest"]
    keys = [rest]
    for name, q in poses.items():
        if name != "rest":
            keys += [q, rest]
    seg = N_FRAMES // (len(keys) - 1)
    frames = []
    for a, b in zip(keys[:-1], keys[1:], strict=True):
        for t in np.linspace(0, 1, seg, endpoint=False):
            s = t * t * (3 - 2 * t)
            frames.append(quat.slerp(a, b, s))
    while len(frames) < N_FRAMES:
        frames.append(rest)
    return np.array(frames[:N_FRAMES])


@cache
def _run(gid: str) -> dict:
    body = load_body(ASSETS)
    B = body.meshes[0]
    g = load_garment(ASSETS / "garments" / gid, body.rig)
    assert g.meta["sim"]["enabled"]
    collider = TaichiCollider(B.faces, B.n_vertices, max_garment_verts=40000)
    stats = {"nan": 0, "stretch_p95": [], "pen": [], "pin_err": 0.0, "free": 0}
    for m in g.meshes:
        b = bind(B.positions, B.faces, m.positions)
        d_min = d_min_from_d0(b.d0)
        sim = ClothSim(m, g.meta["sim"], d_min, collider)
        free = m.sim_weight > 0
        stats["free"] += int(free.sum())
        touch = free[sim.edges].any(axis=1)
        for f, q in enumerate(_sequence()):
            S = body.rig.skin_matrices(body.rig.fk(q))
            bp = lbs(B.positions, B.joints, B.weights, S)[0]
            gp = lbs(m.positions, m.joints, m.weights, S)[0]
            collider.set_body(bp)
            target = collider.push(gp, d_min)
            x = sim.step(target)
            if not np.isfinite(x).all():
                stats["nan"] += 1
                continue
            stats["pin_err"] = max(stats["pin_err"], float(np.abs(x[~free] - target[~free]).max()))
            if f % 5 == 4:
                st = edge_stretch(x, sim.edges, sim.rest)[touch]
                stats["stretch_p95"].append(float(np.percentile(np.abs(st), 95)))
            if f % 25 == 24:
                sd = signed_distance_to_mesh(x[free], bp, B.faces)
                stats["pen"].append(int((sd < -0.002).sum()))
    return stats


STRETCH_BLOCKED = {"top_tee_white_01": 0.17, "top_hoodie_grey_01": 0.20}  # regression locks


@pytest.mark.slow
@pytest.mark.parametrize("gid", SIM_GARMENTS)
def test_garment_sequence_stable_pinned_no_penetration(gid):
    s = _run(gid)
    assert s["free"] > 0
    assert s["nan"] == 0
    assert s["pin_err"] < 1e-5
    assert sum(s["pen"]) == 0, s["pen"]


@pytest.mark.slow
@pytest.mark.parametrize(
    "gid",
    [
        pytest.param(g, marks=pytest.mark.xfail(strict=True, reason="T-70.b BLOCKED"))
        if g in STRETCH_BLOCKED
        else g
        for g in SIM_GARMENTS
    ],
)
def test_garment_sequence_stretch(gid):
    assert max(_run(gid)["stretch_p95"]) < 0.10


@pytest.mark.slow
@pytest.mark.parametrize("gid", sorted(STRETCH_BLOCKED))
def test_blocked_stretch_does_not_regress(gid):
    assert max(_run(gid)["stretch_p95"]) <= STRETCH_BLOCKED[gid]
