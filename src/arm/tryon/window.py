"""Interactive mirror (SPEC 4.14): window, keyboard, gesture menu, guidance, HUD.

``MirrorApp`` runs the multi-process pipeline in realtime mode (vision process A + watchdog,
app here in process B) and shows the result through a ``Display``. ``CvDisplay`` is an
OpenCV HighGUI window; tests pass a fake display with scripted key presses.

Keys: Left/Right top, Up/Down bottom, S shoes, O outer on/off, C recalibrate body shape,
H HUD, F fullscreen, Q / Esc quit. With ``photo.enabled`` (off by default, T-90): P takes a
photo try-on; the first time per visitor a consent screen asks Y (agree) / N (cancel).
Consent is revoked once nobody has been in view for ``PHOTO_CONSENT_RESET_S``.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from arm.config import Config
from arm.core.bodyshape import Calibrator
from arm.core.capture import open_source
from arm.core.shm import FrameRing
from arm.core.vision import VisionProcess, Watchdog
from arm.tryon.app import DEFAULT_OUTFIT, FrameLog, TryOnPipeline, camera_intrinsics
from arm.tryon.assets import load_garment_index
from arm.tryon.gestures import DwellSelector, Tile, column_tiles
from arm.tryon.guidance import standing_hint
from arm.tryon.hud import draw_banner, draw_hint, draw_hud, draw_menu, load_thumbnails
from arm.tryon.photo import Consent, PhotoClient, draw_consent
from arm.tryon.wardrobe import Wardrobe

# waitKeyEx codes: macOS (Cocoa), Linux (GTK/Qt), Windows
KEYMAP: dict[str, tuple[int, ...]] = {
    "top_prev": (63234, 65361, 2424832),
    "top_next": (63235, 65363, 2555904),
    "bottom_prev": (63232, 65362, 2490368),
    "bottom_next": (63233, 65364, 2621440),
    "shoes_next": (ord("s"), ord("S")),
    "outer_toggle": (ord("o"), ord("O")),
    "calibrate": (ord("c"), ord("C")),
    "hud": (ord("h"), ord("H")),
    "fullscreen": (ord("f"), ord("F")),
    "quit": (ord("q"), ord("Q"), 27),
    "photo": (ord("p"), ord("P")),
    "yes": (ord("y"), ord("Y")),
    "no": (ord("n"), ord("N")),
}
_ACTION_OF = {code: a for a, codes in KEYMAP.items() for code in codes}
log_exception = logging.getLogger("arm.window").exception
RECONNECT_AFTER_S = 0.5
MAX_CONSECUTIVE_ERRORS = 30  # then the app-side pipeline is rebuilt (T-82)
PHOTO_RESULT_S = 8.0  # how long a photo try-on result stays on screen
PHOTO_CONSENT_RESET_S = 5.0  # nobody in view this long: the next visitor must consent again


def key_action(code: int) -> str | None:
    return None if code is None or code < 0 else _ACTION_OF.get(code)


def menu_tiles(wardrobe: Wardrobe) -> list[Tile]:
    """Tops + outers down the left edge, bottoms + shoes down the right (display coords)."""
    left = wardrobe.by_slot.get("top", []) + wardrobe.by_slot.get("outer", [])
    right = wardrobe.by_slot.get("bottom", []) + wardrobe.by_slot.get("footwear", [])
    return column_tiles(left, "left") + column_tiles(right, "right")


def apply_action(action: str, wardrobe: Wardrobe) -> bool:
    """Outfit actions; True when the outfit changed."""
    if action == "top_next":
        return wardrobe.cycle("top", 1)
    if action == "top_prev":
        return wardrobe.cycle("top", -1)
    if action == "bottom_next":
        return wardrobe.cycle("bottom", 1)
    if action == "bottom_prev":
        return wardrobe.cycle("bottom", -1)
    if action == "shoes_next":
        return wardrobe.cycle("footwear", 1)
    if action == "outer_toggle":
        return wardrobe.toggle_outer()
    return False


class Display(Protocol):
    def show(self, rgb: np.ndarray) -> None: ...
    def poll_key(self) -> int: ...
    def set_fullscreen(self, on: bool) -> None: ...
    def close(self) -> None: ...


class CvDisplay:
    """OpenCV window (resizable, aspect kept)."""

    def __init__(self, name: str = "armirror", fullscreen: bool = True):
        self.name = name
        cv2.namedWindow(name, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
        self.set_fullscreen(fullscreen)

    def show(self, rgb: np.ndarray) -> None:
        cv2.imshow(self.name, cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))

    def poll_key(self) -> int:
        return cv2.waitKeyEx(1)

    def set_fullscreen(self, on: bool) -> None:
        mode = cv2.WINDOW_FULLSCREEN if on else cv2.WINDOW_NORMAL
        cv2.setWindowProperty(self.name, cv2.WND_PROP_FULLSCREEN, mode)

    def close(self) -> None:
        cv2.destroyWindow(self.name)


@dataclass
class AppStats:
    frames: int = 0
    triggers: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    outfits: list[tuple[str, ...]] = field(default_factory=list)
    reconnects: int = 0
    errors: int = 0  # frames whose app stage raised (shown as plain camera frames)
    rebuilds: int = 0  # pipeline rebuilt after too many consecutive errors


class MirrorApp:
    def __init__(self, cfg: Config, source: str, display: Display,
                 outfit: Sequence[str] = DEFAULT_OUTFIT, show_hud: bool = False,
                 mirror: bool | None = None):  # fmt: skip
        self.cfg, self.source, self.display = cfg, str(source), display
        self.mirror = cfg.display.mirror if mirror is None else mirror
        self.show_hud, self.fullscreen = show_hud, cfg.display.fullscreen
        index = load_garment_index(cfg.assets_dir)
        self.wardrobe = Wardrobe(index, outfit)
        self.tiles = menu_tiles(self.wardrobe)
        self.selector = DwellSelector(self.tiles, mirror=self.mirror)
        self.thumbs = load_thumbnails(cfg.assets_dir, index, Path("reports/thumbnails"))
        self.calibrator = Calibrator()
        self.stats = AppStats(outfits=[self.wardrobe.outfit])
        self._fps = 0.0
        self._t_last: float | None = None
        self.vision: VisionProcess | None = None  # exposed for monitoring (T-82)
        self.photo = PhotoClient(cfg.photo, Consent())
        self.photo_state = "idle"  # idle | consent | busy | result
        self.photo_result: np.ndarray | None = None
        self._photo_until = 0.0
        self._photo_thread: threading.Thread | None = None
        self._last_image: np.ndarray | None = None  # unmirrored camera frame
        self._last_person_t = time.monotonic()

    # ------------------------------------------------------------------ per frame
    def _change_outfit(self, pipe: TryOnPipeline) -> None:
        pipe.set_outfit(self.wardrobe.outfit)
        self.stats.outfits.append(self.wardrobe.outfit)

    def handle_key(self, code: int, pipe: TryOnPipeline) -> bool:
        """False to quit."""
        action = key_action(code)
        if action is None:
            return True
        self.stats.actions.append(action)
        if action == "quit":
            return False
        if action == "hud":
            self.show_hud = not self.show_hud
        elif action == "fullscreen":
            self.fullscreen = not self.fullscreen
            self.display.set_fullscreen(self.fullscreen)
        elif action == "calibrate":
            self.calibrator.reset()
        elif action in ("photo", "yes", "no"):
            self._photo_key(action)
        elif apply_action(action, self.wardrobe):
            self._change_outfit(pipe)
        return True

    # ------------------------------------------------------------------ photo (T-90)
    def _photo_key(self, action: str) -> None:
        if not self.photo.available:
            return
        if action == "photo" and self.photo_state in ("idle", "result"):
            if self.photo.consent.granted:
                self._start_photo()
            else:
                self.photo_state = "consent"
        elif self.photo_state == "consent":
            if action == "yes":
                self.photo.consent.grant()
                self._start_photo()
            elif action == "no":
                self.photo_state = "idle"

    def _garment_images(self) -> list[np.ndarray]:
        imgs = []
        for gid in self.wardrobe.outfit:
            t = self.thumbs.get(gid)
            if t is not None:
                a = t[..., 3:4].astype(np.float32) / 255.0  # RGBA over white
                imgs.append((t[..., :3] * a + 255 * (1 - a)).astype(np.uint8))
        return imgs

    def _start_photo(self) -> None:
        if self._last_image is None:
            self.photo_state = "idle"
            return
        person, garments = self._last_image.copy(), self._garment_images()
        self.photo_state = "busy"

        def work() -> None:
            try:
                self.photo_result = self.photo.try_on(person, garments)
                self._photo_until = time.monotonic() + PHOTO_RESULT_S
                self.photo_state = "result"
            except Exception:  # noqa: BLE001 - a failed photo must not stop the mirror
                log_exception("photo try-on failed")
                self.photo_state = "idle"

        self._photo_thread = threading.Thread(target=work, name="arm-photo", daemon=True)
        self._photo_thread.start()

    def _photo_overlay(self, img: np.ndarray) -> np.ndarray:
        if self.photo_state == "consent":
            draw_consent(img)
        elif self.photo_state == "busy":
            draw_banner(img, "Creating your photo...")
        elif self.photo_state == "result" and self.photo_result is not None:
            if time.monotonic() > self._photo_until:
                self.photo_state, self.photo_result = "idle", None
            else:
                h, w = img.shape[:2]
                r = self.photo_result
                s = min(w / r.shape[1], h / r.shape[0])
                rw, rh = max(1, int(r.shape[1] * s)), max(1, int(r.shape[0] * s))
                img[:] = 0
                y0, x0 = (h - rh) // 2, (w - rw) // 2
                img[y0 : y0 + rh, x0 : x0 + rw] = cv2.resize(r, (rw, rh))
        return img

    def overlay(self, out: np.ndarray, lm, log, progress) -> np.ndarray:
        img = out.copy()
        if self.photo_state != "idle":
            return self._photo_overlay(img)
        draw_menu(img, self.tiles, set(self.wardrobe.outfit), progress, self.thumbs)
        draw_hint(img, standing_hint(lm, self.mirror))
        if self.show_hud:
            conf = None if lm is None else float(np.mean(lm.visibility))
            extra = [f"shape  {self.calibrator.state.name.lower()}"]
            draw_hud(img, log.stages_ms, self._fps, conf, extra)
        return img

    def _tick_fps(self) -> None:
        now = time.monotonic()
        if self._t_last is not None:
            inst = 1.0 / max(now - self._t_last, 1e-6)
            self._fps = inst if self._fps == 0 else 0.9 * self._fps + 0.1 * inst
        self._t_last = now

    # ------------------------------------------------------------------ main loop
    def run(self, max_frames: int | None = None, max_seconds: float | None = None) -> AppStats:
        cfg, c = self.cfg, self.cfg.camera
        src = open_source(self.source, width=c.width, height=c.height, fps=c.fps)
        width, height, is_file = src.width, src.height, hasattr(src, "path")
        src.close()
        ring = FrameRing.create(height, width, slots=3, lossless=False)
        vision = VisionProcess(ring, cfg, self.source, realtime=is_file, loop=is_file)
        self.vision = vision
        dog = Watchdog(vision)
        vision.start()
        k = camera_intrinsics(cfg, width, height)

        def build() -> TryOnPipeline:
            return TryOnPipeline(cfg, k, self.wardrobe.outfit, self.mirror, vision=False)

        pipe = build()
        seq, last_out, last_pkt_t, consecutive = 0, None, None, 0
        t0 = time.monotonic()
        try:
            while True:
                if max_frames is not None and self.stats.frames >= max_frames:
                    break
                if max_seconds is not None and time.monotonic() - t0 > max_seconds:
                    break
                pkt = ring.wait(seq, timeout=0.02, ordered=False)
                if dog.check():
                    self.stats.reconnects += 1
                if pkt is not None:
                    seq, last_pkt_t = pkt.seq, time.monotonic()
                    self._last_image = pkt.image
                    if pkt.landmarks is not None:
                        self._last_person_t = last_pkt_t
                    elif last_pkt_t - self._last_person_t > PHOTO_CONSENT_RESET_S:
                        self.photo.consent.revoke()
                    try:
                        out, log = pipe.step_packet(pkt)
                        consecutive = 0
                    except Exception:  # noqa: BLE001 - keep the mirror alive (T-82)
                        log_exception("app stage failed on frame %d", pkt.frame_id)
                        self.stats.errors += 1
                        consecutive += 1
                        out = cv2.flip(pkt.image, 1) if self.mirror else pkt.image.copy()
                        log = FrameLog(pkt.frame_id, pkt.timestamp_ms)
                        if consecutive >= MAX_CONSECUTIVE_ERRORS:
                            pipe.close()
                            pipe = build()
                            self.stats.rebuilds += 1
                            consecutive = 0
                    hit = self.selector.update(pkt.landmarks, pkt.timestamp_ms)
                    if hit is not None:
                        self.stats.triggers.append(hit)
                        if self.wardrobe.select(hit):
                            self._change_outfit(pipe)
                    if self.calibrator.result is None:
                        self.calibrator.update(pkt.landmarks)
                    self._tick_fps()
                    last_out = out
                    self.display.show(self.overlay(out, pkt.landmarks, log,
                                                   self.selector.progress))  # fmt: skip
                    self.stats.frames += 1
                elif last_out is not None and time.monotonic() - last_pkt_t > RECONNECT_AFTER_S:
                    img = last_out.copy()
                    draw_banner(img, "Reconnecting camera...")
                    self.display.show(img)
                if 0 <= ring.eos_seq <= seq:
                    break
                if not self.handle_key(self.display.poll_key(), pipe):
                    break
        finally:
            vision.stop()
            pipe.close()
            ring.close()
            self.display.close()
        return self.stats
