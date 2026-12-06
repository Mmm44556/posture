"""Write the Unity EditMode test fixtures (D-19), deterministic:

- ``pose_roundtrip.json`` (M3): rest TRS from the body glb, plus pose packets with the joint
  world positions Python FK expects. Unity applies each packet the runtime way and compares bone
  positions with ``(-x, y, z)`` of these.
- ``ring_fixture.bytes`` (M4): a small frame ring written by ``FrameMmapWriter`` (``ring_pixel``
  gives every pixel; odd frames also carry the D-26 label plane, ``ring_label``), read back by
  the C# ``FrameRingReader``.
- ``cloth_fixture.json`` (cloth): a hanging sheet run through Python ``ClothSim`` (ti.cpu f64,
  no collider) towards moving targets; the C# ``ClothSolver`` must give the same positions and
  the same edge order / colouring.
- ``gesture_fixture.json`` (D-24): a synthetic landmark timeline (dwell, pass-through, turned
  away, short dropout, tile to tile) reduced to the packet's ``hands`` / ``facing``, with the
  triggers and progress of Python ``DwellSelector``; the C# port must match frame by frame.

    uv run python tools/export_unity_fixture.py [--dir fixtures/unity] [--dir <unity tests dir>]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from arm.core import quat
from arm.core.bridge import make_packet
from arm.core.frame_mmap import FrameMmapWriter
from arm.core.synthetic import random_rotations
from arm.tryon.assets import load_body

ROOT = Path(__file__).resolve().parents[1]
CAM = [1080, 1920, 1500.0, 1500.0, 540.0, 960.0]
N_CASES = 6


def build(assets_dir: Path = ROOT / "assets") -> dict:
    rig = load_body(assets_dir).rig
    rng = np.random.default_rng(2026)
    cases = []
    for i in range(N_CASES):
        q = quat.IDENTITY[None].repeat(rig.n, 0) if i == 0 else random_rotations(rig, rng)
        root = np.eye(4)
        if i > 0:
            root[:3, :3] = quat.to_matrix(quat.random(1, rng)[0])
        root[:3, 3] = [rng.uniform(-0.3, 0.3), rng.uniform(-1.0, -0.8), rng.uniform(-3.5, -2.0)]
        pkt = make_packet(i, i * 33.333, rig.names, q, root, CAM).to_dict()
        # expected positions from the packet as Unity receives it (rounded JSON values)
        rot = np.asarray(pkt["rot"]).reshape(-1, 4)
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = quat.to_matrix(np.asarray(pkt["root_q"])), pkt["root_p"]
        expected = rig.joint_positions(rot, root=m)
        cases.append({"packet": pkt, "expected": np.round(expected.ravel(), 7).tolist()})
    return {
        "names": list(rig.names),
        "rest_t": np.round(rig.rest_t.ravel(), 7).tolist(),
        "rest_r": np.round(rig.rest_r.ravel(), 7).tolist(),  # [w,x,y,z]
        "cases": cases,
    }


RING_W, RING_H, RING_SLOTS, RING_FRAMES = 8, 4, 3, 4
RING_LABELS = (3, 2)  # label plane (width, height)


def ring_pixel(seq: int) -> np.ndarray:
    """(H,W,4) RGBA of frame ``seq`` in the ring fixture (alpha = mask on odd seq)."""
    y, x = np.mgrid[0:RING_H, 0:RING_W]
    px = np.stack([(x * 16 + seq) % 256, y * 32, np.full_like(x, seq * 10),
                   np.full_like(x, 255)], -1).astype(np.uint8)  # fmt: skip
    if seq % 2:
        px[..., 3] = (x * 30 + y) % 256
    return px


def ring_label(seq: int) -> np.ndarray:
    """(label_h, label_w, 2) labels of frame ``seq`` (person, clothes)."""
    y, x = np.mgrid[0 : RING_LABELS[1], 0 : RING_LABELS[0]]
    return np.stack([(seq * 7 + y * 3 + x) % 256, (seq * 7 + y * 3 + x + 50) % 256], -1).astype(
        np.uint8
    )


def build_ring(path: Path) -> bytes:
    w = FrameMmapWriter(path, RING_W, RING_H, RING_SLOTS, RING_LABELS)
    for s in range(RING_FRAMES):  # 4 frames into 3 slots: seq 0 is overwritten
        px = ring_pixel(s)
        w.write(s, 1000.0 + s * 33.0, px[..., :3], px[..., 3] if s % 2 else None,
                ring_label(s) if s % 2 else None)  # fmt: skip
    w.mm[60:64] = 0  # writer pid: keep the file deterministic
    w.close()
    return path.read_bytes()


CLOTH_N, CLOTH_SIZE, CLOTH_FRAMES, CLOTH_JUMP_FRAME = 8, 0.21, 24, 16
CLOTH_SIM = {"stiffness": 0.8, "damping": 0.1}


def cloth_sheet():
    """(positions (V,3), faces (F,3), weights (V,)) of a vertical sheet, top row pinned."""
    n = CLOTH_N
    g = np.linspace(0, CLOTH_SIZE, n)
    xs, ys = np.meshgrid(g, g[::-1])
    pos = np.stack([xs.ravel(), 1.0 + ys.ravel(), np.full(n * n, 0.5)], 1)
    faces = []
    for r in range(n - 1):
        for c in range(n - 1):
            a, b, d, e = r * n + c, r * n + c + 1, (r + 1) * n + c, (r + 1) * n + c + 1
            faces += [[a, d, b], [b, d, e]]
    w = np.where(np.arange(n * n) % 2 == 0, 0.3, 0.6)
    w[:n] = 0.0
    w[n * n - 1] = 0.9  # out of spec: clamped to 0.6 by both solvers
    return pos.astype(np.float32), np.array(faces, np.int32), w.astype(np.float32)


def cloth_target(pos: np.ndarray, f: int) -> np.ndarray:
    """Target of frame ``f``: swing about z and sway in x; a 0.3 m jump at CLOTH_JUMP_FRAME."""
    a = 0.4 * np.sin(f * 0.35)
    c, s = np.cos(a), np.sin(a)
    pivot = np.array([CLOTH_SIZE / 2, 1.0 + CLOTH_SIZE, 0.5])
    p = (pos - pivot) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) + pivot
    p[:, 0] += 0.06 * np.sin(f * 0.5) + (0.3 if f >= CLOTH_JUMP_FRAME else 0.0)
    p[:, 1] += 0.03 * f / CLOTH_FRAMES
    return p


def build_cloth() -> dict:
    from arm.tryon.assets import SkinnedMesh
    from arm.tryon.cloth import ClothSim
    from arm.tryon.collision_ti import ensure_taichi

    if ensure_taichi("cpu", "f64") != ("cpu", "f64"):
        raise RuntimeError("cloth fixture needs Taichi cpu/f64 (set ARM_TI_ARCH=cpu ARM_TI_FP=f64)")
    pos, faces, w = cloth_sheet()
    v = len(pos)
    z4 = np.zeros((v, 4))
    f32, i32 = np.float32, np.int32
    mesh = SkinnedMesh("sheet", pos, np.tile([0, 0, 1.0], (v, 1)).astype(f32),
                       np.zeros((v, 2), f32), faces, z4.astype(i32), z4.astype(f32),
                       z4.astype(f32), {}, {}, np.zeros(v), np.zeros(v, i32), w, None)  # fmt: skip
    sim = ClothSim(mesh, CLOTH_SIM, np.zeros(v))
    frame_dt = 1.0 / 30.0
    targets, expected = [], []
    for f in range(CLOTH_FRAMES):
        t = cloth_target(pos.astype(np.float64), f).astype(np.float32)
        targets.append(t)
        expected.append(sim.step(t, frame_dt))
    colors = np.repeat(np.arange(sim.n_colors), np.diff(sim.color_offsets))
    r7 = lambda a: np.round(np.asarray(a, np.float64).ravel(), 7).tolist()  # noqa: E731
    return {
        "rest": r7(pos),
        "faces": np.asarray(faces).ravel().tolist(),
        "weights": r7(w),
        "stiffness": CLOTH_SIM["stiffness"],
        "damping": CLOTH_SIM["damping"],
        "iterations": sim.iters,
        "attach": sim.attach,
        "frame_dt": frame_dt,
        "edges": sim.edges.ravel().tolist(),
        "colors": colors.tolist(),
        "targets": r7(np.stack(targets)),
        "expected": r7(np.stack(expected)),
        "resets": sim.resets,
    }


GESTURE_FPS = 30


def build_gestures() -> dict:
    from dataclasses import replace

    from arm.core.landmarks import IDX
    from arm.core.synthetic import load_fixture_landmarks
    from arm.tryon.gestures import DwellSelector, column_tiles, facing_camera, hand_points

    fx = json.loads((ROOT / "fixtures/synthetic/rom_poses.json").read_text())
    base = load_fixture_landmarks(fx)[0]  # rest, facing the camera
    tiles = column_tiles(["top_a", "top_b"], "left") + column_tiles(["bottom_a"], "right")

    def centre(t):
        return ((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2)

    def hand(xy, yaw=0.0):  # right hand at a DISPLAY point (mirrored), body turned by yaw
        im, world = base.image.copy(), base.world.copy()
        x = 1.0 - xy[0]
        im[IDX["right_wrist"], :2] = [x, xy[1] + 0.01]
        im[IDX["right_index"], :2] = [x, xy[1] - 0.01]
        if yaw:
            c, s = np.cos(np.radians(yaw)), np.sin(np.radians(yaw))
            world[:, [0, 2]] = world[:, [0, 2]] @ np.array([[c, -s], [s, c]]).T
        return replace(base, image=im, world=world)

    away = hand((0.5, 0.9))
    a, b, r = (centre(t) for t in tiles)
    sweep = [hand((x, a[1])) for x in np.linspace(0.0, 0.5, 30)]
    frames = (
        [away] * 5 + [hand(a)] * 90  # dwell 3 s: one trigger
        + [away] * 10 + sweep + sweep[::-1] + [away] * 10  # pass through: none
        + [hand(a, yaw=100)] * 60 + [away] * 10  # turned away: none
        + [hand(r)] * 15 + [None] * 3 + [hand(r)] * 25  # 0.1 s dropout is tolerated
        + [away] * 10 + [hand(a)] * 20 + [hand(b)] * 40  # tile to tile restarts the dwell
        + [None] * 10
    )  # fmt: skip
    sel = DwellSelector(tiles)
    out = []
    for i, lm in enumerate(frames):
        t = i * 1000 / GESTURE_FPS
        hit = sel.update(lm, t)
        pts = [] if lm is None else hand_points(lm, mirror=False)
        prog = next(iter(sel.progress.items()), ("", 0.0))
        out.append({
            "t": t, "hands": np.round(np.concatenate(pts), 7).tolist() if pts else [],
            "facing": bool(lm is not None and facing_camera(lm)), "trigger": hit or "",
            "progress_id": prog[0], "progress": round(float(prog[1]), 7),
        })  # fmt: skip
    return {
        "dwell_ms": sel.dwell_ms, "grace_ms": sel.grace_ms,
        "tiles": [{"id": t.id, "x0": t.x0, "y0": t.y0, "x1": t.x1, "y1": t.y1} for t in tiles],
        "frames": out,
    }  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", action="append", help="output directory (repeatable)")
    args = ap.parse_args()
    data = json.dumps(build(), separators=(",", ":"))
    cloth = json.dumps(build_cloth(), separators=(",", ":"))
    gestures = json.dumps(build_gestures(), separators=(",", ":"))
    for d in args.dir or [str(ROOT / "fixtures/unity")]:
        Path(d).mkdir(parents=True, exist_ok=True)
        (Path(d) / "pose_roundtrip.json").write_text(data + "\n", encoding="utf-8")
        build_ring(Path(d) / "ring_fixture.bytes")
        (Path(d) / "cloth_fixture.json").write_text(cloth + "\n", encoding="utf-8")
        (Path(d) / "gesture_fixture.json").write_text(gestures + "\n", encoding="utf-8")
        print(d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
