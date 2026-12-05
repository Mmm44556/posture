"""File-backed frame ring for an external reader (D-19, M4): Python writes, Unity reads.

Why a file and not ``multiprocessing.SharedMemory``: on macOS that is POSIX ``shm_open``, and
.NET's ``MemoryMappedFile`` cannot open a named mapping on non-Windows platforms, so both sides
map the same regular file instead (``np.memmap`` / ``MemoryMappedFile.CreateFromFile``).
``arm.core.shm.FrameRing`` stays the transport between Python processes.

Layout (little-endian). File header, ``HEADER_BYTES``:

    0  magic   8s  b"ARMRING\\0"        28 header_bytes u32
    8  version u32 (1)                  32 slot_bytes   u64  stride between slots
    12 slots   u32                      40 frame_bytes  u64  width * height * 4
    16 width   u32                      48 latest_seq   i64  informational
    20 height  u32                      56 latest_slot  u32
    24 channels u32 (4, RGBA)           60 writer_pid   u32

Slot ``i`` starts at ``HEADER_BYTES + i * slot_bytes``: a 64-byte slot header

    0 gen u64   even = stable, odd = being written      16 t     f64 seconds
    8 seq i64   source frame id (= pose packet seq)     24 flags u32 (FLAG_MASK: alpha = mask)

then ``frame_bytes`` of RGBA pixels, row 0 = top of the image, never mirrored. Alpha is 255
unless FLAG_MASK is set, in which case it carries the occluder mask (M5) of the same frame.

Sync: per-slot generation counter (seqlock). The writer makes ``gen`` odd, writes, makes it
even; a reader copies a slot only if ``gen`` is even and unchanged across the copy. The writer
cycles slots, so it returns to the slot a reader is copying only ``slots - 1`` frames later;
the counter catches that rare lap. (D-15 uses locks because its lossless mode makes the writer
wait for the reader; this ring is latest-only, so no waiting is needed.)
"""

from __future__ import annotations

import os
import struct
from pathlib import Path

import numpy as np

MAGIC = b"ARMRING\0"
VERSION = 1
HEADER_BYTES = 256
SLOT_HEADER_BYTES = 64
CHANNELS = 4
FLAG_MASK = 1
_PAGE = 4096
_HDR = struct.Struct("<8sIIIIIIQQqII")  # up to writer_pid (offset 64)
DEFAULT_PATH = "/tmp/armirror.ring"


def slot_bytes(width: int, height: int) -> int:
    raw = SLOT_HEADER_BYTES + width * height * CHANNELS
    return (raw + _PAGE - 1) // _PAGE * _PAGE


def file_bytes(width: int, height: int, slots: int) -> int:
    return HEADER_BYTES + slots * slot_bytes(width, height)


class FrameMmapWriter:
    """Writer side. Creates (or resizes) the file; ``write`` publishes one frame."""

    def __init__(self, path: str | Path, width: int, height: int, slots: int = 4):
        if slots < 2:
            raise ValueError("need at least 2 slots")
        self.path = Path(path)
        self.width, self.height, self.slots = width, height, slots
        self.slot_bytes = slot_bytes(width, height)
        size = file_bytes(width, height, slots)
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

    def write(self, seq: int, timestamp_ms: float, rgb: np.ndarray,
              mask: np.ndarray | None = None) -> int:  # fmt: skip
        """Publish an unmirrored (H,W,3) uint8 RGB frame; ``mask`` (H,W) uint8 goes to alpha.
        Returns the slot index."""
        if rgb.shape != (self.height, self.width, 3):
            raise ValueError(f"frame {rgb.shape} != ring {(self.height, self.width, 3)}")
        i = self._next
        base = self._slot(i)
        gen = self._u64(base)
        g = self._gen[i] + 1  # odd: being written
        gen[0] = g
        px = self.pixels(i)
        px[..., :3] = rgb
        px[..., 3] = 255 if mask is None else mask
        self.mm[base + 8 : base + 16].view("<i8")[0] = seq
        self.mm[base + 16 : base + 24].view("<f8")[0] = timestamp_ms / 1000.0
        self.mm[base + 24 : base + 28].view("<u4")[0] = 0 if mask is None else FLAG_MASK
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

    def _slot_meta(self, i: int) -> tuple[int, int, float, int]:
        base = HEADER_BYTES + i * self.slot_bytes
        gen, seq, t, flags = struct.unpack("<Qqdi", bytes(self.mm[base : base + 28]))
        return gen, seq, t, flags

    def read(self, seq: int | None = None) -> tuple[int, float, np.ndarray, int] | None:
        """Newest stable frame (or the one with ``seq``) -> (seq, t seconds, (H,W,4) copy,
        flags), None if none is available."""
        order = sorted(range(self.slots), key=lambda i: self._slot_meta(i)[1], reverse=True)
        for i in order:
            g1, s, t, flags = self._slot_meta(i)
            if s < 0 or g1 % 2 or (seq is not None and s != seq):
                continue
            base = HEADER_BYTES + i * self.slot_bytes + SLOT_HEADER_BYTES
            px = np.array(self.mm[base : base + self.frame_bytes])
            if self._slot_meta(i)[0] != g1:
                continue  # overwritten during the copy
            return s, t, px.reshape(self.height, self.width, CHANNELS), flags
        return None
