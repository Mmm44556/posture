"""T-62: wardrobe, standing guidance, HUD drawing, key mapping, and the app loop with a fake
display (scripted keys)."""

import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from arm.config import Config
from arm.core.landmarks import IDX
from arm.core.synthetic import load_fixture_landmarks
from arm.tryon.assets import load_garment_index
from arm.tryon.guidance import MESSAGES, standing_hint
from arm.tryon.hud import draw_banner, draw_hint, draw_hud, draw_menu, load_thumbnails
from arm.tryon.wardrobe import Wardrobe
from arm.tryon.window import KEYMAP, apply_action, key_action, menu_tiles
from tests.conftest import ASSETS, ROOT

OUTFIT = ("top_tee_white_01", "bottom_jeans_blue_01", "shoe_sneaker_white_01")


@pytest.fixture(scope="module")
def index():
    return load_garment_index(ASSETS)


@pytest.fixture(scope="module")
def base():
    fx = json.loads((ROOT / "fixtures/synthetic/rom_poses.json").read_text())
    return load_fixture_landmarks(fx)[0]


# ---------------------------------------------------------------- wardrobe
def test_wardrobe_cycle_select_outer(index):
    w = Wardrobe(index, OUTFIT)
    assert w.outfit == ("shoe_sneaker_white_01", "bottom_jeans_blue_01", "top_tee_white_01")
    assert w.cycle("top", 1) and w.current["top"] == "top_hoodie_grey_01"
    assert w.cycle("top", 1) and w.current["top"] == "top_tee_white_01"  # wraps (2 tops)
    assert w.cycle("bottom", -1) and w.current["bottom"] == "bottom_trousers_black_01"
    assert w.toggle_outer() and w.outfit[-1] == "outer_jacket_navy_01"
    assert w.toggle_outer() and "outer_jacket_navy_01" not in w.outfit
    assert w.select("outer_jacket_navy_01") and w.select("outer_jacket_navy_01") is True
    assert "outer_jacket_navy_01" not in w.outfit  # selecting the worn outer takes it off
    assert not w.select("top_tee_white_01")  # already worn: no change, no toggle
    with pytest.raises(KeyError):
        w.select("nope")


def test_key_mapping_and_actions(index):
    assert key_action(63235) == "top_next" and key_action(65361) == "top_prev"
    assert key_action(ord("q")) == key_action(27) == "quit"
    assert key_action(-1) is None and key_action(ord("z")) is None
    assert set(KEYMAP) >= {"top_next", "bottom_next", "shoes_next", "outer_toggle", "calibrate",
                           "hud", "fullscreen", "quit"}  # fmt: skip
    w = Wardrobe(index, OUTFIT)
    assert apply_action("shoes_next", w) and w.current["footwear"] == "shoe_boot_brown_01"
    assert not apply_action("hud", w)


def test_menu_tiles_cover_every_garment(index):
    tiles = menu_tiles(Wardrobe(index, OUTFIT))
    assert sorted(t.id for t in tiles) == sorted(g["id"] for g in index)
    assert all(t.y1 <= 1.0 for t in tiles)


# ---------------------------------------------------------------- guidance
def _shift(lm, dx=0.0, scale=1.0):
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
    # person on the image left (unmirrored) = display right in the mirror -> move left
    assert standing_hint(_shift(base, dx=-0.3)) == "move_left"
    assert standing_hint(_shift(base, dx=0.3)) == "move_right"
    assert standing_hint(_shift(base, dx=-0.3), mirror=False) == "move_right"
    assert set(MESSAGES) >= {"no_person", "too_close", "too_far", "move_left", "move_right"}


# ---------------------------------------------------------------- drawing
def test_overlay_drawing(index):
    img = np.full((720, 540, 3), 128, np.uint8)
    w = Wardrobe(index, OUTFIT)
    tiles = menu_tiles(w)
    thumbs = load_thumbnails(ASSETS, index)
    assert set(thumbs) == {g["id"] for g in index}  # every asset has a preview
    draw_menu(img, tiles, set(w.outfit), {tiles[0].id: 0.5}, thumbs)
    t = tiles[0]
    roi = img[int(t.y0 * 720) : int(t.y1 * 720), int(t.x0 * 540) : int(t.x1 * 540)]
    assert np.abs(roi.astype(int) - 128).mean() > 10
    centre = img[300:400, 200:340]
    assert (centre == 128).all()  # the person area stays untouched
    before = img.copy()
    draw_hint(img, "too_far")
    draw_hud(img, {"pose": 12.0, "total": 30.0}, 29.5, 0.9, ["shape  waiting"])
    draw_banner(img, "Reconnecting camera...")
    assert (img != before).any()
    draw_hint(img, None)  # no-op


