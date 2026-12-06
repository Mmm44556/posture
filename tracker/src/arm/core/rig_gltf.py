"""Read the tracking skeleton (``TRYON_RIG_v1``) from a skinned glb: joints, rest TRS, inverse
bind matrices. Meshes and materials are not read (the apps render; D-27).

Conventions (docs/ASSETS.md): glTF Y-up, metres, character faces +Z, left side at +X.
Quaternions come back as ``[w, x, y, z]`` (glTF stores ``[x, y, z, w]``).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygltflib

from arm.core.rig import Rig, trs_matrix

BODY_GLB = "body/tryon_body_v1.glb"  # under the assets dir


class RigError(ValueError):
    """The glb does not hold exactly one usable skin."""


def _node_local(node: pygltflib.Node) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local (t (3,) m, r (4,) [w,x,y,z], s (3,)) of a node."""
    if node.matrix:
        from scipy.spatial.transform import Rotation

        m = np.asarray(node.matrix, dtype=np.float64).reshape(4, 4).T
        s = np.linalg.norm(m[:3, :3], axis=0)
        xyzw = Rotation.from_matrix(m[:3, :3] / s[None, :]).as_quat()
        return m[:3, 3].copy(), xyzw[[3, 0, 1, 2]], s
    t = np.asarray(node.translation or [0.0, 0.0, 0.0], dtype=np.float64)
    xyzw = np.asarray(node.rotation or [0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    s = np.asarray(node.scale or [1.0, 1.0, 1.0], dtype=np.float64)
    return t, xyzw[[3, 0, 1, 2]], s


def _read_mat4(gltf: pygltflib.GLTF2, index: int) -> np.ndarray:
    """A float MAT4 accessor (no sparse, no stride) -> (N,4,4) row-major."""
    acc = gltf.accessors[index]
    if acc.type != "MAT4" or acc.componentType != 5126 or acc.sparse is not None:
        raise RigError("inverseBindMatrices must be a plain float MAT4 accessor")
    view = gltf.bufferViews[acc.bufferView]
    if view.byteStride not in (None, 0, 64):
        raise RigError("strided inverseBindMatrices are not supported")
    blob = gltf.binary_blob()
    if blob is None:
        raise RigError("glb has no binary chunk")
    start = (view.byteOffset or 0) + (acc.byteOffset or 0)
    m = np.frombuffer(blob, dtype=np.float32, count=16 * acc.count, offset=start)
    return m.reshape(acc.count, 4, 4).transpose(0, 2, 1).astype(np.float64)  # column-major


def load_rig(path: str | Path) -> Rig:
    """The single skin of a glb as a ``Rig`` (joints in skin order)."""
    gltf = pygltflib.GLTF2().load(str(path))
    if len(gltf.skins) != 1:
        raise RigError(f"{path}: expected exactly 1 skin, found {len(gltf.skins)}")
    skin = gltf.skins[0]
    if skin.inverseBindMatrices is None:
        raise RigError(f"{path}: skin has no inverseBindMatrices")
    joints = list(skin.joints)
    to_joint = {n: i for i, n in enumerate(joints)}
    parent_of = {c: ni for ni, node in enumerate(gltf.nodes) for c in node.children or []}
    names, parents, trs = [], [], []
    for ni in joints:
        names.append(gltf.nodes[ni].name)
        p = parent_of.get(ni)
        parents.append(to_joint.get(p, -1) if p is not None else -1)
        trs.append(_node_local(gltf.nodes[ni]))
    root_tf = np.eye(4)  # world transform of the root joint's non-joint ancestors (armature)
    roots = [joints[i] for i, p in enumerate(parents) if p == -1]
    if roots:
        chain, p = [], parent_of.get(roots[0])
        while p is not None and p not in to_joint:
            chain.append(p)
            p = parent_of.get(p)
        for ni in reversed(chain):
            root_tf = root_tf @ trs_matrix(*_node_local(gltf.nodes[ni]))
    t, r, s = (np.asarray(x) for x in zip(*trs, strict=True))
    return Rig(
        name=skin.name or "",
        names=names,
        parents=np.asarray(parents, dtype=np.int32),
        rest_t=t,
        rest_r=r,
        rest_s=s,
        ibm=_read_mat4(gltf, skin.inverseBindMatrices),
        root_transform=root_tf,
    )


def load_body_rig(assets_dir: str | Path = "assets") -> Rig:
    """The tracking skeleton from ``<assets_dir>/body/tryon_body_v1.glb``."""
    return load_rig(Path(assets_dir) / BODY_GLB)
