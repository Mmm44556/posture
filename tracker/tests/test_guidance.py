"""Standing hints sent in the pose packet (D-24)."""

import json
from dataclasses import replace

import numpy as np
import pytest

from arm.core.guidance import MESSAGES, standing_hint
from arm.core.landmarks import IDX
from arm.core.synthetic import load_fixture_landmarks
from tests.conftest import ROOT


@pytest.fixture(scope="module")
def base():
    fx = json.loads((ROOT / "fixtures/synthetic/rom_poses.json").read_text())
    return load_fixture_landmarks(fx)[0]  # rest, facing the camera


def _shift(lm, scale: float = 1.0, dx: float = 0.0):
    """Scale the image landmarks about their centre and move them sideways."""
    im = lm.image.copy()
    c = im[:, :2].mean(0)
    im[:, :2] = (im[:, :2] - c) * scale + c + [dx, 0]
    return replace(lm, image=im)


def test_standing_hints(base):
    assert standing_hint(None) == "no_person"
    assert standing_hint(base) is None  # synthetic rest pose is well placed
    assert standing_hint(_shift(base, scale=0.4)) == "too_far"
    assert standing_hint(_shift(base, scale=2.0)) == "too_close"
    hidden = base.visibility.copy()
    hidden[[IDX["left_ankle"], IDX["right_ankle"]]] = 0.1
    assert standing_hint(replace(base, visibility=hidden)) == "too_close"
    assert standing_hint(_shift(base, dx=-0.3)) == "move_left"
    assert standing_hint(_shift(base, dx=0.3)) == "move_right"
    assert standing_hint(_shift(base, dx=-0.3), mirror=False) == "move_right"


def test_every_hint_has_a_message(base):
    codes = {standing_hint(x) for x in (None, base, _shift(base, 0.4), _shift(base, 2.0),
                                         _shift(base, dx=-0.3), _shift(base, dx=0.3))}  # fmt: skip
    assert codes - {None} <= set(MESSAGES)
    assert np.all(base.visibility >= 0)
