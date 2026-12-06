"""Fit a CLO3D garment export onto a wardrobe outfit and write a new outfit FBX (Blender script).

Run with Blender in the background (factory settings, nothing in the user's Blender changes):

    /Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
        --python tools/clo_garment.py -- \
        --outfit ../armirror-avatar/out/outfits/m07_tucked_tee_wool.fbx \
        --garment T-shirt_fbx_thin/T-shirt_fbx_thin.fbx --replace toigo_basic_tucked_t-shirt \
        --look m09_clo_tee_wool --item clo_tee --out reports/clo/m09_clo_tee_wool.fbx

A CLO export is one static, unskinned mesh, draped on CLO's own avatar (other height, arms
lower than the wardrobe's A-pose) and very dense. Steps:

1. Decimate to ``--faces`` triangles; one material from the ``*_diffuse/normal/roughness_1001``
   maps next to the FBX, resized to ``--tex`` px.
2. Rigid align: the shoulder top (surface height at |x| in the shoulder band) onto the body's,
   chest front-back centre onto the body's. No scale (``--scale`` to override).
3. Sleeves: the sleeve axis (centroids of two x slices) is compared with the host's upper arm
   bone. The host's arms are posed to the garment's angle, weights are transferred from that
   posed body, then the arms are posed back past rest by the same rotation and the garment is
   deformed with them: the sleeves end up on the host's rest arms, blended like a skin.
4. Push out: vertices inside the rest body move to its surface + ``--clearance`` (shrinkwrap,
   outside only).
5. Final weights from the rest body (nearest face, interpolated), at most 4 per vertex.
6. The replaced item is removed, objects are renamed to ``<look>.*`` and the file is exported
   with the wardrobe's FBX settings (armirror-avatar make_avatar.py), plus a preview PNG.

Inputs are only read; ``armirror-avatar/`` and the CLO folder are not modified.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

SHOULDER_BAND = (0.12, 0.16)  # |x| (m) where the shoulder top is measured, outside the neck
SLEEVE_SLICES = ((0.20, 0.22), (0.25, 0.27))  # |x| slices whose centroids give the sleeve axis


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="clo_garment")
    p.add_argument("--outfit", required=True, type=Path)
    p.add_argument("--garment", required=True, type=Path)
    p.add_argument(
        "--replace", default="", help="item to remove from the outfit (name after the dot)"
    )
    p.add_argument("--look", required=True, help="new outfit name, e.g. m09_clo_tee_wool")
    p.add_argument(
        "--item", required=True, help="garment item name; 'pant'/'short'... make it a bottom"
    )
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--faces", type=int, default=24000)
    p.add_argument("--tex", type=int, default=2048)
    p.add_argument("--clearance", type=float, default=0.006, help="m outside the body")
    p.add_argument("--scale", type=float, default=1.0)
    p.add_argument(
        "--xy-scale", type=float, default=1.0, help="extra width/depth scale (collar room)"
    )
    p.add_argument("--dz", type=float, default=0.0, help="m added to the automatic vertical offset")
    p.add_argument(
        "--sleeve-smooth", type=int, default=30, help="diffusion steps of the arm weight"
    )
    p.add_argument(
        "--over", default="", help="item the garment hangs over (e.g. pants): pushed outside it"
    )
    return p.parse_args(argv)


def world_verts(o: bpy.types.Object, evaluated: bool = False) -> list[Vector]:
    if evaluated:
        dg = bpy.context.evaluated_depsgraph_get()
        e = o.evaluated_get(dg)
        m = e.to_mesh()
        vs = [o.matrix_world @ v.co for v in m.vertices]
        e.to_mesh_clear()
        return vs
    return [o.matrix_world @ v.co for v in o.data.vertices]


def shoulder_top(vs: list[Vector], zmin: float) -> float:
    """Highest surface point in the shoulder band, both sides averaged (m)."""
    tops = []
    for sign in (1, -1):
        zs = [v.z for v in vs if SHOULDER_BAND[0] <= sign * v.x <= SHOULDER_BAND[1] and v.z > zmin]
        tops.append(max(zs))
    return sum(tops) / 2


def chest_mid_y(vs: list[Vector], z: float) -> float:
    ys = [v.y for v in vs if abs(v.x) < 0.05 and abs(v.z - z) < 0.02]
    return (min(ys) + max(ys)) / 2


def sleeve_axis(vs: list[Vector], sign: int) -> tuple[Vector, Vector]:
    """(point, unit direction outward) of the sleeve on side ``sign`` (+1 = character left, +x)."""
    cs = []
    for lo, hi in SLEEVE_SLICES:
        sel = [v for v in vs if lo <= sign * v.x <= hi]
        cs.append(sum(sel, Vector()) / len(sel))
    return cs[0], (cs[1] - cs[0]).normalized()


def decimate(o: bpy.types.Object, faces: int) -> None:
    n = sum(len(p.vertices) - 2 for p in o.data.polygons)
    if n <= faces:
        return
    m = o.modifiers.new("decimate", "DECIMATE")
    m.ratio = faces / n
    m.use_collapse_triangulate = True
    apply_modifier(o, m)


def apply_modifier(o: bpy.types.Object, m: bpy.types.Modifier) -> None:
    with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o]):
        bpy.ops.object.modifier_apply(modifier=m.name)


def transfer_weights(src: bpy.types.Object, dst: bpy.types.Object) -> None:
    """Replace ``dst``'s vertex groups by ``src``'s, interpolated from the nearest face."""
    dst.vertex_groups.clear()
    for g in src.vertex_groups:
        dst.vertex_groups.new(name=g.name)
    m = dst.modifiers.new("weights", "DATA_TRANSFER")
    m.object = src
    m.use_vert_data = True
    m.data_types_verts = {"VGROUP_WEIGHTS"}
    m.vert_mapping = "POLYINTERP_NEAREST"
    m.layers_vgroup_select_src = "ALL"
    m.layers_vgroup_select_dst = "NAME"
    apply_modifier(dst, m)
    with bpy.context.temp_override(object=dst, active_object=dst, selected_objects=[dst]):
        bpy.ops.object.vertex_group_clean(group_select_mode="ALL", limit=0.01)
        bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
        bpy.ops.object.vertex_group_normalize_all(lock_active=False)


def rotate_bone(arm: bpy.types.Object, bone: str, rot: Matrix) -> None:
    """Rotate a pose bone (and its children) by world rotation ``rot`` about its head."""
    pb = arm.pose.bones[bone]
    head_w = arm.matrix_world @ pb.head
    w = arm.matrix_world @ pb.matrix
    w = Matrix.Translation(head_w) @ rot.to_4x4() @ Matrix.Translation(-head_w) @ w
    pb.matrix = arm.matrix_world.inverted() @ w
    bpy.context.view_layer.update()


def push_out(gar: bpy.types.Object, body: bpy.types.Object, a: argparse.Namespace) -> None:
    """Move garment vertices inside ``body`` to its surface + clearance. With ``--over`` (an
    untucked hem over pants), below that item's top the clearance grows by how far the item
    stands off the body (95th percentile over the covered height), fading out over 4 cm above:
    pushing against the open pants mesh itself snags on its rim."""
    shrink(gar, body, a.clearance, "")
    if not a.over:
        return
    under = next(
        o for o in bpy.data.objects if o.type == "MESH" and o.name.split(".", 1)[-1] == a.over
    )
    uv = world_verts(under)
    top = max(v.z for v in uv)
    lo = min((gar.matrix_world @ v.co).z for v in gar.data.vertices)
    tree = BVHTree.FromObject(body, bpy.context.evaluated_depsgraph_get())
    inv = body.matrix_world.inverted()
    gaps = sorted(tree.find_nearest(inv @ v)[3] for v in uv if v.z > lo)
    gap = gaps[int(0.95 * (len(gaps) - 1))] if gaps else 0.0
    vg = gar.vertex_groups.new(name="over")
    for v in gar.data.vertices:
        z = (gar.matrix_world @ v.co).z
        if z < top + 0.04:
            t = min(1.0, (top + 0.04 - z) / 0.04)
            vg.add([v.index], t * t * (3 - 2 * t), "REPLACE")
    shrink(gar, body, a.clearance + gap, "over")
    gar.vertex_groups.remove(gar.vertex_groups["over"])
    push_out.gap = gap  # type: ignore[attr-defined]


def shrink(gar: bpy.types.Object, target: bpy.types.Object, offset: float, group: str) -> None:
    m = gar.modifiers.new("outside", "SHRINKWRAP")
    m.target = target
    m.wrap_method = "NEAREST_SURFACEPOINT"
    m.wrap_mode = "OUTSIDE_SURFACE"
    m.offset = offset
    m.vertex_group = group
    apply_modifier(gar, m)


def adjacency(mesh: bpy.types.Mesh) -> list[list[int]]:
    adj: list[list[int]] = [[] for _ in mesh.vertices]
    for e in mesh.edges:
        i, j = e.vertices
        adj[i].append(j)
        adj[j].append(i)
    return adj


def diffuse(w: list[float], adj: list[list[int]], n: int) -> list[float]:
    """``n`` Jacobi steps of neighbour averaging (half self, half neighbours)."""
    for _ in range(n):
        w = [
            0.5 * w[i] + 0.5 * (sum(w[j] for j in nb) / len(nb)) if nb else w[i]
            for i, nb in enumerate(adj)
        ]
    return w


def make_material(
    name: str, folder: Path, stem: str, size: int, out_dir: Path
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Metallic"].default_value = 0.0

    def image(kind: str, colour: bool) -> bpy.types.Image | None:
        p = folder / f"{stem}_{kind}_1001.png"
        if not p.exists():
            return None
        img = bpy.data.images.load(str(p))
        if img.size[0] > size:
            img.scale(size, size)
        out = out_dir / f"{name}_{kind}.png"
        img.filepath_raw = str(out)
        img.file_format = "PNG"
        img.save()
        img.colorspace_settings.name = "sRGB" if colour else "Non-Color"
        return img

    if img := image("diffuse", True):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = img
        nt.links.new(n.outputs["Color"], bsdf.inputs["Base Color"])
    if img := image("roughness", False):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = img
        nt.links.new(n.outputs["Color"], bsdf.inputs["Roughness"])
    if img := image("normal", False):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = img
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(n.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def render_preview(path: Path, meshes: list[bpy.types.Object]) -> None:
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "TEXTURE"
    sc.render.resolution_x, sc.render.resolution_y = 600, 900
    sc.render.film_transparent = False
    cam = bpy.data.objects.new("preview cam", bpy.data.cameras.new("preview cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 1.1
    shots = []
    for i, (loc, rot) in enumerate(
        [
            ((0, -3, 1.2), (math.pi / 2, 0, 0)),
            ((3, 0, 1.2), (math.pi / 2, 0, math.pi / 2)),
            ((0, 3, 1.2), (math.pi / 2, 0, math.pi)),
        ]
    ):
        cam.location, cam.rotation_euler = loc, rot
        sc.render.filepath = str(path.with_name(f"{path.stem}_{i}.png"))
        bpy.ops.render.render(write_still=True)
        shots.append(sc.render.filepath)
    imgs = [bpy.data.images.load(s) for s in shots]
    w, h = imgs[0].size
    out = bpy.data.images.new("preview", w * len(imgs), h)
    px = [0.0] * (w * len(imgs) * h * 4)
    for k, im in enumerate(imgs):
        src = list(im.pixels)
        for y in range(h):
            row = src[y * w * 4 : (y + 1) * w * 4]
            o = (y * w * len(imgs) + k * w) * 4
            px[o : o + w * 4] = row
    out.pixels = px
    out.filepath_raw = str(path)
    out.file_format = "PNG"
    out.save()
    for s in shots:
        Path(s).unlink()


def main(a: argparse.Namespace) -> dict:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "look": a.look,
        "item": a.item,
        "outfit": a.outfit.name,
        "garment": a.garment.name,
    }

    bpy.ops.import_scene.fbx(filepath=str(a.outfit))
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    old = arm.name
    body = next(o for o in bpy.data.objects if o.name.endswith(".body"))
    if a.replace:
        rm = [
            o
            for o in bpy.data.objects
            if o.type == "MESH" and o.name.split(".", 1)[-1] == a.replace
        ]
        if not rm:
            raise SystemExit(f"--replace {a.replace!r}: not in {a.outfit.name}")
        for o in rm:
            bpy.data.objects.remove(o)

    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=str(a.garment))
    new = [o for o in bpy.data.objects if o not in before]
    gar = next(o for o in new if o.type == "MESH")
    for o in new:
        if o is not gar:
            bpy.data.objects.remove(o)
    with bpy.context.temp_override(
        object=gar, active_object=gar, selected_objects=[gar], selected_editable_objects=[gar]
    ):
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    report["source_faces"] = len(gar.data.polygons)

    # 1. decimate, one material
    bm = bmesh.new()
    bm.from_mesh(gar.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(gar.data)
    bm.free()
    decimate(gar, a.faces)
    gar.data.materials.clear()
    tex_dir = a.out.parent / f"{a.look}_textures"
    tex_dir.mkdir(exist_ok=True)
    gar.data.materials.append(
        make_material(f"{a.look}.{a.item}", a.garment.parent, a.garment.stem, a.tex, tex_dir)
    )
    report["faces"] = len(gar.data.polygons)

    # 2. rigid align
    if a.scale != 1.0:
        gar.data.transform(Matrix.Scale(a.scale, 4))
    bv, gv = world_verts(body), world_verts(gar)
    zb = shoulder_top(bv, 1.2)
    zg = shoulder_top(gv, min(v.z for v in gv) + 0.3)
    dz = zb - zg + a.clearance
    yb, yg = chest_mid_y(bv, zb - 0.25), chest_mid_y(gv, zg - 0.25)
    gar.data.transform(Matrix.Translation((0, yb - yg, dz + a.dz)))
    if a.xy_scale != 1.0:  # about the neck axis
        gar.data.transform(
            Matrix.Translation((0, yb, 0))
            @ Matrix.Diagonal((a.xy_scale, a.xy_scale, 1, 1))
            @ Matrix.Translation((0, -yb, 0))
        )
    report["align_m"] = [0.0, round(yb - yg, 4), round(dz, 4)]

    # 3. sleeves onto the host's rest arms
    gv = world_verts(gar)
    rots = {}
    for side, sign in (("Left", 1), ("Right", -1)):
        bone = f"mixamorig:{side}Arm"
        pb = arm.pose.bones[bone]
        d_host = (arm.matrix_world @ pb.tail - arm.matrix_world @ pb.head).normalized()
        _, d_gar = sleeve_axis(gv, sign)
        rots[bone] = d_host.rotation_difference(d_gar).to_matrix()
        report[f"sleeve_deg_{side.lower()}"] = round(math.degrees(d_host.angle(d_gar)), 1)
    for bone, r in rots.items():  # arms down to the garment's angle
        rotate_bone(arm, bone, r)
    posed = body.copy()
    posed.data = body.data.copy()
    bpy.context.scene.collection.objects.link(posed)
    for m in list(posed.modifiers):
        if m.type == "ARMATURE":
            m.object = arm
            apply_modifier(posed, m)
    transfer_weights(posed, gar)
    bpy.data.objects.remove(posed)
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    # per side: how much each vertex belongs to the arm (arm bones' weight sum), diffused over the
    # garment so the armpit stretch spreads over a band, then rotated back up by that fraction
    adj = adjacency(gar.data)
    co = [gar.matrix_world @ v.co for v in gar.data.vertices]
    for side in ("Left", "Right"):
        bone = f"mixamorig:{side}Arm"
        ids = {
            g.index
            for g in gar.vertex_groups
            if g.name.startswith(f"mixamorig:{side}") and any(k in g.name for k in ("Arm", "Hand"))
        }
        w = [sum(e.weight for e in v.groups if e.group in ids) for v in gar.data.vertices]
        w = diffuse(w, adj, a.sleeve_smooth)
        joint = arm.matrix_world @ arm.pose.bones[bone].head
        q = rots[bone].to_quaternion().inverted()
        for i, wi in enumerate(w):
            if wi > 1e-3:
                co[i] = joint + Quaternion().slerp(q, min(1.0, wi)) @ (co[i] - joint)
    inv = gar.matrix_world.inverted()
    for v, c in zip(gar.data.vertices, co, strict=True):
        v.co = inv @ c
    gar.data.update()

    # 4. push out of the rest body (and the layer below); smooth the kinks, push again
    for k in range(3):
        if k:
            m = gar.modifiers.new("smooth", "SMOOTH")
            m.factor, m.iterations = 0.5, 4
            apply_modifier(gar, m)
        push_out(gar, body, a)

    if a.over:
        report["over_gap_m"] = round(push_out.gap, 4)  # type: ignore[attr-defined]

    # 5. final weights, skin to the armature
    transfer_weights(body, gar)
    gar.parent = arm
    gar.matrix_parent_inverse = arm.matrix_world.inverted()
    m = gar.modifiers.new("Armature", "ARMATURE")
    m.object = arm

    # 6. rename, export, preview
    gar.name = gar.data.name = f"{a.look}.{a.item}"
    for o in bpy.data.objects:
        if o.name.startswith(old + "."):
            o.name = a.look + o.name[len(old) :]
            if o.type == "MESH":
                o.data.name = o.name
                for s in o.material_slots:
                    if s.material and s.material.name.startswith(old + "."):
                        s.material.name = a.look + s.material.name[len(old) :]
    arm.name = arm.data.name = a.look
    report["items"] = sorted(o.name.split(".", 1)[1] for o in bpy.data.objects if o.type == "MESH")

    bpy.ops.object.select_all(action="DESELECT")
    for o in bpy.data.objects:
        if o.type in {"ARMATURE", "MESH"}:
            o.select_set(True)
    bpy.ops.export_scene.fbx(
        filepath=str(a.out), use_selection=True, object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False, apply_unit_scale=True, apply_scale_options="FBX_SCALE_UNITS",
        axis_forward="-Z", axis_up="Y", path_mode="COPY", embed_textures=True,
        mesh_smooth_type="FACE", bake_anim=False,
    )  # fmt: skip
    render_preview(
        a.out.with_name(f"{a.look}_preview.png"), [o for o in bpy.data.objects if o.type == "MESH"]
    )
    a.out.with_name(f"{a.look}_report.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    args = parse(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
    print(json.dumps(main(args)))
