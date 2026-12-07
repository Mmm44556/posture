"""M4 (D-19): file-backed frame ring for Unity."""

import os
import stat
import subprocess
import sys
import tempfile

import numpy as np
import pytest

from arm.config import BridgeConfig
from arm.core.frame_mmap import (
    FLAG_LABELS,
    FLAG_MASK,
    HEADER_BYTES,
    MAC_RING_PATH,
    SLOT_HEADER_BYTES,
    FrameMmapReader,
    FrameMmapWriter,
    default_ring_path,
    file_bytes,
    ring_path_for,
)
from arm.core.segment import occluder_alpha

W, H = 16, 8


def _frame(k: int) -> np.ndarray:
    rng = np.random.default_rng(k)
    return rng.integers(0, 256, (H, W, 3), dtype=np.uint8)


def test_roundtrip_newest_and_by_seq(tmp_path):
    p = tmp_path / "ring"
    w = FrameMmapWriter(p, W, H, slots=3)
    r = FrameMmapReader(p)
    assert r.read() is None  # nothing published yet
    for s in range(3):
        w.write(10 + s, (10 + s) * 33.3, _frame(s))
    seq, t, px, flags = r.read()
    assert seq == 12 and t == pytest.approx(12 * 0.0333) and flags == 0
    np.testing.assert_array_equal(px[..., :3], _frame(2))
    assert np.all(px[..., 3] == 255)
    seq, _, px, _ = r.read(seq=11)
    assert seq == 11
    np.testing.assert_array_equal(px[..., :3], _frame(1))
    assert r.read(seq=99) is None


def test_ring_wraps_and_drops_oldest(tmp_path):
    w = FrameMmapWriter(tmp_path / "ring", W, H, slots=3)
    for s in range(5):
        w.write(s, s * 33.3, _frame(s))
    r = FrameMmapReader(tmp_path / "ring")
    assert r.read(seq=1) is None and r.read(seq=2) is not None
    assert r.read()[0] == 4


def test_mask_goes_to_alpha(tmp_path):
    w = FrameMmapWriter(tmp_path / "ring", W, H)
    mask = np.zeros((H, W), np.uint8)
    mask[2:5, 3:9] = 200
    w.write(0, 0.0, _frame(0), mask)
    _, _, px, flags = FrameMmapReader(tmp_path / "ring").read()
    assert flags == FLAG_MASK
    np.testing.assert_array_equal(px[..., 3], mask)


def test_slot_being_written_is_skipped(tmp_path):
    w = FrameMmapWriter(tmp_path / "ring", W, H, slots=2)
    w.write(0, 0.0, _frame(0))
    w.write(1, 33.3, _frame(1))
    base = HEADER_BYTES + 1 * w.slot_bytes  # slot of seq 1
    w.mm[base : base + 8].view("<u8")[0] += 1  # odd generation: write in progress
    assert FrameMmapReader(tmp_path / "ring").read()[0] == 0


def test_layout_offsets(tmp_path):
    p = tmp_path / "ring"
    w = FrameMmapWriter(p, W, H, slots=2)
    w.write(7, 1000.0, _frame(0))
    raw = p.read_bytes()
    assert len(raw) == file_bytes(W, H, 2) and raw[:8] == b"ARMRING\0"
    assert w.slot_bytes % 4096 == 0
    px0 = HEADER_BYTES + SLOT_HEADER_BYTES
    assert raw[px0 : px0 + 3] == _frame(0)[0, 0].tobytes()  # row 0 = top-left, RGB order
    assert int.from_bytes(raw[48:56], "little", signed=True) == 7


def test_reopen_with_other_size_and_private_permissions(tmp_path):
    p = tmp_path / "ring"
    FrameMmapWriter(p, W, H, slots=2).write(5, 0.0, _frame(0))
    w = FrameMmapWriter(p, 2 * W, H, slots=3)  # resized; stale slots invalidated
    assert os.path.getsize(p) == file_bytes(2 * W, H, 3)
    assert FrameMmapReader(p).read() is None
    w.write(0, 0.0, np.zeros((H, 2 * W, 3), np.uint8))
    assert FrameMmapReader(p).width == 2 * W
    if os.name != "nt":  # Windows os.open ignores the Unix mode (D-29)
        assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    with pytest.raises(ValueError):
        w.write(1, 0.0, _frame(0))  # wrong size


