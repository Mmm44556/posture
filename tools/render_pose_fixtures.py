"""Render pose-detection test images from our own (commercially licensed) assets (T-31).

Writes fixtures/rendered/{rest,raise_r,raise_l,two_people}.jpg plus meta.json (poses used).
Offscreen pygfx (Metal via wgpu); run once, the JPEGs are committed so tests need no GPU.
Usage: uv run python tools/render_pose_fixtures.py [--assets assets] [--out fixtures/rendered]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import pygfx as gfx
from rendercanvas.offscreen import RenderCanvas

from arm.core import quat
from arm.tryon.assets import load_body, load_garment
from arm.tryon.skinning import lbs

W, H = 1080, 1440
OUTFIT = ["top_tee_white_01", "bottom_jeans_blue_01"]
RAISE = np.radians(115)  # as rom_poses arms_up_160: upperarm about local +-Z
POSES = {
    "rest": {},
    "raise_r": {"upperarm_r": quat.from_axis_angle([0, 0, -1], RAISE).tolist()},
    "raise_l": {"upperarm_l": quat.from_axis_angle([0, 0, 1], RAISE).tolist()},
}
# two_people: (pose, x offset m, z offset m) per person; the right one is closer (larger)
TWO = [("rest", -0.55, -0.6), ("raise_l", 0.45, 0.4)]


def _add_person(scene, body, garments, pose, offset):
    rig, b = body.rig, body.meshes[0]
    rot = {k: np.asarray(v) for k, v in pose.items()}
    S = rig.skin_matrices(rig.fk(rot))
    items = [(b, "#d8a48a")] + [(m, "#eeeeee") for g in garments for m in g.meshes]
    for mesh, color in items:
        p, n = lbs(mesh.positions, mesh.joints, mesh.weights, S, mesh.normals)
        geo = gfx.Geometry(
            positions=(p + offset).astype(np.float32),
            normals=n.astype(np.float32),
            indices=mesh.faces.astype(np.uint32),
        )
        mat = gfx.MeshPhongMaterial(color=color)
        if mesh.material is not None and mesh.material.base_color is not None:
            geo.texcoords = gfx.Buffer(mesh.uv.astype(np.float32))
            mat.map = gfx.Texture(mesh.material.base_color.decode(), dim=2)
            mat.color = "#ffffff"
        scene.add(gfx.Mesh(geo, mat))


def render(people, body, garments) -> np.ndarray:
    canvas = RenderCanvas(size=(W, H), pixel_ratio=1)
    renderer = gfx.WgpuRenderer(canvas)
    scene = gfx.Scene()
    scene.add(gfx.Background.from_color("#9aa4ad"))
    for pose, dx, dz in people:
        _add_person(scene, body, garments, POSES[pose], np.array([dx, 0.0, dz]))
    scene.add(gfx.AmbientLight(intensity=0.5))
    light = gfx.DirectionalLight(intensity=2.5)
    light.local.position = (1, 2, 3)
    scene.add(light)
    cam = gfx.PerspectiveCamera(40, W / H)
    cam.local.position = (0, 0.95, 3.6)
    cam.look_at((0, 0.95, 0))
    canvas.request_draw(lambda: renderer.render(scene, cam))
    return np.asarray(canvas.draw())[:, :, :3].copy()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--out", default="fixtures/rendered")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    body = load_body(a.assets)
    garments = [load_garment(Path(a.assets) / "garments" / g) for g in OUTFIT]
    scenes = {name: [(name, 0.0, 0.0)] for name in POSES} | {"two_people": TWO}
    for name, people in scenes.items():
        img = render(people, body, garments)
        cv2.imwrite(str(out / f"{name}.jpg"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 90])  # fmt: skip
        print(f"{name}.jpg")
    meta = {"size": [W, H], "camera": {"fov_v_deg": 40, "position": [0, 0.95, 3.6]},
            "outfit": OUTFIT, "poses": POSES, "two_people": TWO}  # fmt: skip
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
