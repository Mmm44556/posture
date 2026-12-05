"""Dwell-to-confirm gesture menu (SPEC 4.14).

Garment tiles sit at both sides of the (mirrored) display. A hand that stays on a tile for
``dwell_ms`` triggers it exactly once; it must leave the tile before it can trigger again.
Passing through a tile does not trigger. Hands only count while the person faces the camera
(shoulder line within ~60 degrees of the image plane, the right way round), so turning
around or sideways never selects anything.

Coordinates: tiles are in normalised DISPLAY coordinates (x right, y down, after the mirror);
landmarks are unmirrored camera coordinates and are mirrored here when ``mirror``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from arm.core.landmarks import IDX, Landmarks

HANDS = (("left_wrist", "left_index"), ("right_wrist", "right_index"))


@dataclass(frozen=True)
class Tile:
    id: str
    x0: float
    y0: float
    x1: float
    y1: float

    def contains(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1


def column_tiles(
    ids: Sequence[str],
    side: str,
    width: float = 0.13,
    height: float = 0.11,
    gap: float = 0.02,
    top: float = 0.12,
    margin: float = 0.02,
) -> list[Tile]:
    """Stack tiles down the left or right edge of the display."""
    x0 = margin if side == "left" else 1.0 - margin - width
    return [Tile(g, x0, top + i * (height + gap), x0 + width, top + i * (height + gap) + height)
            for i, g in enumerate(ids)]  # fmt: skip


def facing_camera(lm: Landmarks, min_vis: float = 0.5, max_yaw_deg: float = 60.0) -> bool:
    """Front towards the camera, turned at most ``max_yaw_deg``: from the world landmarks
    (aspect-independent), the shoulder line points to +x (person's left on the image
    right) and its horizontal angle to the image plane is small."""
    ls, rs = IDX["left_shoulder"], IDX["right_shoulder"]
    if min(lm.visibility[ls], lm.visibility[rs], lm.visibility[IDX["nose"]]) < min_vis:
        return False
    d = lm.world[ls] - lm.world[rs]
    horiz = float(np.hypot(d[0], d[2]))
    return bool(horiz > 1e-6 and d[0] / horiz >= np.cos(np.radians(max_yaw_deg)))


def hand_points(lm: Landmarks, mirror: bool = True, min_vis: float = 0.5) -> list[np.ndarray]:
    """Visible hand centres (midpoint wrist / index knuckle) in display coordinates."""
    out = []
    for wrist, index in HANDS:
        a, b = IDX[wrist], IDX[index]
        if min(lm.visibility[a], lm.visibility[b]) < min_vis:
            continue
        p = (lm.image[a, :2] + lm.image[b, :2]) / 2
        out.append(np.array([1.0 - p[0], p[1]]) if mirror else p.copy())
    return out


class DwellSelector:
    """``update(landmarks, t_ms) -> tile id | None``; ``progress[tile_id]`` in [0,1] for HUD."""

    def __init__(self, tiles: Sequence[Tile], dwell_ms: float = 1000.0, grace_ms: float = 150.0,
                 mirror: bool = True):  # fmt: skip
        self.tiles = list(tiles)
        self.dwell_ms, self.grace_ms, self.mirror = dwell_ms, grace_ms, mirror
        self.reset()

    def reset(self) -> None:
        self._tile: str | None = None  # tile being dwelt on
        self._start = 0.0
        self._last_seen = 0.0
        self._fired = False
        self.progress: dict[str, float] = {}

    def set_tiles(self, tiles: Sequence[Tile]) -> None:
        self.tiles = list(tiles)
        self.reset()

    def _hit(self, lm: Landmarks) -> str | None:
        hits = [t.id for p in hand_points(lm, self.mirror) for t in self.tiles if t.contains(*p)]
        if self._tile in hits:  # stay with the current tile while any hand is on it
            return self._tile
        return hits[0] if hits else None

    def update(self, lm: Landmarks | None, t_ms: float) -> str | None:
        hit = self._hit(lm) if lm is not None and facing_camera(lm) else None
        if hit is None:
            if self._tile is not None and t_ms - self._last_seen > self.grace_ms:
                self.reset()  # left the tile (short dropouts are tolerated)
            return None
        if hit != self._tile:
            self._tile, self._start, self._fired = hit, t_ms, False
        self._last_seen = t_ms
        frac = min(1.0, (t_ms - self._start) / self.dwell_ms)
        self.progress = {hit: 0.0 if self._fired else frac}
        if not self._fired and frac >= 1.0:
            self._fired = True
            self.progress = {hit: 0.0}
            return hit
        return None
