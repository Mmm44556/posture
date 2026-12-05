"""T-14.a: shape parameters applied to rig + meshes; measurements vs body_shape_basis raw."""

from functools import cache

import numpy as np
import pytest

from arm.core.shape_basis import load_shape_basis
from arm.tryon.assets import load_body, load_garment
from arm.tryon.geometry import weld_map
from arm.tryon.measure import measure_body
from arm.tryon.shape import apply_shape
from tests.conftest import ASSETS, ROOT

AUTOMATED = ["shoulder_width", "waist_width", "hip_width", "leg_length", "arm_length"]


@cache
def ctx():
    body = load_body(ASSETS)
    basis = load_shape_basis(ASSETS / "body/body_shape_basis.json")
    m = body.meshes[0]
    fw = weld_map(m.positions.astype(np.float64))[m.faces]
    return body, basis, fw


def _measure(weights, scale=1.0):
    body, basis, fw = ctx()
    rig, (sm,) = apply_shape(body.rig, [body.meshes[0]], basis, weights, scale)
    return measure_body(sm.positions.astype(np.float64), fw, rig), rig


def test_base_measures_match():
    _, basis, _ = ctx()
    meas, _ = _measure({})
    for q in AUTOMATED:
        assert meas[q] == pytest.approx(basis.base[q], abs=3e-3), q


@pytest.mark.parametrize("key", load_shape_basis(ASSETS / "body/body_shape_basis.json").shape_keys)
@pytest.mark.parametrize("sign", [-1.0, 1.0])
def test_plus_minus_one_matches_raw(key, sign):
    _, basis, _ = ctx()
    meas, _ = _measure({key: sign})
    raw = basis.raw[key]["plus1" if sign > 0 else "minus1"]
    for q in AUTOMATED:
        assert meas[q] == pytest.approx(raw[q], abs=3e-3), f"{key}={sign} {q}"


def test_zero_shape_is_identity():
    body, basis, _ = ctx()
    rig, (sm,) = apply_shape(body.rig, [body.meshes[0]], basis, {})
    assert rig.differences(body.rig, atol=1e-6) == []  # file IBMs are float32
    np.testing.assert_allclose(sm.positions, body.meshes[0].positions, atol=1e-7)


def test_shaped_rig_consistent():
    body, basis, _ = ctx()
    w = {"BS_shoulder_width": 0.7, "BS_leg_length": -0.4, "BS_hip": 1.0}
    rig, _ = apply_shape(body.rig, [], basis, w)
    expected = body.rig.joint_positions() + basis.joint_offsets(w, body.rig)
    np.testing.assert_allclose(rig.joint_positions(), expected, atol=1e-9)
    assert np.abs(rig.skin_matrices(rig.fk()) - np.eye(4)).max() < 1e-9
    np.testing.assert_allclose(rig.rest_r, body.rig.rest_r)


def test_global_scale():
    meas1, _ = _measure({})
    meas2, rig = _measure({}, scale=1.1)
    for q in ("shoulder_width", "leg_length", "arm_length"):
        assert meas2[q] == pytest.approx(1.1 * meas1[q], rel=1e-9), q
    for q in ("waist_width", "hip_width"):  # line offsets are absolute, so only ~linear
        assert meas2[q] == pytest.approx(1.1 * meas1[q], rel=1e-2), q
    assert rig.joint_positions()[:, 1].min() > 0  # feet stay above the floor


def test_garment_follows_shape():
    body, basis, _ = ctx()
    g = load_garment(ASSETS / "garments/top_tee_white_01").meshes[0]
    _, (sg,) = apply_shape(body.rig, [g], basis, {"BS_shoulder_width": 1.0})
    moved = np.linalg.norm(sg.positions - g.positions, axis=1)
    assert moved.max() > 0.01
    np.testing.assert_allclose(np.linalg.norm(sg.normals, axis=1), 1.0, atol=1e-5)


def test_out_of_range_rejected():
    body, basis, _ = ctx()
    with pytest.raises(ValueError):
        apply_shape(body.rig, [], basis, {"BS_hip": 1.5})


def test_penetration_tool_reproduces_assets_worst_case():
    """ASSETS.md: worst rest-pose penetration with one shape key at +-1 is the black wide
    trousers at BS_thigh_girth=+1 with 0.91%. The tool must reproduce it (pure LBS)."""
    from arm.tryon.shape_eval import penetration_table

    rows = penetration_table(
        ASSETS, [{"BS_thigh_girth": 1.0}], region_map=ROOT / "assets_meta/region_map.json"
    )
    row = next(
        r for r in rows if r["pose"] == "rest" and r["garment"] == "bottom_trousers_black_01"
    )
    assert row["pct"] == pytest.approx(0.91, abs=0.05)


@pytest.mark.slow
def test_shaped_penetration_after_push_within_limit():
    """T-14.c: with collision push, every shape key at +-1 in every rom pose keeps garment
    penetration <= 1.5 x neutral + 0.5 percentage points."""
    import os

    from arm.tryon.shape_eval import all_shapes, check, penetration_table

    _, basis, _ = ctx()
    rows = penetration_table(
        ASSETS,
        all_shapes(basis.shape_keys),
        workers=os.cpu_count() or 1,
        push=True,
        region_map=ROOT / "assets_meta/region_map.json",
    )
    assert len(rows) == 17 * 9 * 8
    assert check(rows) == []
