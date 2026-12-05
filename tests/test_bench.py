"""T-80: benchmark report (summary math, fixture video, a tiny end-to-end run)."""

import json

import cv2
import pytest

from arm.config import Config
from arm.tryon.bench import BUDGET, make_fixture, markdown, micro_taichi, run_bench, summarize
from tests.conftest import ASSETS, ROOT


def _log(i, person=True, **st):
    return {"frame_id": i, "timestamp_ms": i * 33.3, "person": person, "stages_ms": st}


def test_summarize_groups_and_budget():
    logs = [_log(i, pose=10.0, segment=5.0, retarget=1.0, dress=2.0, render=4.0,
                 composite=3.0, total=10.0) for i in range(30)]  # fmt: skip
    logs[20] = _log(20, person=False, pose=10.0, segment=5.0, composite=3.0, total=3.0)
    s = summarize(logs, skip=10)
    assert s["measured_frames"] == 20 and s["person_frames"] == 19
    assert s["stages"]["pose"]["p50"] == 10.0 and s["stages"]["retarget"]["n"] == 19
    g = s["groups"]
    assert g["vision"]["p95"] == 15.0 and g["vision"]["ok"]
    assert g["main"]["p95"] == 3.0 and g["main"]["ok"]
    assert g["render_composite"]["p95"] == 7.0 and g["render_composite"]["ok"]
    assert g["latency_estimate"]["p95"] == pytest.approx(25.0 + 1000 / 60, abs=1e-3)
    slow = [_log(i, pose=40.0, dress=500.0, render=4.0) for i in range(20)]
    g = summarize(slow, skip=0)["groups"]
    assert not g["vision"]["ok"] and not g["main"]["ok"] and not g["latency_estimate"]["ok"]
    assert set(BUDGET) <= set(g)


def test_make_fixture(tmp_path):
    p = make_fixture(tmp_path / "f.mp4", frames=12, size=(270, 480), hold=4,
                     fixtures=ROOT / "fixtures/rendered")  # fmt: skip
    cap = cv2.VideoCapture(str(p))
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 12
    assert (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))) == (
        270, 480)  # fmt: skip


@pytest.mark.gpu
@pytest.mark.slow
@pytest.mark.skipif(not (ROOT / "models/pose_landmarker_full.task").is_file(),
                    reason="models/ not downloaded")  # fmt: skip
def test_run_bench_tiny(tmp_path):
    cfg = Config()
    cfg.assets_dir, cfg.models_dir = str(ASSETS), str(ROOT / "models")
    out = tmp_path / "bench.json"
    rep = run_bench(cfg, out, frames=14, size=(270, 480), micro=False)
    data = json.loads(out.read_text())
    assert data["pipeline"]["frames"] == 14 and data["machine"]["cpu"]
    assert {"vision", "main", "render_composite", "latency_estimate"} <= set(
        data["pipeline"]["groups"])  # fmt: skip
    assert "| vision |" in out.with_suffix(".md").read_text()
    assert markdown(rep).startswith("# bench")


@pytest.mark.slow
def test_micro_taichi_reports_paths():
    m = micro_taichi(ASSETS, ["top_tee_white_01", "bottom_jeans_blue_01"], frames=8)
    assert m["skin_collide_ms"]["n"] > 0 and m["skin_collide_ms"]["p50"] > 0
    assert any(k.startswith("top_tee_white_01/") for k in m["cloth_ms"])


def test_vision_group_uses_wall_stage_when_logged():
    from arm.tryon.bench import summarize

    old = {"person": True, "stages_ms": {"pose": 14.0, "segment": 19.0}}
    new = {"person": True, "stages_ms": {"pose": 14.0, "segment": 19.0, "vision": 20.0}}
    assert summarize([old] * 5, skip=0)["groups"]["vision"]["p50"] == 33.0  # summed
    assert summarize([new] * 5, skip=0)["groups"]["vision"]["p50"] == 20.0  # wall time
