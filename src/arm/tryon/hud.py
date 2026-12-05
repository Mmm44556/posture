"""Overlay drawing on the final (mirrored) display image: menu tiles, dwell progress,
standing hint, reconnecting banner and the optional HUD (stage times, fps, confidence).
All text is ASCII (cv2.putText has no CJK glyphs)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import cv2
import numpy as np

from arm.tryon.gestures import Tile
from arm.tryon.guidance import MESSAGES

FONT = cv2.FONT_HERSHEY_SIMPLEX
ACCENT = (255, 196, 0)  # RGB


def load_thumbnails(assets_dir: str | Path, index: Sequence[dict],
                    thumbs_dir: str | Path | None = None) -> dict[str, np.ndarray]:  # fmt: skip
    """RGBA thumbnails per garment id: rendered ones (T-63, ``tools/make_thumbnails.py``) if
    present, else the asset preview. Missing images are skipped (the tile shows its name)."""
    out = {}
    for g in index:
        cands = []
        if thumbs_dir is not None:
            cands.append(Path(thumbs_dir) / f"{g['id']}.png")
        if g.get("preview"):
            cands.append(Path(assets_dir) / "garments" / g["preview"])
        for p in cands:
            img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED) if p.is_file() else None
            if img is None:
                continue
            if img.ndim == 2:
                img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            code = cv2.COLOR_BGRA2RGBA if img.shape[2] == 4 else cv2.COLOR_BGR2RGBA
            out[g["id"]] = cv2.cvtColor(img, code)
            break
    return out


def _rect(tile: Tile, w: int, h: int) -> tuple[int, int, int, int]:
    return int(tile.x0 * w), int(tile.y0 * h), int(tile.x1 * w), int(tile.y1 * h)


def _text(img, s, org, scale, color=(255, 255, 255), thick=1):
    cv2.putText(img, s, org, FONT, scale, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.putText(img, s, org, FONT, scale, color, thick, cv2.LINE_AA)


def draw_menu(img: np.ndarray, tiles: Sequence[Tile], worn: set[str],
              progress: Mapping[str, float], thumbs: Mapping[str, np.ndarray]) -> None:  # fmt: skip
    """In place. Worn garments get an accent frame; a dwell fills a bar under the tile."""
    h, w = img.shape[:2]
    for t in tiles:
        x0, y0, x1, y1 = _rect(t, w, h)
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        roi = img[y0:y1, x0:x1]
        roi[:] = (0.45 * roi).astype(np.uint8)  # darken behind the tile
        th = thumbs.get(t.id)
        if th is not None:
            s = min((x1 - x0) / th.shape[1], (y1 - y0) / th.shape[0])
            tw, tht = max(1, int(th.shape[1] * s)), max(1, int(th.shape[0] * s))
            small = cv2.resize(th, (tw, tht), interpolation=cv2.INTER_AREA)
            ox, oy = x0 + (x1 - x0 - tw) // 2, y0 + (y1 - y0 - tht) // 2
            a = small[..., 3:4].astype(np.float32) / 255.0
            dst = img[oy : oy + tht, ox : ox + tw]
            dst[:] = (small[..., :3] * a + dst * (1 - a) + 0.5).astype(np.uint8)
        else:
            _text(img, t.id.split("_")[1], (x0 + 4, (y0 + y1) // 2), 0.4)
        color = ACCENT if t.id in worn else (200, 200, 200)
        cv2.rectangle(img, (x0, y0), (x1 - 1, y1 - 1), color, 3 if t.id in worn else 1)
        p = progress.get(t.id, 0.0)
        if p > 0:
            cv2.rectangle(img, (x0, y1 - 6), (x0 + int((x1 - x0) * p), y1 - 1), ACCENT, -1)


def draw_hint(img: np.ndarray, code: str | None) -> None:
    if code is None:
        return
    h, w = img.shape[:2]
    s = MESSAGES.get(code, code)
    scale = max(0.6, w / 900)
    (tw, th), _ = cv2.getTextSize(s, FONT, scale, 2)
    _text(img, s, ((w - tw) // 2, int(h * 0.94)), scale, (255, 255, 255), 2)


def draw_banner(img: np.ndarray, s: str) -> None:
    h, w = img.shape[:2]
    img[: int(h * 0.08)] = (0.4 * img[: int(h * 0.08)]).astype(np.uint8)
    scale = max(0.6, w / 900)
    (tw, th), _ = cv2.getTextSize(s, FONT, scale, 2)
    _text(img, s, ((w - tw) // 2, int(h * 0.055)), scale, ACCENT, 2)


def draw_hud(img: np.ndarray, stages_ms: Mapping[str, float], fps: float,
             confidence: float | None, extra: Sequence[str] = ()) -> None:  # fmt: skip
    """Stage timings, fps, total latency, tracking confidence and extra lines (top-left,
    to the right of the menu column)."""
    h, w = img.shape[:2]
    lines = [f"fps {fps:5.1f}"]
    vision = stages_ms.get("pose", 0.0) + stages_ms.get("segment", 0.0)
    lines.append(f"latency {vision + stages_ms.get('total', 0.0):6.1f} ms")
    lines += [f"{k:9s}{v:7.1f}" for k, v in stages_ms.items()]
    lines.append("conf      -" if confidence is None else f"conf   {confidence:5.2f}")
    lines += list(extra)
    scale = max(0.4, w / 2400)
    dy = int(22 * scale / 0.5)
    x, y = int(w * 0.18), int(h * 0.04) + dy
    for s in lines:
        _text(img, s, (x, y), scale, (180, 255, 180))
        y += dy
