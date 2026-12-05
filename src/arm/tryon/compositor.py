"""Compositing of the garment layer over the camera image (SPEC 4.13).

``out = camera * (1 - a') + garment * a'`` with ``a' = a_garment * (1 - foreground)``:
- foreground (hair + face + hands, arm.core.segment) is feathered (Gaussian, ``feather_px``)
  and smoothed over time (EMA);
- the garment alpha gets a 1-2 px edge feather and a soft contact shadow (blurred, slightly
  offset alpha darkening the camera image around the garment, not under the foreground);
- the horizontal mirror is applied once, as the very last step (tracking and rendering stay
  unmirrored), followed by an optional resize to the output resolution.
All operations are vectorised (OpenCV / numpy), O(pixels) per frame.
"""

from __future__ import annotations

import cv2
import numpy as np


def _blur(x: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0:
        return x
    k = int(2 * np.ceil(3 * sigma) + 1)
    return cv2.GaussianBlur(x, (k, k), sigma, borderType=cv2.BORDER_REPLICATE)


class Compositor:
    def __init__(
        self,
        feather_px: float = 4.0,
        edge_feather_px: float = 1.5,
        shadow_px: float = 6.0,
        shadow_offset_px: int = 3,
        shadow_strength: float = 0.25,
        smooth: float = 0.6,
        mirror: bool = True,
        premultiplied: bool = True,
        output_size: tuple[int, int] | None = None,
    ):
        self.feather_px = feather_px
        self.edge_feather_px = edge_feather_px
        self.shadow_px = shadow_px
        self.shadow_offset_px = shadow_offset_px
        self.shadow_strength = shadow_strength
        self.smooth = smooth  # weight of the new foreground mask in the EMA
        self.mirror = mirror
        self.premultiplied = premultiplied
        self.output_size = output_size  # (width, height)
        self._fg: np.ndarray | None = None

    def reset(self) -> None:
        self._fg = None

    @property
    def margin_px(self) -> int:
        """Pixels around the garment that edge feather / shadow may touch."""
        return int(np.ceil(3 * max(self.edge_feather_px, self.shadow_px))) + self.shadow_offset_px

    def foreground(self, mask: np.ndarray | None, shape: tuple[int, int]) -> np.ndarray:
        """Feathered, time-smoothed foreground (H,W) float32 in [0,1]."""
        if mask is None:
            fg = np.zeros(shape, np.float32)
        else:
            fg = _blur(np.clip(mask, 0, 1).astype(np.float32), self.feather_px / 2)
        if self._fg is None or self._fg.shape != fg.shape:
            self._fg = fg
        else:
            self._fg = self.smooth * fg + (1 - self.smooth) * self._fg
        return self._fg

    def composite(
        self,
        camera_rgb: np.ndarray,
        garment_rgba: np.ndarray,
        foreground_mask: np.ndarray | None = None,
    ) -> np.ndarray:
        """camera (H,W,3) uint8, garment (H,W,4) uint8, foreground (H,W) [0,1] -> (h,w,3) uint8."""
        cam = camera_rgb.astype(np.float32) / 255.0
        g = garment_rgba.astype(np.float32) / 255.0
        a = g[..., 3]
        rgb = g[..., :3]
        if self.premultiplied:
            rgb = np.where(a[..., None] > 1e-6, rgb / np.maximum(a[..., None], 1e-6), 0.0)
        fg = self.foreground(foreground_mask, a.shape)
        a_edge = _blur(a, self.edge_feather_px / 2) if self.edge_feather_px > 0 else a
        a_edge = np.minimum(a_edge, 1.0)
        # colours only exist where a > 0: spread them into the feathered rim
        if self.edge_feather_px > 0:
            num = _blur(rgb * a[..., None], self.edge_feather_px / 2)
            den = _blur(a, self.edge_feather_px / 2)[..., None]
            rgb = np.where(a[..., None] > 1e-6, rgb, num / np.maximum(den, 1e-6))
        alpha = a_edge * (1 - fg)
        out = cam
        touched = alpha > 0
        if self.shadow_strength > 0 and self.shadow_px > 0:
            sh = _blur(a, self.shadow_px / 2)
            sh = np.roll(sh, self.shadow_offset_px, axis=0)
            if self.shadow_offset_px > 0:
                sh[: self.shadow_offset_px] = 0
            out = cam * (1 - self.shadow_strength * sh * (1 - fg))[..., None]
            touched |= sh > 0
        out = out * (1 - alpha[..., None]) + rgb * alpha[..., None]
        out = np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)
        out[~touched] = camera_rgb[~touched]  # untouched pixels stay bit-identical
        if self.mirror:
            out = cv2.flip(out, 1)
        if self.output_size is not None and out.shape[1::-1] != tuple(self.output_size):
            out = cv2.resize(out, self.output_size, interpolation=cv2.INTER_AREA)
        return out
