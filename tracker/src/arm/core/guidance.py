"""Standing guidance, sent to the apps in the pose packet (D-24).

Hints when nobody is tracked or the person is badly placed.

Uses normalised image landmarks (unmirrored). Left/right hints are phrased for the mirrored
display: a person shown on the right half of the screen is asked to move to their left
(in a mirror their left is the screen's left).
"""

from __future__ import annotations

from arm.core.landmarks import IDX, Landmarks

MESSAGES = {
    "no_person": "Step in front of the mirror",
    "too_close": "Step back a little",
    "too_far": "Come a little closer",
    "move_left": "Move a little to your left",
    "move_right": "Move a little to your right",
}


def standing_hint(lm: Landmarks | None, mirror: bool = True, min_vis: float = 0.5,
                  min_height: float = 0.45, max_offset: float = 0.2) -> str | None:  # fmt: skip
    """Hint code (key of ``MESSAGES``) or None when the placement is fine."""
    if lm is None:
        return "no_person"
    im, vis = lm.image, lm.visibility
    nose, la, ra = IDX["nose"], IDX["left_ankle"], IDX["right_ankle"]
    lh, rh = IDX["left_hip"], IDX["right_hip"]
    ankles_seen = min(vis[la], vis[ra]) >= min_vis
    feet_y = max(im[la, 1], im[ra, 1])
    if not ankles_seen or feet_y > 0.98 or im[nose, 1] < 0.02:
        return "too_close"  # feet or head out of the frame
    if feet_y - im[nose, 1] < min_height:
        return "too_far"
    x = (im[lh, 0] + im[rh, 0]) / 2
    if mirror:
        x = 1.0 - x
    if x > 0.5 + max_offset:
        return "move_left"
    if x < 0.5 - max_offset:
        return "move_right"
    return None
