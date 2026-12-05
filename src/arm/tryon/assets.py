"""glTF/glb asset loading: accessors (sparse, normalized, byteStride), rig, skinned meshes.

Conventions (docs/ASSETS.md): glTF Y-up, metres, character faces +Z, left side at +X.
Quaternions are returned as ``[w, x, y, z]`` (glTF files store ``[x, y, z, w]``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pygltflib

RIG_NAME = "TRYON_RIG_v1"
N_JOINTS = 22

_COMPONENT_DTYPES: dict[int, np.dtype] = {
    5120: np.dtype(np.int8),
    5121: np.dtype(np.uint8),
    5122: np.dtype(np.int16),
    5123: np.dtype(np.uint16),
    5125: np.dtype(np.uint32),
    5126: np.dtype(np.float32),
}
_TYPE_SIZES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
# glTF normalized integer -> float: max(c / MAX, -1) per the spec
_NORM_DIVISORS = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0, 5125: 4294967295.0}


class AssetError(ValueError):
    """Asset file violates the asset contract (docs/ASSETS.md)."""


# --------------------------------------------------------------------------- accessors


def _buffer_bytes(gltf: pygltflib.GLTF2, buffer_index: int) -> bytes:
    if buffer_index != 0 or gltf.buffers[0].uri:
        # data URIs / external files
        return gltf.get_data_from_buffer_uri(gltf.buffers[buffer_index].uri)
    blob = gltf.binary_blob()
    if blob is None:
        raise AssetError("glb has no binary chunk")
    return blob


def _read_view(
    gltf: pygltflib.GLTF2,
    view_index: int,
    byte_offset: int,
    count: int,
    dtype: np.dtype,
    ncomp: int,
) -> np.ndarray:
    """Read ``count`` elements of ``ncomp`` components from a bufferView (honours byteStride)."""
    view = gltf.bufferViews[view_index]
    data = _buffer_bytes(gltf, view.buffer)
    start = (view.byteOffset or 0) + (byte_offset or 0)
    elem_size = dtype.itemsize * ncomp
    stride = view.byteStride or elem_size
    if count == 0:
        return np.zeros((0, ncomp), dtype)
    needed = stride * (count - 1) + elem_size
    if start + needed > (view.byteOffset or 0) + view.byteLength or start + needed > len(data):
        raise AssetError(f"accessor overruns bufferView {view_index}")
    raw = np.frombuffer(data, dtype=np.uint8, count=needed, offset=start)
    if stride == elem_size:
        return raw.view(dtype).reshape(count, ncomp).copy()
    rows = np.lib.stride_tricks.as_strided(raw, shape=(count, elem_size), strides=(stride, 1))
    return np.ascontiguousarray(rows).view(dtype).reshape(count, ncomp)


def read_accessor(gltf: pygltflib.GLTF2, index: int) -> np.ndarray:
    """Decode accessor ``index`` to a numpy array of shape (count, ncomp) (or (count,4,4) for MAT4).

    Handles: missing bufferView (zeros), byteStride, normalized integers (-> float32),
    and sparse substitution. Matrices are returned column-major-corrected (row-major numpy).
    """
    acc = gltf.accessors[index]
    dtype = _COMPONENT_DTYPES[acc.componentType]
    ncomp = _TYPE_SIZES[acc.type]
    if acc.bufferView is None:
        out = np.zeros((acc.count, ncomp), dtype)
    else:
        out = _read_view(gltf, acc.bufferView, acc.byteOffset or 0, acc.count, dtype, ncomp)
    if acc.sparse is not None and acc.sparse.count:
        sp = acc.sparse
        idx = _read_view(
            gltf,
            sp.indices.bufferView,
            sp.indices.byteOffset or 0,
            sp.count,
            _COMPONENT_DTYPES[sp.indices.componentType],
            1,
        )[:, 0].astype(np.int64)
        vals = _read_view(
            gltf, sp.values.bufferView, sp.values.byteOffset or 0, sp.count, dtype, ncomp
        )
        if idx.size and (idx.min() < 0 or idx.max() >= acc.count):
            raise AssetError(f"sparse index out of range in accessor {index}")
        out = out.copy()
        out[idx] = vals
    if acc.normalized:
        if acc.componentType == 5126:
            raise AssetError("normalized=true is invalid for float accessors")
        out = np.maximum(out.astype(np.float32) / _NORM_DIVISORS[acc.componentType], -1.0)
    if acc.type == "MAT4":
        # glTF matrices are column-major
        return out.reshape(acc.count, 4, 4).transpose(0, 2, 1).copy()
    return out


# --------------------------------------------------------------------------- data classes


def quat_xyzw_to_wxyz(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    return q[..., [3, 0, 1, 2]]


def trs_matrix(t: np.ndarray, r_wxyz: np.ndarray, s: np.ndarray) -> np.ndarray:
    """4x4 matrix T @ R @ S. ``r_wxyz`` is a unit quaternion [w,x,y,z]."""
    w, x, y, z = r_wxyz
    rot = np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )
    m = np.eye(4)
    m[:3, :3] = rot * np.asarray(s, dtype=np.float64)[None, :]
    m[:3, 3] = t
    return m


@dataclass
class Rig:
    """Skeleton in skin joint order.

    names: joint names, index = JOINTS_0 index.
    parents: (J,) parent joint index, -1 for roots.
    rest_t / rest_r / rest_s: (J,3) / (J,4 [w,x,y,z]) / (J,3) rest local TRS.
    ibm: (J,4,4) inverse bind matrices (row-major).
    root_transform: (4,4) world transform of the roots' non-joint parent chain (armature).
    """

    name: str
    names: list[str]
    parents: np.ndarray
    rest_t: np.ndarray
    rest_r: np.ndarray
    rest_s: np.ndarray
    ibm: np.ndarray
    root_transform: np.ndarray = field(default_factory=lambda: np.eye(4))

    @property
    def index(self) -> dict[str, int]:
        return {n: i for i, n in enumerate(self.names)}

    def differences(self, other: Rig, atol: float = 1e-6) -> list[str]:
        """Human-readable list of mismatches against ``other`` (empty = identical)."""
        diffs: list[str] = []
        if self.names != other.names:
            diffs.append(f"joint order differs: {self.names} vs {other.names}")
            return diffs
        if not np.array_equal(self.parents, other.parents):
            diffs.append("parent indices differ")
        for attr in ("rest_t", "rest_r", "rest_s", "ibm", "root_transform"):
            d = float(np.max(np.abs(getattr(self, attr) - getattr(other, attr))))
            if d > atol:
                diffs.append(f"{attr} differs (max abs {d:.3g})")
        return diffs


@dataclass
class Texture:
    name: str
    mime_type: str
    data: bytes  # encoded image (PNG/JPEG)

    def decode(self) -> np.ndarray:
        """Decode to (H, W, C) uint8 RGB(A)."""
        import cv2

        img = cv2.imdecode(np.frombuffer(self.data, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:
            raise AssetError(f"cannot decode texture {self.name}")
        if img.ndim == 3 and img.shape[2] >= 3:
            img = img[..., [2, 1, 0, *range(3, img.shape[2])]]
        return img


@dataclass
class Material:
    name: str
    base_color_factor: np.ndarray  # (4,)
    metallic_factor: float
    roughness_factor: float
    double_sided: bool
    alpha_mode: str
    base_color: Texture | None = None
    metallic_roughness: Texture | None = None  # ORM: R=AO, G=roughness, B=metallic
    normal: Texture | None = None
    normal_scale: float = 1.0
    occlusion: Texture | None = None
    occlusion_strength: float = 1.0


@dataclass
class SkinnedMesh:
    """One primitive. Shapes: V vertices, F triangles, J=22 joints.

    positions/normals (V,3) float32 metres; uv (V,2); faces (F,3) int32;
    joints (V,4) int32 skin joint indices; weights (V,4) float32 renormalised to sum 1;
    weights_raw (V,4) as stored in the file; morph_positions/morph_normals {name: (V,3)};
    region (V,) int32 (rounded _REGION, -1 if absent); sim_weight (V,) float32 (0 if absent).
    """

    name: str
    positions: np.ndarray
    normals: np.ndarray
    uv: np.ndarray
    faces: np.ndarray
    joints: np.ndarray
    weights: np.ndarray
    weights_raw: np.ndarray
    morph_positions: dict[str, np.ndarray]
    morph_normals: dict[str, np.ndarray]
    region_raw: np.ndarray
    region: np.ndarray
    sim_weight: np.ndarray
    material: Material | None

    @property
    def n_vertices(self) -> int:
        return int(self.positions.shape[0])

    @property
    def n_faces(self) -> int:
        return int(self.faces.shape[0])


@dataclass
class GltfAsset:
    path: Path
    rig: Rig
    meshes: list[SkinnedMesh]


@dataclass
class Garment:
    id: str
    meta: dict
    asset: GltfAsset

    @property
    def slot(self) -> str:
        return self.meta["slot"]

    @property
    def layer(self) -> int:
        return int(self.meta["layer"])

    @property
    def meshes(self) -> list[SkinnedMesh]:
        return self.asset.meshes


# --------------------------------------------------------------------------- loading


def _node_local(node: pygltflib.Node) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if node.matrix:
        m = np.asarray(node.matrix, dtype=np.float64).reshape(4, 4).T
        t = m[:3, 3].copy()
        s = np.linalg.norm(m[:3, :3], axis=0)
        rot = m[:3, :3] / s[None, :]
        from scipy.spatial.transform import Rotation

        xyzw = Rotation.from_matrix(rot).as_quat()
        return t, quat_xyzw_to_wxyz(xyzw), s
    t = np.asarray(node.translation or [0.0, 0.0, 0.0], dtype=np.float64)
    r = quat_xyzw_to_wxyz(np.asarray(node.rotation or [0.0, 0.0, 0.0, 1.0]))
    s = np.asarray(node.scale or [1.0, 1.0, 1.0], dtype=np.float64)
    return t, r, s


def _read_rig(gltf: pygltflib.GLTF2) -> Rig:
    if len(gltf.skins) != 1:
        raise AssetError(f"expected exactly 1 skin, found {len(gltf.skins)}")
    skin = gltf.skins[0]
    joint_nodes = list(skin.joints)
    node_to_joint = {n: i for i, n in enumerate(joint_nodes)}
    parent_of: dict[int, int] = {}
    for ni, node in enumerate(gltf.nodes):
        for c in node.children or []:
            parent_of[c] = ni
    names, parents, ts, rs, ss = [], [], [], [], []
    for ni in joint_nodes:
        node = gltf.nodes[ni]
        names.append(node.name)
        p = parent_of.get(ni)
        parents.append(node_to_joint.get(p, -1) if p is not None else -1)
        t, r, s = _node_local(node)
        ts.append(t)
        rs.append(r)
        ss.append(s)
    # world transform of the non-joint ancestors of the root joint(s)
    root_tf = np.eye(4)
    roots = [joint_nodes[i] for i, p in enumerate(parents) if p == -1]
    if roots:
        chain = []
        p = parent_of.get(roots[0])
        while p is not None and p not in node_to_joint:
            chain.append(p)
            p = parent_of.get(p)
        for ni in reversed(chain):
            root_tf = root_tf @ trs_matrix(*_node_local(gltf.nodes[ni]))
    if skin.inverseBindMatrices is None:
        raise AssetError("skin has no inverseBindMatrices")
    ibm = read_accessor(gltf, skin.inverseBindMatrices).astype(np.float64)
    return Rig(
        name=skin.name or "",
        names=names,
        parents=np.asarray(parents, dtype=np.int32),
        rest_t=np.asarray(ts),
        rest_r=np.asarray(rs),
        rest_s=np.asarray(ss),
        ibm=ibm,
        root_transform=root_tf,
    )


def _texture(gltf: pygltflib.GLTF2, info) -> Texture | None:
    if info is None or info.index is None:
        return None
    tex = gltf.textures[info.index]
    img = gltf.images[tex.source]
    if img.bufferView is not None:
        view = gltf.bufferViews[img.bufferView]
        data = _buffer_bytes(gltf, view.buffer)
        start = view.byteOffset or 0
        raw = data[start : start + view.byteLength]
    elif img.uri:
        raw = gltf.get_data_from_buffer_uri(img.uri)
    else:
        return None
    return Texture(name=img.name or f"image{tex.source}", mime_type=img.mimeType or "", data=raw)


def _material(gltf: pygltflib.GLTF2, index: int | None) -> Material | None:
    if index is None:
        return None
    m = gltf.materials[index]
    pbr = m.pbrMetallicRoughness or pygltflib.PbrMetallicRoughness()
    return Material(
        name=m.name or f"material{index}",
        base_color_factor=np.asarray(pbr.baseColorFactor or [1, 1, 1, 1], dtype=np.float32),
        metallic_factor=float(1.0 if pbr.metallicFactor is None else pbr.metallicFactor),
        roughness_factor=float(1.0 if pbr.roughnessFactor is None else pbr.roughnessFactor),
        double_sided=bool(m.doubleSided),
        alpha_mode=m.alphaMode or "OPAQUE",
        base_color=_texture(gltf, pbr.baseColorTexture),
        metallic_roughness=_texture(gltf, pbr.metallicRoughnessTexture),
        normal=_texture(gltf, m.normalTexture),
        normal_scale=float(getattr(m.normalTexture, "scale", None) or 1.0),
        occlusion=_texture(gltf, m.occlusionTexture),
        occlusion_strength=float(getattr(m.occlusionTexture, "strength", None) or 1.0),
    )


def _attr(gltf: pygltflib.GLTF2, prim: pygltflib.Primitive, key: str) -> np.ndarray | None:
    idx = getattr(prim.attributes, key, None)
    return None if idx is None else read_accessor(gltf, idx)


def _read_meshes(gltf: pygltflib.GLTF2) -> list[SkinnedMesh]:
    out: list[SkinnedMesh] = []
    for mesh in gltf.meshes:
        target_names = list((mesh.extras or {}).get("targetNames", []))
        for pi, prim in enumerate(mesh.primitives):
            if prim.mode not in (None, 4):
                raise AssetError(f"mesh {mesh.name}: only TRIANGLES supported (mode={prim.mode})")
            pos = _attr(gltf, prim, "POSITION")
            if pos is None:
                raise AssetError(f"mesh {mesh.name} has no POSITION")
            n = pos.shape[0]
            nrm = _attr(gltf, prim, "NORMAL")
            uv = _attr(gltf, prim, "TEXCOORD_0")
            jnt = _attr(gltf, prim, "JOINTS_0")
            wgt = _attr(gltf, prim, "WEIGHTS_0")
            if jnt is None or wgt is None:
                raise AssetError(f"mesh {mesh.name} is not skinned (JOINTS_0/WEIGHTS_0 missing)")
            if prim.indices is None:
                faces = np.arange(n, dtype=np.int32).reshape(-1, 3)
            else:
                faces = read_accessor(gltf, prim.indices).reshape(-1, 3).astype(np.int32)
            wgt = wgt.astype(np.float32)
            sums = wgt.sum(axis=1, keepdims=True)
            if np.any(sums <= 0):
                raise AssetError(f"mesh {mesh.name}: vertices with zero total weight")
            region_raw = _attr(gltf, prim, "_REGION")
            sim = _attr(gltf, prim, "_SIM_WEIGHT")
            morph_p: dict[str, np.ndarray] = {}
            morph_n: dict[str, np.ndarray] = {}
            for ti, target in enumerate(prim.targets or []):
                name = target_names[ti] if ti < len(target_names) else f"target{ti}"
                if "POSITION" in target:
                    morph_p[name] = read_accessor(gltf, target["POSITION"]).astype(np.float32)
                if "NORMAL" in target:
                    morph_n[name] = read_accessor(gltf, target["NORMAL"]).astype(np.float32)
            name = mesh.name if len(mesh.primitives) == 1 else f"{mesh.name}.{pi}"
            region_f = (
                region_raw[:, 0].astype(np.float32)
                if region_raw is not None
                else np.full(n, -1.0, np.float32)
            )
            out.append(
                SkinnedMesh(
                    name=name or f"mesh{len(out)}",
                    positions=pos.astype(np.float32),
                    normals=(nrm if nrm is not None else np.zeros_like(pos)).astype(np.float32),
                    uv=(uv if uv is not None else np.zeros((n, 2))).astype(np.float32),
                    faces=faces,
                    joints=jnt.astype(np.int32),
                    weights=wgt / sums,
                    weights_raw=wgt,
                    morph_positions=morph_p,
                    morph_normals=morph_n,
                    region_raw=region_f,
                    region=np.rint(region_f).astype(np.int32),
                    sim_weight=(sim[:, 0] if sim is not None else np.zeros(n)).astype(np.float32),
                    material=_material(gltf, prim.material),
                )
            )
    return out


def load_glb(path: str | Path) -> GltfAsset:
    """Load a skinned glb (body or garment)."""
    path = Path(path)
    gltf = pygltflib.GLTF2().load(str(path))
    rig = _read_rig(gltf)
    meshes = _read_meshes(gltf)
    for m in meshes:
        if m.joints.size and (m.joints.min() < 0 or m.joints.max() >= len(rig.names)):
            raise AssetError(f"{path}: mesh {m.name} references joints outside the skin")
    return GltfAsset(path=path, rig=rig, meshes=meshes)


def load_body(assets_dir: str | Path = "assets") -> GltfAsset:
    return load_glb(Path(assets_dir) / "body" / "tryon_body_v1.glb")


def load_garment(garment_dir: str | Path, body_rig: Rig | None = None) -> Garment:
    """Load ``<garment_dir>/garment.json`` + ``garment.glb``.

    If ``body_rig`` is given, refuses garments whose rig differs from the body's.
    """
    garment_dir = Path(garment_dir)
    meta = json.loads((garment_dir / "garment.json").read_text(encoding="utf-8"))
    if meta.get("rig") != RIG_NAME:
        raise AssetError(f"{garment_dir.name}: rig must be {RIG_NAME}, got {meta.get('rig')!r}")
    asset = load_glb(garment_dir / "garment.glb")
    if body_rig is not None:
        diffs = asset.rig.differences(body_rig)
        if diffs:
            raise AssetError(f"{garment_dir.name}: rig differs from body: " + "; ".join(diffs))
    return Garment(id=meta.get("id", garment_dir.name), meta=meta, asset=asset)


def load_garment_index(assets_dir: str | Path = "assets") -> list[dict]:
    index = json.loads((Path(assets_dir) / "garments" / "index.json").read_text(encoding="utf-8"))
    if index.get("rig") != RIG_NAME:
        raise AssetError(f"garments/index.json rig must be {RIG_NAME}")
    return list(index["garments"])
