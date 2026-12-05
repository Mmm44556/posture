"""T-21.b: Taichi collision equals the numpy reference.

In-process: Taichi CPU in float64 (set by tests/conftest.py) must match numpy within 1e-5 m
everywhere. Metal is float32 only; it runs in a subprocess and must match on >= 99.9 % of
vertices (the rest are near-equidistant faces, see PROGRESS) and pass the T-21 criteria.
"""

import json
import os
import subprocess
import sys

import pytest

from arm.tryon.collision_parity import compare
from tests.conftest import ASSETS, ROOT

REGION_MAP = ROOT / "assets_meta/region_map.json"


def test_cpu_f64_matches_numpy():
    r = compare(ASSETS, REGION_MAP)
    assert r["max_diff"] < 1e-5, r
    assert r["worst_pen_pct_ti"] <= 0.1 and r["worst_mean_disp_mm_ti"] < 3.0


@pytest.mark.gpu
def test_metal_f32_matches_numpy():
    env = {**os.environ, "ARM_TI_ARCH": "metal", "ARM_TI_FP": "f32"}
    proc = subprocess.run(
        [sys.executable, "-m", "arm.tryon.collision_parity", str(ASSETS), str(REGION_MAP)],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    r = json.loads(proc.stdout.strip().splitlines()[-1])
    assert r["n_mismatch"] <= 0.001 * r["n_verts"], r
    assert r["worst_pen_pct_ti"] <= 0.1 and r["worst_mean_disp_mm_ti"] < 3.0, r
