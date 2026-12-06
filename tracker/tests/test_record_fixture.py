"""T-36 (tool part): record_fixture re-extracts landmarks from a video source headlessly."""

import json
import subprocess
import sys

import cv2
import pytest

from tests.conftest import ROOT

needs_model = pytest.mark.skipif(
    not (ROOT / "models/pose_landmarker_full.task").is_file(), reason="models/ not downloaded"
)


@needs_model
def test_record_from_video(tmp_path):
    img = cv2.imread(str(ROOT / "fixtures/rendered/rest.jpg"))
    clip = tmp_path / "in.mp4"
    w = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 10, img.shape[1::-1])
    for _ in range(5):
        w.write(img)
    w.release()
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools/record_fixture.py"), "--name", "t", "--source",
         str(clip), "--seconds", "0", "--out", str(tmp_path / "out"), "--model", "full",
         "--models-dir", str(ROOT / "models"), "--fps", "10"],
        capture_output=True, text=True,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr[-2000:]
    doc = json.loads((tmp_path / "out/t.landmarks.json").read_text())
    assert doc["summary"] == {**doc["summary"], "frames": 5, "detected": 5}
    assert [f["timestamp_ms"] for f in doc["frames"]] == [0.0, 100.0, 200.0, 300.0, 400.0]
    assert len(doc["frames"][0]["subject"]["world"]) == 33
    cap = cv2.VideoCapture(str(tmp_path / "out/t.mp4"))
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 5


def test_record_reports_missing_camera_cleanly(tmp_path):
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools/record_fixture.py"), "--name", "t", "--source",
         str(tmp_path / "missing.mp4"), "--out", str(tmp_path)],
        capture_output=True, text=True,
    )  # fmt: skip
    assert r.returncode == 1 and "record failed" in r.stderr
