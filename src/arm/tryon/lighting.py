"""Ambient light for the Python renderer (T-52). The estimator lives in ``arm.core.lighting``
(shared with the Unity bridge, D-23); this adds applying it to ``tryon.render.Renderer``."""

from __future__ import annotations

from arm.core import lighting as _core
from arm.core.lighting import CHROMA_MIN, LightState, srgb_to_linear

__all__ = ["CHROMA_MIN", "LightEstimator", "LightState", "srgb_to_linear"]


class LightEstimator(_core.LightEstimator):
    def apply(self, renderer) -> None:
        if self.state is None:
            return
        st = self.state
        renderer.set_lighting(
            ambient_rgb=st.color, ambient=self.base_ambient * st.intensity,
            sun=self.base_sun * st.intensity, sun_rgb=st.color,
        )  # fmt: skip
