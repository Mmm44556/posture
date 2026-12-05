"""T-30: frame sources, intrinsics, chessboard calibration (all synthetic, headless)."""

import subprocess
import sys

import cv2
import numpy as np
import pytest

from arm.core.calibration import board_points, calibrate
from arm.core.capture import (
    CameraIntrinsics,
    CameraUnavailableError,
    ImageSequenceSource,
    VideoSource,
    WebcamSource,
    open_source,
)
from tests.conftest import ROOT

W, H, FPS, N = 64, 48, 10, 25


def _frame(i: int) -> np.ndarray:
    """BGR frame whose colour encodes i (robust to lossy codecs)."""
    img = np.zeros((H, W, 3), np.uint8)
    img[:, :, 2] = 8 * i  # red channel in RGB
    img[:, : W // 2, 0] = 200  # blue on the left half: catches RGB/BGR and mirroring bugs
    return img


@pytest.fixture(params=[(".mp4", "mp4v"), (".avi", "MJPG")])
def video(tmp_path, request):
    ext, cc = request.param
    path = tmp_path / f"clip{ext}"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*cc), FPS, (W, H))
    for i in range(N):
        w.write(_frame(i))
    w.release()
    return path


def test_video_frames_and_timestamps(video):
    with VideoSource(video) as src:
        frames = list(src)
        assert (src.width, src.height) == (W, H)
    assert [f[0] for f in frames] == list(range(N))
    np.testing.assert_allclose([f[1] for f in frames], np.arange(N) * 1000 / FPS, atol=1e-6)
    for i, _, rgb in frames:
        assert rgb.shape == (H, W, 3) and rgb.dtype == np.uint8
        assert abs(int(rgb[H // 2, W - 4, 0]) - 8 * i) <= 6  # red = i
        assert rgb[H // 2, 4, 2] > 150 and rgb[H // 2, W - 4, 2] < 50  # blue left, not mirrored


def test_video_loop_continues_ids_and_time(video):
    with VideoSource(video, loop=True) as src:
        frames = [src.read() for _ in range(2 * N + 3)]
    assert [f[0] for f in frames] == list(range(2 * N + 3))
    np.testing.assert_allclose([f[1] for f in frames], np.arange(2 * N + 3) * 100.0, atol=1e-6)


def test_video_realtime_paces(video):
    import time

    with VideoSource(video, realtime=True) as src:
        t = time.monotonic()
        for _ in range(4):
            src.read()
        assert time.monotonic() - t >= 0.29  # 4 frames at 10 fps span 300 ms


def test_video_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        VideoSource(tmp_path / "missing.mp4")
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(RuntimeError):
        VideoSource(bad)


def test_image_sequence(tmp_path):
    for i in range(5):
        cv2.imwrite(str(tmp_path / f"f{i:03d}.png"), _frame(i))
    (tmp_path / "notes.txt").write_text("ignored")
    with ImageSequenceSource(tmp_path, fps=20) as src:
        frames = list(src)
    assert [f[0] for f in frames] == list(range(5))
    assert [f[1] for f in frames] == [0.0, 50.0, 100.0, 150.0, 200.0]
    assert frames[3][2][0, -1, 0] == 24  # lossless: exact red value, RGB order
    with pytest.raises(FileNotFoundError):
        ImageSequenceSource(tmp_path / "empty_or_missing")


class _ClosedCapture:
    def isOpened(self):  # noqa: N802 - OpenCV API
        return False


class _FakeCamera:
    def __init__(self, frames: int):
        self.left = frames
        self.props = {}

    def isOpened(self):  # noqa: N802
        return True

    def set(self, k, v):
        self.props[k] = v

    def get(self, k):
        return self.props.get(k, 0)

    def read(self):
        if self.left == 0:
            return False, None
        self.left -= 1
        return True, _frame(1)

    def release(self):
        pass


def test_webcam_unavailable_reports_clearly():
    with pytest.raises(CameraUnavailableError, match="--source"):
        WebcamSource(0, capture_factory=lambda i: _ClosedCapture())

    def boom(i):
        raise OSError("device busy")

    with pytest.raises(CameraUnavailableError, match="device busy"):
        WebcamSource(3, capture_factory=boom)


def test_webcam_reads_until_failure():
    with WebcamSource(0, 640, 480, capture_factory=lambda i: _FakeCamera(3)) as cam:
        frames = list(cam)
    assert [f[0] for f in frames] == [0, 1, 2]
    ts = [f[1] for f in frames]
    assert ts[0] == 0.0 and ts == sorted(ts)
    assert (cam.width, cam.height) == (640, 480)


def test_open_source_dispatch(tmp_path, video):
    cv2.imwrite(str(tmp_path / "a.png"), _frame(0))
    assert isinstance(open_source(tmp_path), ImageSequenceSource)
    assert isinstance(open_source(video), VideoSource)


def test_intrinsics_from_hfov_and_io(tmp_path):
    k = CameraIntrinsics.from_hfov(1920, 1080, 60.0)
    assert k.fx == pytest.approx(960 / np.tan(np.radians(30)))
    assert (k.cx, k.cy) == (960, 540)
    assert k.hfov_deg == pytest.approx(60.0)
    s = k.scaled(960, 540)
    assert s.fx == pytest.approx(k.fx / 2) and s.hfov_deg == pytest.approx(60.0)
    k.save(tmp_path / "cam.json", rms_px=0.1)
    assert CameraIntrinsics.load(tmp_path / "cam.json") == k


def _render_board(K, rvec, tvec, pattern, square, size):
    """Synthetic photo of a chessboard (white margin) seen by pinhole camera K."""
    cols, rows = pattern
    px = 40  # texture pixels per square
    nx, ny = cols + 1, rows + 1
    tex = np.kron((np.indices((ny, nx)).sum(0) % 2) * 255, np.ones((px, px))).astype(np.uint8)
    tex = cv2.copyMakeBorder(tex, px, px, px, px, cv2.BORDER_CONSTANT, value=255)
    # texture pixel (u,v) -> board metres: inner corner (0,0) is at texture (2px, 2px)
    s = square / px
    A = np.array([[s, 0, -2 * px * s], [0, s, -2 * px * s], [0, 0, 1]])
    R, _ = cv2.Rodrigues(rvec)
    Hm = K @ np.column_stack([R[:, 0], R[:, 1], tvec]) @ A
    img = cv2.warpPerspective(tex, Hm, size, flags=cv2.INTER_AREA, borderValue=128)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)


def test_calibration_recovers_known_camera():
    size, pattern, square = (960, 720), (9, 6), 0.025
    true = CameraIntrinsics(820.0, 815.0, 470.0, 365.0, *size)
    rng = np.random.default_rng(1)
    centre = board_points(pattern, square).mean(axis=0)
    imgs = []
    for _ in range(12):
        rvec = rng.uniform(-0.45, 0.45, 3) + [np.pi, 0, 0]
        R, _ = cv2.Rodrigues(rvec)
        t = np.array([rng.uniform(-0.04, 0.04), rng.uniform(-0.03, 0.03), rng.uniform(0.4, 0.6)])
        imgs.append(_render_board(true.K, rvec, t - R @ centre, pattern, square, size))
    est, rms, views = calibrate(imgs, pattern, square)
    assert views >= 10
    assert rms < 0.5
    assert est.fx == pytest.approx(true.fx, rel=0.02)
    assert est.fy == pytest.approx(true.fy, rel=0.02)
    assert est.cx == pytest.approx(true.cx, abs=10)
    assert est.cy == pytest.approx(true.cy, abs=10)


def test_calibrate_tool_fails_cleanly(tmp_path):
    for i in range(3):
        cv2.imwrite(str(tmp_path / f"{i}.png"), _frame(i))
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools/calibrate_camera.py"), "--source", str(tmp_path),
         "--out", str(tmp_path / "c.json")],
        capture_output=True, text=True,
    )  # fmt: skip
    assert r.returncode == 1 and "chessboard found in 0 images" in r.stderr
