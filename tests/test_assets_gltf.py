"""T-10: glTF parsing (accessors incl. sparse/normalized/byteStride, meshes, skin, materials)."""

from functools import cache

import numpy as np
import pygltflib
import pytest

from arm.tryon.assets import (
    N_JOINTS,
    AssetError,
    load_body,
    load_garment,
    load_garment_index,
    read_accessor,
)
from arm.tryon.manifest import EXPECTED_GARMENTS
from tests.conftest import ASSETS

SHAPE_KEYS = [
    "BS_shoulder_width",
    "BS_chest",
    "BS_waist",
    "BS_hip",
    "BS_belly",
    "BS_arm_girth",
    "BS_thigh_girth",
    "BS_leg_length",
]


@cache
def body():
    return load_body(ASSETS)


@cache
def garment(gid):
    return load_garment(ASSETS / "garments" / gid, body_rig=body().rig)


# ------------------------------------------------------------------ real assets


def test_body_counts_and_morphs():
    b = body()
    assert len(b.meshes) == 1
    m = b.meshes[0]
    assert m.n_vertices == 6183
    assert m.n_faces == 10920
    assert list(m.morph_positions) == SHAPE_KEYS
    for name, d in m.morph_positions.items():
        assert d.shape == (6183, 3)
        assert np.abs(d).max() > 1e-4, f"{name} is all zero (sparse not decoded?)"
    assert m.material is None
    assert m.positions[:, 1].min() == pytest.approx(0.0, abs=1e-4)
    assert m.positions[:, 1].max() == pytest.approx(1.75, abs=1e-3)


def test_body_sparse_matches_declared_count():
    """The body stores morph targets sparsely: non-zero rows <= sparse.count."""
    g = pygltflib.GLTF2().load(str(ASSETS / "body/tryon_body_v1.glb"))
    prim = g.meshes[0].primitives[0]
    n_sparse = 0
    for t in prim.targets:
        acc = g.accessors[t["POSITION"]]
        if acc.sparse is None:
            continue
        n_sparse += 1
        d = read_accessor(g, t["POSITION"])
        nonzero = int(np.count_nonzero(np.any(d != 0, axis=1)))
        assert 0 < nonzero <= acc.sparse.count
    assert n_sparse >= 1


def test_tee_has_nonzero_morph():
    m = garment("top_tee_white_01").meshes[0]
    assert any(np.abs(d).max() > 1e-4 for d in m.morph_positions.values())
    assert list(m.morph_positions) == SHAPE_KEYS


@pytest.mark.parametrize("gid", ["body", *EXPECTED_GARMENTS])
def test_weights_sum_to_one(gid):
    meshes = body().meshes if gid == "body" else garment(gid).meshes
    for m in meshes:
        err = np.abs(m.weights_raw.sum(axis=1) - 1.0).max()
        assert err < 1e-4, f"{gid}/{m.name}: weight sum error {err}"
        assert m.joints.min() >= 0 and m.joints.max() < N_JOINTS


@pytest.mark.parametrize("gid", ["body", *EXPECTED_GARMENTS])
def test_region_rounds_to_integers(gid):
    meshes = body().meshes if gid == "body" else garment(gid).meshes
    for m in meshes:
        assert np.abs(m.region_raw - np.rint(m.region_raw)).max() < 1e-3
        assert m.region.dtype == np.int32 and m.region.min() >= 0


def test_body_regions_are_0_to_15():
    assert set(np.unique(body().meshes[0].region)) == set(range(16))


@pytest.mark.parametrize("gid", EXPECTED_GARMENTS)
def test_garment_contents(gid):
    g = garment(gid)
    assert g.id == gid
    expected_meshes = 2 if g.slot == "footwear" else 1
    assert len(g.meshes) == expected_meshes
    assert sum(m.n_faces for m in g.meshes) == g.meta["tri_count"]
    for m in g.meshes:
        assert m.faces.max() < m.n_vertices
        assert 0.0 <= m.sim_weight.min() and m.sim_weight.max() <= 1.0 + 1e-6
        mat = m.material
        assert mat is not None and mat.double_sided and mat.alpha_mode == "OPAQUE"
        for tex in (mat.base_color, mat.metallic_roughness, mat.normal, mat.occlusion):
            assert tex is not None and tex.mime_type == "image/png"
            assert tex.data[:8] == b"\x89PNG\r\n\x1a\n"


def test_texture_decodes_to_1024():
    img = garment("top_tee_white_01").meshes[0].material.base_color.decode()
    assert img.shape[:2] == (1024, 1024) and img.dtype == np.uint8


def test_tee_sim_weight_fraction():
    sw = garment("top_tee_white_01").meshes[0].sim_weight
    frac = float((sw > 0).mean())
    assert 0.10 < frac < 0.25 and sw.max() == pytest.approx(0.4, abs=0.01)


