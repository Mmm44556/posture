"""File-backed frame ring for an external reader (D-19, M4): Python writes, Unity reads.

Why a file and not ``multiprocessing.SharedMemory``: on macOS that is POSIX ``shm_open``, and
.NET's ``MemoryMappedFile`` cannot open a named mapping on non-Windows platforms, so both sides
map the same regular file instead (``np.memmap`` / ``MemoryMappedFile.CreateFromFile``).
(The old Python-to-Python ``arm.core.shm.FrameRing`` was retired with ``arm.tryon``, D-27.)

Layout (little-endian). File header, ``HEADER_BYTES``:

    0  magic   8s  b"ARMRING\\0"        28 header_bytes u32
    8  version u32 (1)                  32 slot_bytes   u64  stride between slots
    12 slots   u32                      40 frame_bytes  u64  width * height * 4
    16 width   u32                      48 latest_seq   i64  informational
    20 height  u32                      56 latest_slot  u32
    24 channels u32 (4, RGBA)           60 writer_pid   u32
                                        64 label_w      u32  0 = no label plane (D-26)
                                        68 label_h      u32

Slot ``i`` starts at ``HEADER_BYTES + i * slot_bytes``: a 64-byte slot header

    0 gen u64   even = stable, odd = being written      16 t     f64 seconds
    8 seq i64   source frame id (= pose packet seq)     24 flags u32 (FLAG_MASK: alpha = mask)

then ``frame_bytes`` of RGBA pixels, row 0 = top of the image, never mirrored. Alpha is 255
unless FLAG_MASK is set, in which case it carries the occluder mask (M5) of the same frame.
If the header has a label size, the pixels are followed by ``label_w * label_h * 2`` bytes of
labels at the segmentation's work resolution (same orientation): channel 0 = person
probability, 1 = clothes probability, x255; FLAG_LABELS says the slot's labels are valid
(D-26: the front end hides the person's real clothes where they stick out of the garment).
Readers that ignore the label fields still work: they only use ``slot_bytes`` as the stride.

Sync: per-slot generation counter (seqlock). The writer makes ``gen`` odd, writes, makes it
even; a reader copies a slot only if ``gen`` is even and unchanged across the copy. The writer
cycles slots, so it returns to the slot a reader is copying only ``slots - 1`` frames later;
the counter catches that rare lap. (D-15 uses locks because its lossless mode makes the writer
wait for the reader; this ring is latest-only, so no waiting is needed.)
"""

from __future__ import annotations

import os
import struct
import tempfile
from pathlib import Path

import cv2
import numpy as np

MAGIC = b"ARMRING\0"
VERSION = 1
HEADER_BYTES = 256
SLOT_HEADER_BYTES = 64
CHANNELS = 4
FLAG_MASK = 1
FLAG_LABELS = 2
LABEL_CHANNELS = 2
_PAGE = 4096
_HDR = struct.Struct("<8sIIIIIIQQqII")  # up to writer_pid (offset 64)
MAC_RING_PATH = "/tmp/armirror.ring"


def ring_path_for(
    system: str, local_app_data: str | None = None, temp_dir: str | None = None
) -> str:
    """Default ring file. macOS keeps ``/tmp/armirror.ring`` (D-19, mode 0600).

    Windows has no ``/tmp``. The file is ``%LOCALAPPDATA%\\armirror\\armirror.ring``, the same
    folder .NET's ``SpecialFolder.LocalApplicationData`` returns, so the tracker and Unity open
    one path (D-29). ``local_app_data`` falls back to ``temp_dir``.
    """
    if system != "nt":
        return MAC_RING_PATH
    base = (local_app_data or temp_dir or ".").rstrip("\\/") or "."
    return base + "\\armirror\\armirror.ring"


def default_ring_path() -> str:
    """Ring path for this process. Unity resolves the same way (``RingPaths``)."""
    return ring_path_for(os.name, os.environ.get("LOCALAPPDATA"), tempfile.gettempdir())


DEFAULT_PATH = default_ring_path()


def slot_bytes(width: int, height: int, labels: tuple[int, int] | None = None) -> int:
    raw = SLOT_HEADER_BYTES + width * height * CHANNELS
    if labels:
        raw += labels[0] * labels[1] * LABEL_CHANNELS
    return (raw + _PAGE - 1) // _PAGE * _PAGE


def file_bytes(width: int, height: int, slots: int, labels: tuple[int, int] | None = None) -> int:
    return HEADER_BYTES + slots * slot_bytes(width, height, labels)


