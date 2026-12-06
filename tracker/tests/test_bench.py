"""T-101: tracker bench (per-stage timings of the stream)."""

import importlib.util
import json

import numpy as np
import pytest

from arm.config import Config
from arm.core.landmarks import Landmarks
from arm.core.rig_gltf import load_body_rig
from arm.core.synthetic import SyntheticCamera
from arm.service.stream import STAGES, PoseSolver
from tests.conftest import ASSETS, ROOT

_spec = importlib.util.spec_from_file_location("bench", ROOT / "tools/bench.py")
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)

needs_model = pytest.mark.skipif(
    not (ROOT / "models/pose_landmarker_full.task").is_file(), reason="models/ not downloaded"
)


def test_summarize_percentiles_and_missing_stages():
    rows = [{"read": float(i), "total": 10.0 + i} for i in range(101)]
    rows[0]["light"] = 4.0  # a stage that ran once
    s = bench.summarize(rows)
    assert list(s) == ["read", "light", "total"]  # STAGES order, absent stages left out
    assert s["read"] == {"n": 101, "mean": 50.0, "p50": 50.0, "p95": 95.0, "max": 100.0}
    assert s["light"]["n"] == 1 and s["light"]["p95"] == 4.0
    assert bench.summarize([]) == {}


def test_solver_reports_its_stages():
    fx = json.loads((ROOT / "fixtures/synthetic/random_200.json").read_text())
    k = SyntheticCamera.from_dict(fx["camera"]).intrinsics
    solver = PoseSolver(Config(), load_body_rig(ASSETS), k)
    solver(0, 0.0, Landmarks.from_dict(fx["frames"][0]))
    assert set(solver.timings) == {"bodyfit", "filter", "retarget", "placement", "packet"}
    assert all(v >= 0 for v in solver.timings.values())
    solver(1, 33.3, None)  # nobody: only body fit and the packet
    assert set(solver.timings) == {"bodyfit", "packet"}
    assert set(solver.timings) <= set(STAGES)


def test_markdown_lists_every_stage():
    stages = bench.summarize([{"read": 1.0, "total": 3.0}])
    report = {"source": "x.mp4", "size": [1080, 1920], "frames": 2, "fps": 30.0,
              "pose_model": "full", "stages": stages}  # fmt: skip
    md = bench.to_markdown(report)
    assert "1080x1920" in md and "| read | 1.00 | 1.00 | 1.00 |" in md and "| total |" in md


def test_missing_source_fails_cleanly(tmp_path):
    assert (
        bench.main(["--source", str(tmp_path / "nope.mp4"), "--out", str(tmp_path / "b.json")]) == 2
    )


@pytest.mark.slow
@needs_model
def test_bench_on_rendered_fixtures(tmp_path):
    """The whole stream on the rendered images: every stage timed, nothing exceeds the frame."""
    import cv2

    for i, n in enumerate(("rest", "raise_r", "raise_l", "rest")):
        cv2.imwrite(
            str(tmp_path / f"{i:02d}.png"), cv2.imread(str(ROOT / f"fixtures/rendered/{n}.jpg"))
        )
    out = tmp_path / "bench.json"
    assert bench.main(["--source", str(tmp_path), "--frames", "3", "--warmup", "1",
                       "--out", str(out)]) == 0  # fmt: skip
    r = json.loads(out.read_text())
    assert r["frames"] == 3 and r["warmup"] == 1 and r["size"] == [1080, 1440]
    assert r["person_frames"] == 4
    assert set(r["stages"]) == set(STAGES) - {"face"}  # person in every frame; no --face
    total = r["stages"]["total"]
    for name, s in r["stages"].items():
        assert s["n"] == 3 and 0 <= s["p50"] <= s["p95"] <= s["max"]
        assert s["p50"] <= total["max"] + 1e-6, name  # parts fit in the frame
    parts = ["read", "vision", "mask", "widths", "bodyfit", "filter", "retarget", "placement",
             "packet", "light", "ring", "send"]  # fmt: skip
    np.testing.assert_array_less(sum(r["stages"][k]["mean"] for k in parts), total["mean"] + 0.5)
    assert out.with_suffix(".md").read_text().startswith(str(tmp_path))
