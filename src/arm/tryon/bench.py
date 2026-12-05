"""Benchmark (T-80, ``make bench``): per-stage p50/p95 of the headless pipeline on a 600-frame
1080p video fixture, grouped against the SPEC 1 budget, plus micro-benchmarks of the Taichi
paths that are not in the pipeline yet (skinning + collision, cloth). Numbers only mean
something on the M4 dev machine; the report records the machine.

The video fixture is built from ``fixtures/rendered`` (rest / raise_r / raise_l held for
``hold`` frames each, padded to portrait 1080x1920) into ``reports/bench_input.mp4``.
"""

from __future__ import annotations

import json
import platform
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

# SPEC 1 budget (ms per frame). Groups are sums of logged stages; a group with a ``wall`` stage
# logged (pose and segmentation overlap since T-84: "vision") uses that wall time instead.
WALL = {"vision": "vision"}
BUDGET = {
    "vision": (("pose", "segment"), 33.0),
    "main": (("filter", "retarget", "place", "dress"), 5.0),
    "render_composite": (("render", "composite"), 10.0),
}
LATENCY_BUDGET_MS = 100.0
DISPLAY_MS = 1000.0 / 60.0  # one display refresh added to the latency estimate


def machine() -> dict:
    brand = ""
    try:
        brand = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                               text=True, timeout=2).stdout.strip()  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        pass
    return {"cpu": brand or platform.processor(), "machine": platform.machine(),
            "system": platform.system(), "python": platform.python_version(),
            "is_m4": "M4" in brand}  # fmt: skip