class FrameMmapWriter:
    """Writer side. Creates (or resizes) the file; ``write`` publishes one frame."""

    def __init__(self, path: str | Path, width: int, height: int, slots: int = 4,
                 labels: tuple[int, int] | None = None):  # fmt: skip
        """``labels``: (width, height) of the optional label plane (D-26)."""
        if slots < 2:
            raise ValueError("need at least 2 slots")
        self.path = Path(path)
        self.width, self.height, self.slots = width, height, slots
        self.labels = labels
        self.slot_bytes = slot_bytes(width, height, labels)
        size = file_bytes(width, height, slots, labels)
        self.path.parent.mkdir(parents=True, exist_ok=True)  # Windows has no /tmp (D-29)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)  # local only (D-09)
        try:
            if os.fstat(fd).st_size != size:
                os.ftruncate(fd, size)
        finally:
            os.close(fd)
        self.mm = np.memmap(self.path, dtype=np.uint8, mode="r+", shape=(size,))
        self._u64 = lambda off: self.mm[off : off + 8].view("<u8")  # noqa: E731
        for i in range(slots):  # invalidate stale slots before announcing the new layout
            base = self._slot(i)
            self._u64(base)[0] = 0
            self.mm[base + 8 : base + 16].view("<i8")[0] = -1
        hdr = _HDR.pack(MAGIC, VERSION, slots, width, height, CHANNELS, HEADER_BYTES,
                        self.slot_bytes, width * height * CHANNELS, -1, 0, os.getpid())  # fmt: skip
        self.mm[: len(hdr)] = np.frombuffer(hdr, np.uint8)
        lw, lh = labels or (0, 0)
        self.mm[64:72] = np.frombuffer(struct.pack("<II", lw, lh), np.uint8)
        self.mm.flush()
        self._next = 0
        self._gen = [0] * slots

    def _slot(self, i: int) -> int:
        return HEADER_BYTES + i * self.slot_bytes

    def pixels(self, i: int) -> np.ndarray:
        """(H, W, 4) uint8 view of slot ``i``."""
        base = self._slot(i) + SLOT_HEADER_BYTES
        n = self.width * self.height * CHANNELS
        return self.mm[base : base + n].reshape(self.height, self.width, CHANNELS)

    def label_view(self, i: int) -> np.ndarray:
        """(label_h, label_w, 2) uint8 view of slot ``i``'s label plane."""
        lw, lh = self.labels
        base = self._slot(i) + SLOT_HEADER_BYTES + self.width * self.height * CHANNELS
        return self.mm[base : base + lw * lh * LABEL_CHANNELS].reshape(lh, lw, LABEL_CHANNELS)

    def write(self, seq: int, timestamp_ms: float, rgb: np.ndarray,
              mask: np.ndarray | None = None, labels: np.ndarray | None = None) -> int:  # fmt: skip
        """Publish an unmirrored (H,W,3) uint8 RGB frame; ``mask`` (H,W) uint8 goes to alpha,
        ``labels`` (label_h, label_w, 2) uint8 to the label plane. Returns the slot index."""
        if rgb.shape != (self.height, self.width, 3):
            raise ValueError(f"frame {rgb.shape} != ring {(self.height, self.width, 3)}")
        i = self._next
        base = self._slot(i)
        gen = self._u64(base)
        g = self._gen[i] + 1  # odd: being written
        gen[0] = g
        px = self.pixels(i)  # one interleaving pass instead of strided numpy writes (T-105)
        if mask is None:
            cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2RGBA, dst=px)
        else:
            cv2.mixChannels([np.ascontiguousarray(rgb), np.ascontiguousarray(mask)], [px],
                            [0, 0, 1, 1, 2, 2, 3, 3])  # fmt: skip
        self.mm[base + 8 : base + 16].view("<i8")[0] = seq
        self.mm[base + 16 : base + 24].view("<f8")[0] = timestamp_ms / 1000.0
        flags = 0 if mask is None else FLAG_MASK
        if labels is not None:
            if self.labels is None or labels.shape != (self.labels[1], self.labels[0], 2):
                raise ValueError(f"labels {labels.shape} do not match the ring's {self.labels}")
            self.label_view(i)[:] = labels
            flags |= FLAG_LABELS
        self.mm[base + 24 : base + 28].view("<u4")[0] = flags
        gen[0] = g + 1  # even: stable
        self._gen[i] = g + 1
        self.mm[48:56].view("<i8")[0] = seq
        self.mm[56:60].view("<u4")[0] = i
        self._next = (i + 1) % self.slots
        return i

    def close(self) -> None:
        self.mm.flush()
        del self.mm


class FrameMmapReader:
    """Reader side in Python (tests and tools; Unity has its own C# reader)."""

    def __init__(self, path: str | Path):
        self.mm = np.memmap(path, dtype=np.uint8, mode="r")
        hdr = _HDR.unpack(bytes(self.mm[: _HDR.size]))
        magic, version, self.slots, self.width, self.height, channels, header_bytes = hdr[:7]
        self.slot_bytes, self.frame_bytes = hdr[7], hdr[8]
        if magic != MAGIC or version != VERSION or channels != CHANNELS:
            raise ValueError(f"not an armirror ring v{VERSION}: {magic!r} v{version}")
        if header_bytes != HEADER_BYTES:
            raise ValueError("unexpected header size")
        self.label_w, self.label_h = struct.unpack("<II", bytes(self.mm[64:72]))

    def _slot_meta(self, i: int) -> tuple[int, int, float, int]:
        base = HEADER_BYTES + i * self.slot_bytes
        gen, seq, t, flags = struct.unpack("<Qqdi", bytes(self.mm[base : base + 28]))
        return gen, seq, t, flags

    def read(self, seq: int | None = None, labels: bool = False):
        """Newest stable frame (or the one with ``seq``) -> (seq, t seconds, (H,W,4) copy,
        flags), None if none is available. ``labels=True`` appends the label plane copy
        ((label_h, label_w, 2), or None when the slot has none)."""
        order = sorted(range(self.slots), key=lambda i: self._slot_meta(i)[1], reverse=True)
        for i in order:
            g1, s, t, flags = self._slot_meta(i)
            if s < 0 or g1 % 2 or (seq is not None and s != seq):
                continue
            base = HEADER_BYTES + i * self.slot_bytes + SLOT_HEADER_BYTES
            px = np.array(self.mm[base : base + self.frame_bytes])
            lab = None
            if labels and flags & FLAG_LABELS and self.label_w:
                n = self.label_w * self.label_h * LABEL_CHANNELS
                lab = np.array(self.mm[base + self.frame_bytes : base + self.frame_bytes + n])
                lab = lab.reshape(self.label_h, self.label_w, LABEL_CHANNELS)
            if self._slot_meta(i)[0] != g1:
                continue  # overwritten during the copy
            out = s, t, px.reshape(self.height, self.width, CHANNELS), flags
            return (*out, lab) if labels else out
        return None
