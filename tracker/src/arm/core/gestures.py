"""Gesture inputs from the landmarks, sent to the apps in the pose packet (D-24): is the person
facing the camera, and where are the hands. The apps build their own menus on these.

Coordinates: landmarks are unmirrored camera coordinates; ``hand_points`` mirrors them into
display coordinates (x right, y down) when ``mirror``.
"""

from __future__ import annotations

import numpy as np

from arm.core.landmarks import IDX, Landmarks

HANDS = (("left_wrist", "left_index"), ("right_wrist", "right_index"))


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
