"""Pose bridge to an external front end (D-19): one JSON datagram per frame over localhost UDP.

Packet (protocol ``v`` = 1), all in glTF conventions (right-handed, Y up, character faces +Z,
left side at +X, metres, quaternions ``[w, x, y, z]``):

- ``seq``: frame sequence number (the source frame id; the same number tags the camera frame
  and segmentation mask later, so the front end can pair them), ``t``: timestamp in seconds.
- ``person``: false when nobody is tracked (then ``rot`` / ``root_*`` are empty).
- ``names`` (J,) joint names; ``rot`` flat (J*4) local rotations relative to each joint's rest
  pose (node rotation = rest_r * q, ``arm.core.rig``), in ``names`` order.
- ``root_p`` (3,) / ``root_q`` (4,): model -> renderer camera space transform
  (``Placement.matrix_gl``: camera at the origin looking along -Z, Y up, X right).
- ``cam``: ``[width, height, fx, fy, cx, cy]`` pixels, unmirrored camera intrinsics.
- ``light`` (optional, D-23): ``[r, g, b, intensity]`` ambient light estimated from the frame
  (``core.lighting``): linear colour with max channel 1, intensity relative to ``ref_luma``.
  Empty when not estimated; readers that predate it ignore it (same protocol version).
- ``hands`` / ``facing`` / ``hint`` (optional, D-24, for the front end's gesture menu and
  standing guidance): visible hand centres flat ``[x, y, ...]`` (0-2 hands, normalised
  UNMIRRORED image coordinates, y down; the front end mirrors them with its display),
  whether the person faces the camera (hands only count then), and a standing-guidance code
  for the UNMIRRORED view (``""`` = fine; a mirrored display swaps ``move_left`` and
  ``move_right``).
- ``lm2d`` (optional, D-25): the raw 2D landmarks for the front end's tracking overlay, flat
  ``[x, y, visibility] * 33`` (MediaPipe order, normalised UNMIRRORED image coordinates).
- ``fit`` / ``girth`` (optional, D-26, ``arm.core.bodyfit``): the person's segment lengths
  (``bodyfit.SEGMENTS``, metres at the rig's scale; empty until estimated) and silhouette
  widths (``bodyfit.WIDTHS``, metres, 0 = not measured yet; empty = none), for fitting the
  front end's character to the person.

The front end (Unity + glTFast) converts once on receipt; glTFast imports glTF by negating X,
so a point ``(x, y, z)`` becomes ``(-x, y, z)`` and a rotation ``[w, x, y, z]`` becomes Unity's
``new Quaternion(x, -y, -z, w)``. ``to_unity_pos`` / ``to_unity_quat`` are the Python reference
of that conversion (mirrors ``PoseConvert.cs`` in ``packages/com.armirror.tracking``), used by
the round-trip tests.
Flat arrays (no nested objects or dicts) keep the packet parseable by Unity's ``JsonUtility``.
"""

from __future__ import annotations

import json
import socket
from dataclasses import dataclass, field

import numpy as np

from arm.core import quat

PROTOCOL_VERSION = 1
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 50555
MAX_DATAGRAM = 8192  # bytes; a full 22-joint packet is ~1.6 kB
_DECIMALS = 6