def test_reader_in_another_process(tmp_path):
    p = tmp_path / "ring"
    w = FrameMmapWriter(p, W, H)
    w.write(42, 1400.0, _frame(3))
    code = (
        "import sys; from arm.core.frame_mmap import FrameMmapReader;"
        "s, t, px, f = FrameMmapReader(sys.argv[1]).read();"
        "print(s, round(t, 3), int(px[..., :3].astype(int).sum()))"
    )
    out = subprocess.run([sys.executable, "-c", code, str(p)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["42", "1.4", str(int(_frame(3).astype(int).sum()))]


def test_occluder_alpha_feathers_and_quantises():
    m = np.zeros((40, 40), np.float32)
    m[10:30, 10:30] = 1.0
    hard = occluder_alpha(m, feather_px=0)
    assert hard.dtype == np.uint8 and hard[20, 20] == 255 and hard[0, 0] == 0
    soft = occluder_alpha(m, feather_px=4)
    assert soft[20, 20] == 255 and soft[0, 0] == 0
    assert 0 < soft[20, 9] < 255  # feathered edge
    assert occluder_alpha(np.full((4, 4), 1.7, np.float32), 0).max() == 255  # clipped


def test_label_plane_roundtrip_and_flag(tmp_path):
    """D-26: an optional (label_h, label_w, 2) plane after the pixels; the stride grows and the
    slot flag says whether this frame has labels."""
    path = tmp_path / "ring"
    w = FrameMmapWriter(path, 16, 8, 3, labels=(5, 3))
    assert w.slot_bytes >= 64 + 16 * 8 * 4 + 5 * 3 * 2
    lab = np.arange(5 * 3 * 2, dtype=np.uint8).reshape(3, 5, 2)
    rgb = np.full((8, 16, 3), 7, np.uint8)
    w.write(1, 10.0, rgb, np.full((8, 16), 9, np.uint8), lab)
    w.write(2, 20.0, rgb)
    r = FrameMmapReader(path)
    assert (r.label_w, r.label_h) == (5, 3)
    seq, _, px, flags, got = r.read(seq=1, labels=True)
    assert flags == FLAG_MASK | FLAG_LABELS
    np.testing.assert_array_equal(got, lab)
    assert (px[..., :3] == 7).all() and (px[..., 3] == 9).all()
    assert r.read(seq=2, labels=True)[4] is None and r.read(seq=2)[3] == 0
    with pytest.raises(ValueError):
        w.write(3, 30.0, rgb, None, np.zeros((2, 2, 2), np.uint8))
    plain = FrameMmapWriter(tmp_path / "plain", 16, 8, 3)  # no plane: header says 0 x 0
    assert (FrameMmapReader(tmp_path / "plain").label_w, plain.labels) == (0, None)


def _old_occluder_alpha(mask, feather_px=4.0):
    """The numpy version before T-105 (reference)."""
    import cv2

    a = np.clip(mask, 0.0, 1.0)
    sigma = feather_px / 2
    k = int(2 * np.ceil(3 * sigma) + 1)
    a = cv2.GaussianBlur(a, (k, k), sigma, borderType=cv2.BORDER_REPLICATE)
    return (a * 255.0 + 0.5).astype(np.uint8)


@pytest.mark.parametrize("scale", [1.0, 1.7])  # 1.7: values above 1 are clipped first
def test_occluder_alpha_matches_the_numpy_reference(scale):
    rng = np.random.default_rng(3)
    m = (rng.random((96, 64)) * scale).astype(np.float32)
    m[rng.random(m.shape) < 0.5] = 0.0
    m[0, 0] = -0.2  # negative input is clipped too
    got = occluder_alpha(m).astype(int)
    assert np.abs(got - _old_occluder_alpha(m)).max() <= 1  # rounding of exact halves only
    assert occluder_alpha(m, 0.0).max() == 255 and occluder_alpha(m, 0.0)[0, 0] == 0


@pytest.mark.parametrize("with_mask", [False, True])
def test_ring_pixels_match_the_strided_reference(tmp_path, with_mask):
    """T-105: the single-pass interleave writes exactly what px[..., :3] = rgb; px[..., 3] = a
    did, also for a non-contiguous RGB view (BGR reversed)."""
    rng = np.random.default_rng(4)
    bgr = rng.integers(0, 256, (6, 10, 3), np.uint8)
    rgb = bgr[..., ::-1]  # a view with negative stride
    mask = rng.integers(0, 256, (6, 10), np.uint8) if with_mask else None
    w = FrameMmapWriter(tmp_path / "r.ring", 10, 6, 2)
    try:
        w.write(7, 1.0, rgb, mask)
        _, _, px, flags = FrameMmapReader(tmp_path / "r.ring").read()
    finally:
        w.close()
    want = np.empty((6, 10, 4), np.uint8)
    want[..., :3] = rgb
    want[..., 3] = 255 if mask is None else mask
    np.testing.assert_array_equal(px, want)
    assert flags == (FLAG_MASK if with_mask else 0)


def test_writer_creates_missing_parent(tmp_path):
    p = tmp_path / "nested" / "armirror.ring"
    w = FrameMmapWriter(p, W, H, slots=2)
    try:
        w.write(1, 0.0, _frame(0))
        assert FrameMmapReader(p).read()[0] == 1
    finally:
        w.close()


def test_ring_path_keeps_tmp_except_on_windows():
    assert ring_path_for("posix") == MAC_RING_PATH
    assert ring_path_for("nt", r"C:\Users\a\AppData\Local", r"C:\Temp") == (
        r"C:\Users\a\AppData\Local\armirror\armirror.ring"
    )
    assert ring_path_for("nt", "", r"C:\Temp") == r"C:\Temp\armirror\armirror.ring"
    assert ring_path_for("nt", None, None) == r".\armirror\armirror.ring"
    assert default_ring_path() == ring_path_for(
        os.name, os.environ.get("LOCALAPPDATA"), tempfile.gettempdir()
    )
    assert BridgeConfig().ring_path == default_ring_path()
    if os.name != "nt":
        assert default_ring_path() == MAC_RING_PATH
