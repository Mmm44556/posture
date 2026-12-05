"""Compositing of the garment layer over the camera image (SPEC 4.13).

``out = camera * (1 - a') + garment * a'`` with ``a' = a_garment * (1 - foreground)``:
- foreground (hair + face + hands, arm.core.segment) is feathered (Gaussian, ``feather_px``)
  and smoothed over time (EMA);
- the garment alpha gets a 1-2 px edge feather and a soft contact shadow (blurred, slightly
  offset alpha darkening the camera image around the garment, not under the foreground);
- the horizontal mirror is applied once, as the very last step (tracking and rendering stay
  unmirrored), followed by an optional resize to the output resolution.
All operations are vectorised (OpenCV / numpy). ``composite`` works in float32 inside the
garment's bounding box plus the feather/shadow margin only (T-83); the foreground EMA is kept
over the whole frame (in place) and blurred inside that box (blur and EMA are both linear, so
the order does not matter). ``composite_reference`` is the original full-frame version, kept
as the ground truth for tests.
"""

from __future__ import annotations

import cv2
import numpy as np


def _blur_half(x: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur of a smooth, wide kernel computed at half resolution (T-83): the result
    differs from the full-resolution blur by well under one 8-bit level for sigma >= 2."""
    if sigma <= 0:
        return x
    h, w = x.shape[:2]
    if sigma < 2.0 or h < 8 or w < 8:
        return _blur(x, sigma)
    small = cv2.resize(x, ((w + 1) // 2, (h + 1) // 2), interpolation=cv2.INTER_LINEAR)
    return cv2.resize(_blur(small, sigma / 2), (w, h), interpolation=cv2.INTER_LINEAR)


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
        self._fg_raw: np.ndarray | None = None

    def reset(self) -> None:
        self._fg_raw = None

    def _update_fg_raw(self, mask: np.ndarray | None, shape) -> np.ndarray:
        """Full-frame EMA of the unblurred foreground (float32, in place)."""
        if mask is None:
            m = np.zeros(shape, np.float32)
        elif mask.dtype == np.float32:  # occluder masks are already in [0, 1]
            m = mask
        else:
            m = np.clip(mask, 0, 1).astype(np.float32)
        if self._fg_raw is None or self._fg_raw.shape != m.shape:
            self._fg_raw = m.copy()
        else:
            cv2.accumulateWeighted(m, self._fg_raw, self.smooth)
        return self._fg_raw

    def composite(
        self,
        camera_rgb: np.ndarray,
        garment_rgba: np.ndarray,
        foreground_mask: np.ndarray | None = None,
    ) -> np.ndarray:
        """camera (H,W,3) uint8, garment (H,W,4) uint8, foreground (H,W) [0,1] -> (h,w,3) uint8.
        Same result as ``composite_reference`` (within 2 levels), computed in the garment ROI."""
        h, w = camera_rgb.shape[:2]
        fg_raw = self._update_fg_raw(foreground_mask, (h, w))
        a8 = cv2.extractChannel(garment_rgba, 3)
        x, y, bw, bh = cv2.boundingRect(a8)
        # mirror while copying (one full-frame pass); the ROI is written mirrored
        out = cv2.flip(camera_rgb, 1) if self.mirror else camera_rgb.copy()
        if bw > 0 and bh > 0:
            m = self.margin_px + int(np.ceil(3 * self.feather_px / 2)) + 2
            x0, y0 = max(0, x - m), max(0, y - m)
            x1, y1 = min(w, x + bw + m), min(h, y + bh + m)
            roi = self._composite_roi(
                camera_rgb[y0:y1, x0:x1], garment_rgba[y0:y1, x0:x1], fg_raw[y0:y1, x0:x1]
            )
            if self.mirror:
                out[y0:y1, w - x1 : w - x0] = cv2.flip(roi, 1)
            else:
                out[y0:y1, x0:x1] = roi
        if self.output_size is not None and out.shape[1::-1] != tuple(self.output_size):
            out = cv2.resize(out, self.output_size, interpolation=cv2.INTER_AREA)
        return out

    def _composite_roi(self, cam8: np.ndarray, g8: np.ndarray, fg_raw: np.ndarray) -> np.ndarray:
        """out = cam * shade * (1 - alpha) + num * alpha / den, where num/den = premult/a inside
        the garment and blur(premult)/blur(a) on the feathered rim. Colour terms stay uint8
        (<= 0.5 level rounding); the 3-channel products run in multithreaded OpenCV."""
        f32 = np.float32
        eps = f32(1e-6)
        a = cv2.extractChannel(g8, 3).astype(f32) * f32(1.0 / 255.0)
        prem8 = cv2.cvtColor(g8, cv2.COLOR_RGBA2RGB)
        if not self.premultiplied:
            prem8 = cv2.convertScaleAbs(prem8.astype(f32) * a[..., None])
        keep = self._keep(fg_raw)
        if self.edge_feather_px > 0:
            ab = _blur(a, self.edge_feather_px / 2)
            num8 = _blur(prem8, self.edge_feather_px / 2)
            inside = (a > eps).view(np.uint8)
            cv2.copyTo(prem8, inside, num8)
            den = ab.copy()
            cv2.copyTo(a, inside, den)
            alpha = np.minimum(ab, f32(1.0))
            alpha *= keep
        else:
            num8, den, alpha = prem8, a, cv2.multiply(a, keep)
        wc = np.subtract(f32(1.0), alpha, dtype=f32)
        if self.shadow_strength > 0 and self.shadow_px > 0:
            sh = _blur_half(a, self.shadow_px / 2)
            o = self.shadow_offset_px
            if o > 0:
                sh[o:] = sh[:-o].copy()
                sh[:o] = 0
            shade = cv2.multiply(sh, keep, scale=-self.shadow_strength)
            shade += f32(1.0)
            wc *= shade
        wn = cv2.divide(alpha, np.maximum(den, eps))
        out = cv2.multiply(cam8, cv2.merge([wc, wc, wc]), dtype=cv2.CV_32F)
        out = cv2.add(out, cv2.multiply(num8, cv2.merge([wn, wn, wn]), dtype=cv2.CV_32F))
        # untouched pixels (wc = 1, wn = 0) come back bit-identical: x.0 rounds to x
        return cv2.convertScaleAbs(out)

    def _keep(self, fg_raw: np.ndarray) -> np.ndarray:
        """1 - feathered foreground over the ROI; the blur only runs around the pixels where
        the foreground is non-zero (outside that box the blur of zeros is exactly 0)."""
        f32 = np.float32
        keep = np.ones(fg_raw.shape, f32)
        x, y, bw, bh = cv2.boundingRect((fg_raw > 0).view(np.uint8))
        if bw == 0 or bh == 0:
            return keep
        r = int(np.ceil(3 * self.feather_px / 2)) + 1  # Gaussian kernel half-width
        h, w = fg_raw.shape
        x0, y0, x1, y1 = max(0, x - 2 * r), max(0, y - 2 * r), min(w, x + bw + 2 * r), \
            min(h, y + bh + 2 * r)  # fmt: skip
        fg = _blur(fg_raw[y0:y1, x0:x1], self.feather_px / 2)
        # keep only the part whose kernel saw the whole neighbourhood (replicate border = 0)
        ix0, iy0 = (r if x0 > 0 else 0), (r if y0 > 0 else 0)
        ix1, iy1 = fg.shape[1] - (r if x1 < w else 0), fg.shape[0] - (r if y1 < h else 0)
        keep[y0 + iy0 : y0 + iy1, x0 + ix0 : x0 + ix1] = 1.0 - fg[iy0:iy1, ix0:ix1]
        return keep

    @property
    def margin_px(self) -> int:
        """Pixels around the garment that edge feather / shadow may touch."""
        return int(np.ceil(3 * max(self.edge_feather_px, self.shadow_px))) + self.shadow_offset_px

    def foreground(self, mask: np.ndarray | None, shape: tuple[int, int]) -> np.ndarray:
        """Feathered, time-smoothed foreground (H,W) float32 in [0,1]. Blur is linear, so
        blurring the EMA of the raw masks equals the EMA of blurred masks; one state for both
        ``composite`` and ``composite_reference``."""
        return _blur(self._update_fg_raw(mask, shape), self.feather_px / 2)

    def composite_reference(
        self,
        camera_rgb: np.ndarray,
        garment_rgba: np.ndarray,
        foreground_mask: np.ndarray | None = None,
    ) -> np.ndarray:
        """Original full-frame implementation (T-51), ground truth for tests; not per frame."""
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
