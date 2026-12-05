"""On-disk cache of parsed glb assets (.npz keyed by file sha1) and optional vertex welding.

Default location: ~/.cache/armirror/<sha1>.npz (override with ARM_CACHE_DIR or ``cache_dir``).
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import replace
from pathlib import Path

import numpy as np

from arm.core.rig import Rig
from arm.tryon.assets import GltfAsset, Material, SkinnedMesh, Texture, load_glb

CACHE_VERSION = 1
_MESH_ARRAYS = (
    "positions",
    "normals",
    "uv",
    "faces",
    "joints",
    "weights",
    "weights_raw",
    "region_raw",
    "region",
    "sim_weight",
)
_RIG_ARRAYS = ("parents", "rest_t", "rest_r", "rest_s", "ibm", "root_transform")
_TEX_SLOTS = ("base_color", "metallic_roughness", "normal", "occlusion")


def default_cache_dir() -> Path:
    return Path(os.environ.get("ARM_CACHE_DIR", Path.home() / ".cache" / "armirror"))


_SHA1_MEMO: dict[tuple[str, int, int], str] = {}


def file_sha1(path: str | Path) -> str:
    """sha1 of the file; memoised per (path, size, mtime_ns) within the process."""
    st = os.stat(path)
    key = (str(Path(path).resolve()), st.st_size, st.st_mtime_ns)
    if key not in _SHA1_MEMO:
        _SHA1_MEMO[key] = _sha1(path)
    return _SHA1_MEMO[key]


def _sha1(path: str | Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _to_arrays(asset: GltfAsset, tex_dir: Path) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {
        "version": np.array(CACHE_VERSION),
        "rig_name": np.array(asset.rig.name),
        "rig_names": np.array(asset.rig.names),
        "n_meshes": np.array(len(asset.meshes)),
    }
    for a in _RIG_ARRAYS:
        out[f"rig.{a}"] = getattr(asset.rig, a)
    for i, m in enumerate(asset.meshes):
        p = f"m{i}."
        out[p + "name"] = np.array(m.name)
        for a in _MESH_ARRAYS:
            out[p + a] = getattr(m, a)
        out[p + "morph_names"] = np.array(list(m.morph_positions))
        for k, v in m.morph_positions.items():
            out[p + "mp." + k] = v
        for k, v in m.morph_normals.items():
            out[p + "mn." + k] = v
        mat = m.material
        out[p + "has_mat"] = np.array(mat is not None)
        if mat is not None:
            out[p + "mat.name"] = np.array(mat.name)
            out[p + "mat.scalars"] = np.array(
                [
                    mat.metallic_factor,
                    mat.roughness_factor,
                    mat.normal_scale,
                    mat.occlusion_strength,
                    float(mat.double_sided),
                ]
            )
            out[p + "mat.alpha_mode"] = np.array(mat.alpha_mode)
            out[p + "mat.base_color_factor"] = mat.base_color_factor
            for slot in _TEX_SLOTS:
                tex = getattr(mat, slot)
                if tex is not None:
                    fname = f"m{i}_{slot}.bin"
                    (tex_dir / fname).write_bytes(tex.data)
                    out[p + f"tex.{slot}.meta"] = np.array([tex.name, tex.mime_type, fname])
    return out


def _from_arrays(z, path: Path, tex_dir: Path) -> GltfAsset:
    rig = Rig(
        name=str(z["rig_name"]),
        names=[str(n) for n in z["rig_names"]],
        **{a: z[f"rig.{a}"] for a in _RIG_ARRAYS},
    )
    meshes = []
    keys = set(z.files)
    for i in range(int(z["n_meshes"])):
        p = f"m{i}."
        names = [str(n) for n in z[p + "morph_names"]]
        mp = {k: z[p + "mp." + k] for k in names}
        mn = {k: z[p + "mn." + k] for k in names if p + "mn." + k in keys}
        mat = None
        if bool(z[p + "has_mat"]):
            sc = z[p + "mat.scalars"]
            texs = {}
            for slot in _TEX_SLOTS:
                if p + f"tex.{slot}.meta" in keys:
                    name, mime, fname = (str(x) for x in z[p + f"tex.{slot}.meta"])
                    texs[slot] = Texture(name, mime, path=tex_dir / fname)
            mat = Material(
                name=str(z[p + "mat.name"]),
                base_color_factor=z[p + "mat.base_color_factor"],
                metallic_factor=float(sc[0]),
                roughness_factor=float(sc[1]),
                double_sided=bool(sc[4]),
                alpha_mode=str(z[p + "mat.alpha_mode"]),
                normal_scale=float(sc[2]),
                occlusion_strength=float(sc[3]),
                **texs,
            )
        meshes.append(
            SkinnedMesh(
                name=str(z[p + "name"]),
                morph_positions=mp,
                morph_normals=mn,
                material=mat,
                **{a: z[p + a] for a in _MESH_ARRAYS},
            )
        )
    return GltfAsset(path=path, rig=rig, meshes=meshes)


def load_glb_cached(path: str | Path, cache_dir: str | Path | None = None) -> GltfAsset:
    """Like ``load_glb`` but reads/writes ``<cache_dir>/<sha1>.v<N>.npz`` (+ texture files in
    ``<sha1>.v<N>.tex/``, read lazily)."""
    path = Path(path)
    cdir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    stem = f"{file_sha1(path)}.v{CACHE_VERSION}"
    cfile = cdir / f"{stem}.npz"
    tex_dir = cdir / f"{stem}.tex"
    if cfile.is_file():
        try:
            with np.load(cfile, allow_pickle=False) as z:
                return _from_arrays(z, path, tex_dir)
        except Exception:  # corrupt/incompatible cache: rebuild
            cfile.unlink(missing_ok=True)
    asset = load_glb(path)
    tex_dir.mkdir(parents=True, exist_ok=True)
    tmp = cdir / f"{stem}.tmp.npz"
    np.savez(tmp, **_to_arrays(asset, tex_dir))
    tmp.replace(cfile)  # npz written last: its presence means the textures are complete
    return asset


# ---------------------------------------------------------------------- welding


def _mean_into(values: np.ndarray, index: np.ndarray, n: int) -> np.ndarray:
    acc = np.zeros((n, values.shape[1]))
    np.add.at(acc, index, values)
    cnt = np.bincount(index, minlength=n)[:, None]
    return (acc / np.maximum(cnt, 1)).astype(values.dtype)


def weld_mesh(mesh: SkinnedMesh, normal_angle_deg: float = 0.0, decimals: int = 6) -> SkinnedMesh:
    """Merge duplicate vertices; faces are remapped.

    Vertices merge when position, UV, joints, weights, region, sim weight and morph position
    deltas are identical (rounded to ``decimals``) and their normals (and morph normal deltas)
    are identical too (``normal_angle_deg=0``), or the normal is within ``normal_angle_deg`` of
    the group's first vertex; then normals and morph normal deltas are averaged. Creases
    sharper than the threshold stay split.
    """
    parts = [
        mesh.positions,
        mesh.uv,
        mesh.weights,
        mesh.region_raw[:, None],
        mesh.sim_weight[:, None],
    ]
    parts += [mesh.morph_positions[k] for k in sorted(mesh.morph_positions)]
    if normal_angle_deg <= 0:
        parts.append(mesh.normals)
        parts += [mesh.morph_normals[k] for k in sorted(mesh.morph_normals)]
    key = np.concatenate([np.round(np.asarray(a, np.float64), decimals) for a in parts], axis=1)
    key = np.concatenate([key, mesh.joints.astype(np.float64)], axis=1)
    _, group = np.unique(key, axis=0, return_inverse=True)
    group = group.ravel()
    n = mesh.n_vertices
    target = np.full(n, -1, np.int64)  # representative vertex of each vertex
    cos_thr = np.cos(np.radians(normal_angle_deg)) if normal_angle_deg > 0 else 1.0
    normals = mesh.normals.astype(np.float64)
    while (target < 0).any():
        open_ = np.nonzero(target < 0)[0]
        # leader = first open vertex of each group
        g = group[open_]
        order = np.argsort(g, kind="stable")
        first = np.ones(len(order), bool)
        first[1:] = g[order][1:] != g[order][:-1]
        leader_of_group = {}
        leaders = open_[order[first]]
        leader_of_group = np.full(group.max() + 1, -1, np.int64)
        leader_of_group[group[leaders]] = leaders
        lead = leader_of_group[g]
        if normal_angle_deg > 0:
            ok = np.einsum("ij,ij->i", normals[open_], normals[lead]) >= cos_thr - 1e-12
        else:
            ok = np.ones(len(open_), bool)
        ok[np.isin(open_, leaders)] = True
        target[open_[ok]] = lead[ok]
    keep = np.unique(target)
    remap = np.full(n, -1, np.int64)
    remap[keep] = np.arange(len(keep))
    new_index = remap[target]
    faces = new_index[mesh.faces].astype(np.int32)
    acc = np.zeros((len(keep), 3))
    np.add.at(acc, new_index, normals)
    new_normals = acc / np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-12)
    take = {
        name: getattr(mesh, name)[keep] for name in _MESH_ARRAYS if name not in ("faces", "normals")
    }
    return replace(
        mesh,
        faces=faces,
        normals=new_normals.astype(np.float32),
        morph_positions={k: v[keep] for k, v in mesh.morph_positions.items()},
        morph_normals={
            k: _mean_into(v, new_index, len(keep)) for k, v in mesh.morph_normals.items()
        },
        **take,
    )
