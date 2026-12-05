"""T-62: dwell-to-confirm gesture menu driven by synthetic landmark sequences."""

import json
from dataclasses import replace

import numpy as np
import pytest

from arm.core.landmarks import IDX
from arm.core.synthetic import load_fixture_landmarks
from arm.tryon.gestures import DwellSelector, Tile, column_tiles, facing_camera, hand_points
from tests.conftest import ROOT

FPS = 30
TILE = Tile("top_hoodie_grey_01", 0.02, 0.30, 0.15, 0.41)  # left edge of the display
CENTRE = ((TILE.x0 + TILE.x1) / 2, (TILE.y0 + TILE.y1) / 2)
AWAY = (0.5, 0.9)


@pytest.fixture(scope="module")
def base():
    fx = json.loads((ROOT / "fixtures/synthetic/rom_poses.json").read_text())
    return load_fixture_landmarks(fx)[0]  # rest, facing the camera


def with_hand(lm, display_xy, yaw_deg: float = 0.0):
    """The right hand centred at a display point (mirrored), other hand down; optionally the
    body turned by ``yaw_deg`` about the vertical (world landmarks rotated)."""
    im, world = lm.image.copy(), lm.world.copy()
    x = 1.0 - display_xy[0]  # unmirror
    im[IDX["right_wrist"], :2] = [x, display_xy[1] + 0.01]
    im[IDX["right_index"], :2] = [x, display_xy[1] - 0.01]
    if yaw_deg:
        c, s = np.cos(np.radians(yaw_deg)), np.sin(np.radians(yaw_deg))
        world[:, [0, 2]] = world[:, [0, 2]] @ np.array([[c, -s], [s, c]]).T
    return replace(lm, image=im, world=world)


def run(sel, frames, start: int = 0):
    """frames: list of Landmarks|None at 30 fps from frame ``start`` -> [(t_ms, trigger)]."""
    out = []
    for i, lm in enumerate(frames, start):
        hit = sel.update(lm, i * 1000 / FPS)
        if hit is not None:
            out.append((i * 1000 / FPS, hit))
    return out


def test_base_pose_faces_camera_and_hands_mirror(base):
    assert facing_camera(base)
    lm = with_hand(base, CENTRE)
    pts = hand_points(lm, mirror=True)
    assert any(TILE.contains(*p) for p in pts)
    assert not any(TILE.contains(*p) for p in hand_points(lm, mirror=False))


def test_dwell_one_second_triggers_once(base):
    sel = DwellSelector([TILE])
    frames = [with_hand(base, AWAY)] * 5 + [with_hand(base, CENTRE)] * (3 * FPS)
    hits = run(sel, frames)
    assert len(hits) == 1  # once, even though the hand stays 3 s
    t_enter = 5 * 1000 / FPS
    assert hits[0][1] == TILE.id
    assert 1000 <= hits[0][0] - t_enter <= 1000 + 1000 / FPS + 1e-6


def test_progress_rises_then_resets(base):
    sel = DwellSelector([TILE])
    run(sel, [with_hand(base, CENTRE)] * 15)
    assert 0.4 < sel.progress[TILE.id] < 0.6
    run(sel, [with_hand(base, AWAY)] * 10, start=15)
    assert sel.progress == {}


def test_pass_through_does_not_trigger(base):
    """The hand sweeps across the tile (0.3 s inside) and back out."""
    xs = np.linspace(0.0, 0.5, 30)
    sweep = [with_hand(base, (x, CENTRE[1])) for x in xs]
    sel = DwellSelector([TILE])
    assert run(sel, sweep + sweep[::-1] + [with_hand(base, AWAY)] * 30) == []


def test_turned_body_does_not_trigger(base):
    for yaw in (90.0, 180.0, -75.0):
        sel = DwellSelector([TILE])
        assert run(sel, [with_hand(base, CENTRE, yaw)] * (2 * FPS)) == [], yaw
    sel = DwellSelector([TILE])  # slightly turned still counts
    assert len(run(sel, [with_hand(base, CENTRE, 30.0)] * (2 * FPS))) == 1


def test_turning_mid_dwell_resets(base):
    frames = ([with_hand(base, CENTRE)] * 20 + [with_hand(base, CENTRE, 180.0)] * 10
              + [with_hand(base, CENTRE)] * 20)  # fmt: skip
    assert run(DwellSelector([TILE]), frames) == []  # 0.67 s + 0.67 s, never 1 s straight


def test_leave_and_return_triggers_again_and_dropouts_tolerated(base):
    on, off = with_hand(base, CENTRE), with_hand(base, AWAY)
    frames = [on] * 35 + [off] * 10 + [on] * 35
    assert len(run(DwellSelector([TILE]), frames)) == 2
    # a 2-frame tracking dropout (67 ms < grace) does not restart the dwell
    frames = [on] * 20 + [None] * 2 + [on] * 12
    assert len(run(DwellSelector([TILE]), frames)) == 1


def test_column_tiles_layout():
    left = column_tiles(["a", "b", "c"], "left")
    right = column_tiles(["d"], "right")
    assert all(t.x1 < 0.2 for t in left) and right[0].x0 > 0.8
    assert left[0].y1 < left[1].y0 and left[2].y1 <= 1.0
