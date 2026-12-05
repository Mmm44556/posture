"""Garment renderer (SPEC 4.12): pygfx (wgpu -> Metal), offscreen or windowed.

- Camera = the physical camera's intrinsics (``IntrinsicsCamera``), placed at the origin of
  renderer camera space (gl: looking along -Z, Y up; see arm.core.placement).
- Meshes are skinned on the CPU/Taichi side; here only their vertex buffers are updated per
  frame (``update``), in rig model space. ``set_root`` applies the placement (gl 4x4).
- The body is an occluder: depth only, no colour (transparent, depth write forced, drawn
  before the garments), so garment parts behind the body are hidden.
- Materials: PBR (baseColor, ORM: G=roughness / B=metallic, normal map), one directional
  light + ambient (colour/intensity settable, T-52).
- Output: RGBA uint8 (H,W,4), alpha = garment coverage, same resolution as the camera.
"""

from __future__ import annotations

import numpy as np
import pygfx as gfx
import pylinalg as la

from arm.core.capture import CameraIntrinsics
from arm.tryon.assets import Material, SkinnedMesh, Texture

BODY_QUEUE = 1500  # before opaque garments (2000)


class IntrinsicsCamera(gfx.PerspectiveCamera):
    """Perspective camera reproducing pinhole intrinsics (off-centre principal point ok)."""

    def __init__(self, k: CameraIntrinsics, near: float = 0.05, far: float = 20.0):
        super().__init__(50, k.width / k.height)
        self.k, self.near_plane, self.far_plane = k, near, far

    def _update_projection_matrix(self):
        k, n, f = self.k, self.near_plane, self.far_plane
        return la.mat_perspective(
            -k.cx / k.fx * n, (k.width - k.cx) / k.fx * n,
            k.cy / k.fy * n, -(k.height - k.cy) / k.fy * n,
            n, f, depth_range=(0, 1),
        )  # fmt: skip


def _gfx_texture(tex: Texture | None, colorspace: str) -> gfx.Texture | None:
    if tex is None:
        return None
    img = tex.decode()
    if img.ndim == 2:
        img = np.repeat(img[..., None], 3, axis=2)
    if img.shape[2] == 3:
        img = np.concatenate([img, np.full((*img.shape[:2], 1), 255, img.dtype)], axis=2)
    return gfx.Texture(np.ascontiguousarray(img), dim=2, colorspace=colorspace)


def make_material(mat: Material | None) -> gfx.MeshStandardMaterial:
    if mat is None:
        return gfx.MeshStandardMaterial(color="#cccccc", roughness=0.8, side="both")
    kw = dict(
        color=tuple(float(c) for c in mat.base_color_factor),
        roughness=float(mat.roughness_factor),
        metalness=float(mat.metallic_factor),
        side="both" if mat.double_sided else "front",
    )
    m = gfx.MeshStandardMaterial(**kw)
    m.map = _gfx_texture(mat.base_color, "srgb")
    orm = _gfx_texture(mat.metallic_roughness, "physical")
    if orm is not None:
        m.roughness_map = orm
        m.metalness_map = orm
    nrm = _gfx_texture(mat.normal, "physical")
    if nrm is not None:
        m.normal_map = nrm
        m.normal_scale = (float(mat.normal_scale), float(mat.normal_scale))
    return m


class _Slot:
    """One mesh: geometry with updatable position/normal buffers."""

    def __init__(self, mesh: SkinnedMesh, material: gfx.Material, colors: np.ndarray | None):
        self.pos = gfx.Buffer(mesh.positions.astype(np.float32).copy())
        self.nrm = gfx.Buffer(mesh.normals.astype(np.float32).copy())
        geo = gfx.Geometry(
            positions=self.pos, normals=self.nrm, indices=mesh.faces.astype(np.uint32)
        )
        if colors is None:
            geo.texcoords = gfx.Buffer(mesh.uv.astype(np.float32))
        else:
            geo.colors = gfx.Buffer(np.asarray(colors, np.float32))
        self.obj = gfx.Mesh(geo, material)

    def update(self, positions: np.ndarray, normals: np.ndarray | None) -> None:
        self.pos.data[:] = positions
        self.pos.update_full()
        if normals is not None:
            self.nrm.data[:] = normals
            self.nrm.update_full()


class Renderer:
    """Offscreen (default) renderer of the garment layer."""

    def __init__(
        self,
        intrinsics: CameraIntrinsics,
        near: float = 0.05,
        far: float = 20.0,
        canvas=None,
    ):
        if canvas is None:
            from rendercanvas.offscreen import RenderCanvas

            canvas = RenderCanvas(size=(intrinsics.width, intrinsics.height), pixel_ratio=1)
        self.canvas = canvas
        self.renderer = gfx.WgpuRenderer(canvas)
        self.camera = IntrinsicsCamera(intrinsics, near, far)
        self.scene = gfx.Scene()
        self.root = gfx.Group()
        self.scene.add(self.root)
        self.ambient = gfx.AmbientLight(intensity=0.6)
        self.sun = gfx.DirectionalLight(intensity=2.2)
        self.sun.local.position = (0.6, 1.2, 1.5)  # camera space: above, right, toward camera
        self.scene.add(self.ambient, self.sun)
        self.slots: dict[str, _Slot] = {}

    # ------------------------------------------------------------------ scene
    def set_body(self, mesh: SkinnedMesh, key: str = "body") -> None:
        mat = gfx.MeshBasicMaterial(
            color=(0, 0, 0, 0), alpha_mode="blend", depth_write=True, render_queue=BODY_QUEUE,
            side="both",
        )  # fmt: skip
        self._add(key, mesh, mat, None)

    def add_garment(
        self, key: str, mesh: SkinnedMesh, debug_colors: np.ndarray | None = None
    ) -> None:
        """``debug_colors`` (V,4) replaces the material by unlit vertex colours (tests)."""
        if debug_colors is not None:
            mat = gfx.MeshBasicMaterial(color_mode="vertex", side="both")
        else:
            mat = make_material(mesh.material)
        self._add(key, mesh, mat, debug_colors)

    def _add(self, key, mesh, mat, colors) -> None:
        self.remove(key)
        slot = _Slot(mesh, mat, colors)
        self.slots[key] = slot
        self.root.add(slot.obj)

    def remove(self, key: str) -> None:
        slot = self.slots.pop(key, None)
        if slot is not None:
            self.root.remove(slot.obj)

    def set_root(self, matrix_gl: np.ndarray) -> None:
        """Model -> renderer camera space (``Placement.matrix_gl``)."""
        self.root.local.matrix = np.asarray(matrix_gl, dtype=np.float64)

    def update(self, key: str, positions: np.ndarray, normals: np.ndarray | None = None) -> None:
        self.slots[key].update(positions, normals)

    def set_lighting(
        self, ambient_rgb=(1.0, 1.0, 1.0), ambient: float = 0.6, sun: float = 2.2, sun_rgb=None
    ) -> None:
        self.ambient.color = tuple(float(c) for c in ambient_rgb)
        self.ambient.intensity = float(ambient)
        self.sun.color = tuple(float(c) for c in (ambient_rgb if sun_rgb is None else sun_rgb))
        self.sun.intensity = float(sun)

    # ------------------------------------------------------------------ output
    def render(self) -> np.ndarray:
        """RGBA uint8 (H,W,4) garment layer."""
        self.canvas.request_draw(lambda: self.renderer.render(self.scene, self.camera))
        return np.asarray(self.canvas.draw()).copy()