def make_fixture(
    path: str | Path,
    frames: int = 600,
    size=(1080, 1920),
    hold: int = 20,
    fixtures: str | Path = "fixtures/rendered",
    fps: float = 30.0,
) -> Path:
    """Portrait video (width, height) cycling the rendered poses."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    imgs = []
    for name in ("rest", "raise_r", "raise_l"):
        im = cv2.imread(str(Path(fixtures) / f"{name}.jpg"))
        s = w / im.shape[1]
        im = cv2.resize(im, (w, int(round(im.shape[0] * s))), interpolation=cv2.INTER_AREA)
        pad = h - im.shape[0]
        bg = [int(c) for c in np.median(im[:10].reshape(-1, 3), axis=0)]
        im = cv2.copyMakeBorder(im, pad // 2, pad - pad // 2, 0, 0, cv2.BORDER_CONSTANT,
                                value=bg) if pad > 0 else im[:h]  # fmt: skip
        imgs.append(im)
    wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(frames):
        wr.write(imgs[(i // hold) % len(imgs)])
    wr.release()
    return path


def stats(values) -> dict:
    v = np.asarray(list(values), np.float64)
    if v.size == 0:
        return {"n": 0}
    return {"n": int(v.size), "p50": round(float(np.percentile(v, 50)), 3),
            "p95": round(float(np.percentile(v, 95)), 3), "mean": round(float(v.mean()), 3),
            "max": round(float(v.max()), 3)}  # fmt: skip


def summarize(logs: list[dict], skip: int = 10) -> dict:
    """Per-stage and per-budget-group stats from the JSON-lines frame logs (first ``skip``
    frames dropped: model / shader warm-up). Only frames with a person count for groups."""
    rows = logs[skip:] if len(logs) > skip else logs
    names = sorted({k for r in rows for k in r["stages_ms"]})
    stages = {n: stats(r["stages_ms"][n] for r in rows if n in r["stages_ms"]) for n in names}
    person = [r for r in rows if r.get("person")]
    groups = {}

    def group_ms(r, g):
        st = r["stages_ms"]
        if g in WALL and WALL[g] in st:
            return st[WALL[g]]
        return sum(st.get(m, 0.0) for m in BUDGET[g][0])

    for g, (_, budget) in BUDGET.items():
        s = stats(group_ms(r, g) for r in person)
        s.update(budget_ms=budget, ok=bool(s.get("p95", np.inf) <= budget))
        groups[g] = s
    lat = stats(sum(group_ms(r, g) for g in BUDGET) + DISPLAY_MS for r in person)
    lat["budget_ms"] = LATENCY_BUDGET_MS
    lat["ok"] = bool(lat.get("p95", np.inf) < LATENCY_BUDGET_MS)
    lat["note"] = "sum of stage times + one 60 Hz refresh; sync pipeline, no prediction"
    groups["latency_estimate"] = lat
    return {"frames": len(logs), "measured_frames": len(rows), "person_frames": len(person),
            "stages": stages, "groups": groups}  # fmt: skip


def micro_taichi(assets_dir: str | Path, outfit, frames: int = 60) -> dict:
    """Isolated timings (no renderer on the GPU): ``TaichiDresser.pose`` for the outfit (LBS +
    collision, the pipeline path since T-81) and one ClothSim frame per sim garment (not in
    the pipeline yet), over an arms-up sweep."""
    from arm.core import quat
    from arm.core.rig import load_rom_poses
    from arm.tryon.assets import load_body, load_garment
    from arm.tryon.cloth import ClothSim
    from arm.tryon.collision_ti import TaichiCollider, ensure_taichi
    from arm.tryon.dress_ti import TaichiDresser
    from arm.tryon.regions import DEFAULT_PATH, load_region_map

    arch, fp = ensure_taichi()
    assets_dir = Path(assets_dir)
    body = load_body(assets_dir)
    B = body.meshes[0]
    poses = load_rom_poses(assets_dir / "body/rom_poses.json", body.rig)
    seq = [quat.slerp(poses["rest"], poses["arms_up_160"], t) for t in
           np.abs(np.sin(np.linspace(0, np.pi, frames)))]  # fmt: skip
    garments = [load_garment(assets_dir / "garments" / g, body.rig) for g in outfit]
    t0 = time.perf_counter()
    dresser = TaichiDresser(body, garments, load_region_map(DEFAULT_PATH))
    startup_s = time.perf_counter() - t0
    cloth_collider = TaichiCollider(B.faces, B.n_vertices, max_garment_verts=40000, cell=0.03,
                                    rings=2)  # fmt: skip
    sims = {it.key: ClothSim(it.garment.meshes[it.index], it.garment.meta["sim"], it.d_min,
                             cloth_collider)
            for it in dresser.items
            if it.garment.meta.get("sim", {}).get("enabled")
            and (it.garment.meshes[it.index].sim_weight > 0).any()}  # fmt: skip
    dress, cloth = [], {}
    for q in seq:
        t1 = time.perf_counter()
        posed = dresser.pose(q)
        dress.append((time.perf_counter() - t1) * 1000)
        if sims:
            cloth_collider.set_body(posed["body"][0])
        for key, sim in sims.items():
            # nearest faces of the target: in the pipeline these come from the dresser's push
            tgt = cloth_collider.push(posed[key][0], sim.d_min)
            bf = cloth_collider.best_faces(len(tgt))
            t2 = time.perf_counter()
            sim.step(tgt, best_face=bf)
            cloth.setdefault(key, []).append((time.perf_counter() - t2) * 1000)
    skip = min(5, frames // 4)
    return {"taichi": f"{arch}/{fp}", "frames": frames,
            "dresser_startup_s": round(startup_s, 2),
            "skin_collide_ms": stats(dress[1:]),
            "skin_collide_first_frame_ms": round(dress[0], 2),
            "cloth_ms": {k: stats(v[skip:]) for k, v in cloth.items()},
            "budgets": {"skin_collide": 5.0, "cloth_per_garment": 4.0}}  # fmt: skip


def markdown(report: dict) -> str:
    lines = [f"# bench ({report['machine']['cpu']}, {report.get('resolution')})", "",
             "| group | p50 ms | p95 ms | budget | ok |", "|---|---|---|---|---|"]  # fmt: skip
    for g, s in report["pipeline"]["groups"].items():
        lines.append(f"| {g} | {s.get('p50', '-')} | {s.get('p95', '-')} | "
                     f"{s['budget_ms']:.0f} | {'yes' if s['ok'] else 'NO'} |")  # fmt: skip
    lines += ["", "| stage | p50 ms | p95 ms |", "|---|---|---|"]
    for n, s in report["pipeline"]["stages"].items():
        lines.append(f"| {n} | {s.get('p50', '-')} | {s.get('p95', '-')} |")
    mt = report.get("micro")
    if mt:
        lines += ["", f"Taichi ({mt['taichi']}), isolated (no renderer on the GPU):", "",
                  "| path | p50 ms | p95 ms | budget |", "|---|---|---|---|",
                  f"| TaichiDresser.pose (outfit) | {mt['skin_collide_ms'].get('p50')} | "
                  f"{mt['skin_collide_ms'].get('p95')} | 5 |"]  # fmt: skip
        for k, s in mt["cloth_ms"].items():
            lines.append(f"| cloth {k} (not in pipeline) | {s.get('p50')} | {s.get('p95')} | 4 |")
    return "\n".join(lines) + "\n"


def run_bench(
    cfg,
    out: str | Path = "reports/bench.json",
    frames: int = 600,
    size=(1080, 1920),
    source: str | None = None,
    micro: bool = True,
) -> dict:
    from arm.tryon.app import DEFAULT_OUTFIT, run_headless

    out = Path(out)
    work = out.parent
    if source is None:
        src = work / f"bench_input_{size[0]}x{size[1]}_{frames}.mp4"
        if not src.is_file():
            make_fixture(src, frames, size)
        source = str(src)
    log = work / "bench_frames.jsonl"
    summary = run_headless(cfg, source, str(work / "bench_out.mp4"), DEFAULT_OUTFIT, str(log),
                           max_frames=frames, sync=True)  # fmt: skip
    logs = [json.loads(x) for x in log.read_text().splitlines()]
    report = {"machine": machine(), "resolution": f"{size[0]}x{size[1]}", "source": source,
              "wall_s": summary["seconds"], "pipeline": summarize(logs)}  # fmt: skip
    if micro:
        report["micro"] = micro_taichi(cfg.assets_dir, DEFAULT_OUTFIT)
    out.write_text(json.dumps(report, indent=2))
    out.with_suffix(".md").write_text(markdown(report))
    return report
