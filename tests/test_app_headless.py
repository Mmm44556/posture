"""T-60: headless end-to-end run on a video made from the rendered fixtures."""

import json
import subprocess
import sys

import cv2
import numpy as np
import pytest

from tests.conftest import ROOT

pytestmark = [pytest.mark.gpu, pytest.mark.slow]
needs_model = pytest.mark.skipif(
    not (ROOT / "models/pose_landmarker_full.task").is_file(), reason="models/ not downloaded"
)
N = 8


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    d = tmp_path_factory.mktemp("clip")
    frames = [cv2.imread(str(ROOT / f"fixtures/rendered/{n}.jpg")) for n in ("rest", "raise_r")]
    frames = [cv2.resize(f, (540, 720)) for f in frames]
    path = d / "in.mp4"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (540, 720))
    for i in range(N):
        w.write(frames[(i // 4) % 2])
    w.release()
    return path


@needs_model
def test_headless_cli_end_to_end(clip, tmp_path):
    out = tmp_path / "out.mp4"
    r = subprocess.run(
        [sys.executable, "-m", "arm.tryon.cli", "--source", str(clip), "--headless", "--sync",
         "--out", str(out), "--set", f"assets_dir={ROOT / 'assets'}",
         "--set", f"models_dir={ROOT / 'models'}"],
        capture_output=True, text=True, cwd=ROOT,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr[-3000:]
    summary = json.loads(r.stdout.strip().splitlines()[-1])
    assert summary["frames"] == N
    cap = cv2.VideoCapture(str(out))
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == N
    logs = [json.loads(line) for line in (tmp_path / "out.log.jsonl").read_text().splitlines()]
    assert [x["frame_id"] for x in logs] == list(range(N))
    for x in logs:
        assert {"pose", "segment", "composite", "total"} <= set(x["stages_ms"])
    assert sum(x["person"] for x in logs) >= N - 1  # the rendered person is found
    with_person = [x for x in logs if x["person"]]
    assert all({"retarget", "place", "dress", "render"} <= set(x["stages_ms"]) for x in with_person)
    # the output differs from the (mirrored) input where the garments are drawn
    ok, frame = cap.read()
    src = cv2.VideoCapture(str(clip))
    _, inp = src.read()
    diff = np.abs(frame.astype(int) - inp[:, ::-1].astype(int)).sum(-1)
    assert (diff > 60).mean() > 0.02


def test_cli_requires_source_and_out():
    from arm.tryon.cli import main

    assert main(["--headless"]) == 2
    assert main([]) == 1  # windowed mode not available yet


@needs_model
def test_multiprocess_matches_sync(clip, tmp_path):
    """Same video: the multi-process run (vision in process A over a lossless ring) gives the
    same frames and the same pose results as --sync."""
    from arm.config import Config
    from arm.tryon.app import run_headless

    cfg = Config()
    cfg.assets_dir, cfg.models_dir = str(ROOT / "assets"), str(ROOT / "models")
    res = {}
    for sync in (True, False):
        d = tmp_path / ("sync" if sync else "mp")
        d.mkdir()
        s = run_headless(cfg, str(clip), str(d / "out.mp4"), sync=sync,
                         landmarks_path=str(d / "lm.jsonl"))  # fmt: skip
        assert s["frames"] == N and s["restarts"] == 0
        res[sync] = [json.loads(x) for x in (d / "lm.jsonl").read_text().splitlines()]
    a, b = res[True], res[False]
    assert [x["frame_id"] for x in a] == [x["frame_id"] for x in b] == list(range(N))
    for x, y in zip(a, b, strict=True):
        assert (x["landmarks"] is None) == (y["landmarks"] is None)
        if x["landmarks"] is not None:
            for k in ("world", "image", "visibility"):
                np.testing.assert_allclose(x["landmarks"][k], y["landmarks"][k], atol=1e-5)