# ---------------------------------------------------------------- app loop
class FakeDisplay:
    """Records shown frames; returns scripted keys by shown-frame number."""

    def __init__(self, keys: dict[int, int]):
        self.keys, self.shown, self.fullscreen, self.closed = keys, [], None, False
        self._polled = set()

    def show(self, rgb):
        self.shown.append(rgb.copy())

    def poll_key(self):
        n = len(self.shown)
        if n in self.keys and n not in self._polled:
            self._polled.add(n)
            return self.keys[n]
        return -1

    def set_fullscreen(self, on):
        self.fullscreen = on

    def close(self):
        self.closed = True


@pytest.mark.gpu
@pytest.mark.slow
@pytest.mark.skipif(not (ROOT / "models/pose_landmarker_full.task").is_file(),
                    reason="models/ not downloaded")  # fmt: skip
def test_app_loop_keys_switch_outfit(tmp_path):
    from arm.tryon.window import MirrorApp

    path = tmp_path / "loop.mp4"
    f = cv2.resize(cv2.imread(str(ROOT / "fixtures/rendered/rest.jpg")), (360, 480))
    wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (360, 480))
    for _ in range(10):
        wr.write(f)
    wr.release()
    cfg = Config()
    cfg.assets_dir, cfg.models_dir = str(ASSETS), str(ROOT / "models")
    disp = FakeDisplay({2: 63235, 3: ord("o"), 4: ord("h"), 5: ord("f"), 7: ord("q")})
    app = MirrorApp(cfg, str(path), disp, OUTFIT)
    stats = app.run(max_seconds=120)
    assert disp.closed and stats.actions == ["top_next", "outer_toggle", "hud", "fullscreen",
                                             "quit"]  # fmt: skip
    assert stats.frames == 7 and len(disp.shown) >= 7
    assert stats.outfits[-1] == ("shoe_sneaker_white_01", "bottom_jeans_blue_01",
                                 "top_hoodie_grey_01", "outer_jacket_navy_01")  # fmt: skip
    assert app.show_hud and disp.fullscreen is (not cfg.display.fullscreen)
    assert disp.shown[-1].shape == (480, 360, 3)


# ---------------------------------------------------------------- T-90: photo key flow
class _Resp:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def _photo_app(enabled: bool):
    from arm.tryon.photo import encode_png
    from arm.tryon.window import MirrorApp

    cfg = Config()
    cfg.assets_dir = str(ASSETS)
    cfg.photo.enabled, cfg.photo.endpoint = enabled, "http://127.0.0.1:9/tryon"
    app = MirrorApp(cfg, "unused.mp4", FakeDisplay({}), OUTFIT)
    sent = []
    reply = np.full((40, 30, 3), (0, 255, 0), np.uint8)

    def opener(req, timeout):
        sent.append(req)
        return _Resp(encode_png(reply))

    app.photo._open = opener
    app._last_image = np.full((480, 360, 3), 90, np.uint8)
    return app, sent


def test_photo_keys_do_nothing_when_disabled():
    app, sent = _photo_app(False)
    for k in (ord("p"), ord("y")):
        assert app.handle_key(k, None)
    assert app.photo_state == "idle" and sent == []


def test_photo_consent_then_result_then_reset():
    from arm.tryon import window as W

    app, sent = _photo_app(True)
    frame = np.zeros((480, 360, 3), np.uint8)
    app.handle_key(ord("p"), None)
    assert app.photo_state == "consent" and sent == []
    shown = app.overlay(frame, None, None, {})
    assert shown.max() == 255  # consent text drawn
    app.handle_key(ord("n"), None)  # cancel: nothing sent
    assert app.photo_state == "idle" and sent == []
    app.handle_key(ord("p"), None)
    app.handle_key(ord("y"), None)
    app._photo_thread.join(5)
    assert app.photo_state == "result" and len(sent) == 1
    assert app.photo.consent.granted
    out = app.overlay(frame, None, None, {})
    assert (out == (0, 255, 0)).all(-1).any()  # the result is on screen
    app.handle_key(ord("p"), None)  # consent kept for the same visitor: no second screen
    app._photo_thread.join(5)
    assert len(sent) == 2
    app._photo_until = 0.0
    app.overlay(frame, None, None, {})
    assert app.photo_state == "idle"
    assert W.PHOTO_CONSENT_RESET_S > 0
