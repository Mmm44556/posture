"""Ambient light estimation from the camera image (T-52, SPEC 4.12).

Mean linear-light colour of the frame outside the person (or of a ring around the person's
box) -> chromaticity (colour cast, normalised so the brightest channel is 1, each channel
clamped to [CHROMA_MIN, 1]) and luminance (-> light intensity relative to ``ref_luma``,
clamped). Both are smoothed with an EMA so the garment never jumps in a single frame.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CHROMA_MIN = 0.55


def srgb_to_linear(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


@dataclass
class LightState:
    color: np.ndarray  # (3,) light colour, max channel 1
    intensity: float  # multiplier for the renderer's base intensities


class LightEstimator:
    def __init__(
        self,
        ref_luma: float = 0.18,
        smooth: float = 0.1,
        intensity_range: tuple[float, float] = (0.4, 1.8),
        base_ambient: float = 0.6,
        base_sun: float = 2.2,
        subsample: int = 8,
    ):
        self.ref_luma = ref_luma
        self.smooth = smooth  # weight of the new estimate per frame
        self.range = intensity_range
        self.base_ambient, self.base_sun = base_ambient, base_sun
        self.subsample = subsample
        self.state: LightState | None = None

    def measure(self, rgb: np.ndarray, person_mask: np.ndarray | None = None) -> LightState:
        """Instantaneous estimate (no smoothing)."""
        s = self.subsample
        lin = srgb_to_linear(rgb[::s, ::s])
        if person_mask is not None:
            keep = np.asarray(person_mask)[::s, ::s] < 0.5
            if keep.sum() > 16:
                lin = lin[keep]
        mean = lin.reshape(-1, 3).mean(axis=0)
        luma = float(mean @ [0.2126, 0.7152, 0.0722])
        color = np.clip(mean / max(float(mean.max()), 1e-6), CHROMA_MIN, 1.0)
        intensity = float(np.clip(luma / self.ref_luma, *self.range))
        return LightState(color.astype(np.float64), intensity)

    def update(self, rgb: np.ndarray, person_mask: np.ndarray | None = None) -> LightState:
        m = self.measure(rgb, person_mask)
        if self.state is None:
            self.state = m
        else:
            a = self.smooth
            self.state = LightState(
                (1 - a) * self.state.color + a * m.color,
                (1 - a) * self.state.intensity + a * m.intensity,
            )
        return self.state

    def apply(self, renderer) -> None:
        if self.state is None:
            return
        st = self.state
        renderer.set_lighting(
            ambient_rgb=st.color, ambient=self.base_ambient * st.intensity,
            sun=self.base_sun * st.intensity, sun_rgb=st.color,
        )  # fmt: skip