@dataclass
class PosePacket:
    """One frame of pose for the front end (see module docstring for units and frames)."""

    seq: int
    t: float
    person: bool
    names: list[str] = field(default_factory=list)
    rot: np.ndarray = field(default_factory=lambda: np.zeros((0, 4)))  # (J,4) [w,x,y,z]
    root_p: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (3,) metres
    root_q: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (4,) [w,x,y,z]
    cam: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (6,) w,h,fx,fy,cx,cy
    light: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (4,) r,g,b,intensity
    hands: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (2H,) unmirrored x,y
    facing: bool = False
    hint: str = ""
    lm2d: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (33*3,) x,y,visibility
    fit: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (7,) segment lengths, m
    girth: np.ndarray = field(default_factory=lambda: np.zeros(0))  # (7,) widths, m (0 = unknown)

    def to_dict(self) -> dict:
        r = lambda a: np.round(np.asarray(a, np.float64).ravel(), _DECIMALS).tolist()  # noqa: E731
        return {
            "v": PROTOCOL_VERSION, "seq": int(self.seq), "t": round(float(self.t), _DECIMALS),
            "person": bool(self.person), "names": list(self.names) if self.person else [],
            "rot": r(self.rot) if self.person else [],
            "root_p": r(self.root_p) if self.person else [],
            "root_q": r(self.root_q) if self.person else [], "cam": r(self.cam),
            "light": r(self.light), "hands": r(self.hands), "facing": bool(self.facing),
            "hint": str(self.hint),
            "lm2d": np.round(np.asarray(self.lm2d, np.float64).ravel(), 4).tolist(),
            "fit": np.round(np.asarray(self.fit, np.float64).ravel(), 4).tolist(),
            "girth": np.round(np.asarray(self.girth, np.float64).ravel(), 4).tolist(),
        }  # fmt: skip

    def encode(self) -> bytes:
        data = json.dumps(self.to_dict(), separators=(",", ":")).encode("utf-8")
        if len(data) > MAX_DATAGRAM:
            raise ValueError(f"pose packet is {len(data)} bytes (max {MAX_DATAGRAM})")
        return data

    @classmethod
    def decode(cls, data: bytes) -> PosePacket:
        d = json.loads(data.decode("utf-8"))
        if d.get("v") != PROTOCOL_VERSION:
            raise ValueError(f"unsupported pose protocol version {d.get('v')!r}")
        names = list(d["names"])
        rot = np.asarray(d["rot"], np.float64).reshape(-1, 4)
        if d["person"] and len(rot) != len(names):
            raise ValueError(f"{len(names)} names but {len(rot)} rotations")
        return cls(int(d["seq"]), float(d["t"]), bool(d["person"]), names, rot,
                   np.asarray(d["root_p"], np.float64), np.asarray(d["root_q"], np.float64),
                   np.asarray(d["cam"], np.float64),
                   np.asarray(d.get("light", []), np.float64),
                   np.asarray(d.get("hands", []), np.float64), bool(d.get("facing", False)),
                   str(d.get("hint", "")), np.asarray(d.get("lm2d", []), np.float64),
                   np.asarray(d.get("fit", []), np.float64),
                   np.asarray(d.get("girth", []), np.float64))  # fmt: skip


def make_packet(seq: int, timestamp_ms: float, names: list[str], rotations: np.ndarray | None,
                root_gl: np.ndarray | None, cam: np.ndarray) -> PosePacket:  # fmt: skip
    """Packet from retarget rotations (J,4) and ``Placement.matrix_gl`` (4,4); either None
    means no person this frame."""
    t = timestamp_ms / 1000.0
    if rotations is None or root_gl is None:
        return PosePacket(seq, t, False, cam=np.asarray(cam, np.float64))
    root_gl = np.asarray(root_gl, np.float64)
    q = quat.canonical(quat.from_matrix(root_gl[:3, :3]))
    return PosePacket(seq, t, True, list(names), np.asarray(rotations, np.float64),
                      root_gl[:3, 3].copy(), q, np.asarray(cam, np.float64))  # fmt: skip


class PoseSender:
    """Fire-and-forget UDP sender. A full socket buffer or an absent receiver drops the
    packet (counted in ``dropped``); the pipeline never blocks on the front end."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        self.addr = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sent = self.dropped = 0

    def send(self, packet: PosePacket) -> bool:
        try:
            self.sock.sendto(packet.encode(), self.addr)
        except (BlockingIOError, ConnectionRefusedError, OSError):
            self.dropped += 1
            return False
        self.sent += 1
        return True

    def close(self) -> None:
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


# ---------------------------------------------------------------- Unity reference conversion


def to_unity_pos(p: np.ndarray) -> np.ndarray:
    """glTF point(s) (...,3) -> Unity (glTFast import): ``(-x, y, z)``."""
    return np.asarray(p, np.float64) * [-1.0, 1.0, 1.0]


def to_unity_quat(q_wxyz: np.ndarray) -> np.ndarray:
    """glTF rotation(s) (...,4) ``[w,x,y,z]`` -> Unity ``Quaternion(x, -y, -z, w)`` as
    ``[x, y, z, w]`` (Unity component order)."""
    q = np.asarray(q_wxyz, np.float64)
    return np.stack([q[..., 1], -q[..., 2], -q[..., 3], q[..., 0]], axis=-1)