def test_rig_basics():
    rig = body().rig
    assert len(rig.names) == N_JOINTS
    assert rig.names[:4] == ["pelvis", "spine_01", "spine_02", "spine_03"]
    assert rig.names[12:14] == ["neck_01", "head"]
    assert rig.parents[0] == -1 and (rig.parents[1:] >= 0).all()
    assert rig.names[rig.parents[rig.index["head"]]] == "neck_01"
    assert np.allclose(np.linalg.norm(rig.rest_r, axis=1), 1.0, atol=1e-6)
    assert rig.ibm.shape == (N_JOINTS, 4, 4)
    assert np.allclose(rig.ibm[:, 3], [0, 0, 0, 1], atol=1e-6)


def test_index_entries_load():
    ids = [g["id"] for g in load_garment_index(ASSETS)]
    assert sorted(ids) == sorted(EXPECTED_GARMENTS)


def test_wrong_rig_name_rejected(tmp_path):
    import json
    import shutil

    src = ASSETS / "garments/top_tee_white_01"
    dst = tmp_path / "g"
    dst.mkdir()
    shutil.copy(src / "garment.glb", dst / "garment.glb")
    meta = json.loads((src / "garment.json").read_text())
    meta["rig"] = "OTHER_RIG"
    (dst / "garment.json").write_text(json.dumps(meta))
    with pytest.raises(AssetError, match="TRYON_RIG_v1"):
        load_garment(dst)


# ------------------------------------------------------------------ synthetic accessors


def _gltf_with(blob: bytes, views, accessors) -> pygltflib.GLTF2:
    g = pygltflib.GLTF2(
        buffers=[pygltflib.Buffer(byteLength=len(blob))],
        bufferViews=views,
        accessors=accessors,
    )
    g.set_binary_blob(blob)
    return g


def test_byte_stride_interleaved():
    # interleaved: pos (3 f32) + uv (2 f32) per vertex, stride 20 bytes
    pos = np.arange(12, dtype=np.float32).reshape(4, 3)
    uv = (np.arange(8, dtype=np.float32).reshape(4, 2) + 100).astype(np.float32)
    inter = np.concatenate([pos, uv], axis=1).astype(np.float32).tobytes()
    views = [pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=len(inter), byteStride=20)]
    accs = [
        pygltflib.Accessor(bufferView=0, byteOffset=0, componentType=5126, count=4, type="VEC3"),
        pygltflib.Accessor(bufferView=0, byteOffset=12, componentType=5126, count=4, type="VEC2"),
    ]
    g = _gltf_with(inter, views, accs)
    np.testing.assert_array_equal(read_accessor(g, 0), pos)
    np.testing.assert_array_equal(read_accessor(g, 1), uv)


def test_normalized_integers():
    u8 = np.array([[0, 255, 51, 255]], dtype=np.uint8)
    i16 = np.array([[-32768, 32767]], dtype=np.int16)
    blob = u8.tobytes() + i16.tobytes()
    views = [
        pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=4),
        pygltflib.BufferView(buffer=0, byteOffset=4, byteLength=4),
    ]
    accs = [
        pygltflib.Accessor(bufferView=0, componentType=5121, normalized=True, count=1, type="VEC4"),
        pygltflib.Accessor(bufferView=1, componentType=5122, normalized=True, count=1, type="VEC2"),
    ]
    g = _gltf_with(blob, views, accs)
    np.testing.assert_allclose(read_accessor(g, 0), [[0, 1, 0.2, 1]], atol=1e-6)
    np.testing.assert_allclose(read_accessor(g, 1), [[-1, 1]], atol=1e-6)


@pytest.mark.parametrize("with_base", [False, True])
def test_sparse_accessor(with_base):
    base = np.ones((5, 3), dtype=np.float32)
    idx = np.array([1, 4], dtype=np.uint16)
    vals = np.array([[7, 8, 9], [-1, -2, -3]], dtype=np.float32)
    blob = base.tobytes() + idx.tobytes() + vals.tobytes()
    views = [
        pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=60),
        pygltflib.BufferView(buffer=0, byteOffset=60, byteLength=4),
        pygltflib.BufferView(buffer=0, byteOffset=64, byteLength=24),
    ]
    sparse = pygltflib.Sparse(
        count=2,
        indices=pygltflib.AccessorSparseIndices(bufferView=1, componentType=5123),
        values=pygltflib.AccessorSparseValues(bufferView=2),
    )
    acc = pygltflib.Accessor(
        bufferView=0 if with_base else None, componentType=5126, count=5, type="VEC3", sparse=sparse
    )
    g = _gltf_with(blob, views, [acc])
    expected = (base if with_base else np.zeros_like(base)).copy()
    expected[idx] = vals
    np.testing.assert_array_equal(read_accessor(g, 0), expected)


def test_accessor_overrun_rejected():
    blob = np.zeros(3, np.float32).tobytes()
    views = [pygltflib.BufferView(buffer=0, byteOffset=0, byteLength=12)]
    accs = [pygltflib.Accessor(bufferView=0, componentType=5126, count=2, type="VEC3")]
    with pytest.raises(AssetError):
        read_accessor(_gltf_with(blob, views, accs), 0)
