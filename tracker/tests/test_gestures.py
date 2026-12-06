"""T-62: dwell-to-confirm gesture menu driven by synthetic landmark sequences."""

import json
from dataclasses import replace

import numpy as np
import pytest

from arm.core.gestures import facing_camera, hand_points
from arm.core.landmarks import IDX
from arm.core.synthetic import load_fixture_landmarks
from tests.conftest import ROOT

CENTRE = (0.085, 0.355)  # a point near the left edge of the display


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


def test_base_pose_faces_camera_and_hands_mirror(base):
    assert facing_camera(base)
    lm = with_hand(base, CENTRE)
    pts = hand_points(lm, mirror=True)
    assert any(np.allclose(p, CENTRE, atol=1e-6) for p in pts)  # display coordinates
    unmirrored = hand_points(lm, mirror=False)
    assert any(np.allclose(p, (1.0 - CENTRE[0], CENTRE[1]), atol=1e-6) for p in unmirrored)


def test_turned_body_is_not_facing(base):
    assert facing_camera(with_hand(base, CENTRE, yaw_deg=0))
    assert not facing_camera(with_hand(base, CENTRE, yaw_deg=75))
    assert not facing_camera(with_hand(base, CENTRE, yaw_deg=180))  # back to the camera
