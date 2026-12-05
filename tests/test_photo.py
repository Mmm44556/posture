"""T-90: photo try-on client is off by default and sends nothing until enabled + consented."""

import socket
import threading
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from arm.config import Config, PhotoConfig
from arm.tryon.photo import (
    Consent,
    ConsentRequiredError,
    PhotoClient,
    PhotoDisabledError,
    decode_image,
    draw_consent,
    encode_png,
    purge_expired,
)

PERSON = np.full((64, 48, 3), (10, 120, 200), np.uint8)
GARMENT = np.full((32, 32, 3), (200, 30, 30), np.uint8)


@pytest.fixture
def no_network(monkeypatch):
    """Every outgoing connection attempt is recorded and refused."""
    attempts = []

    def connect(self, addr):
        attempts.append(addr)
        raise OSError("network blocked by test")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect)
    monkeypatch.setattr(socket, "create_connection", lambda addr, *a, **k: connect(None, addr))
    return attempts


@pytest.fixture
def fake_endpoint():
    """Local HTTP try-on server: records the multipart parts, answers with a fixed image."""
    received = []
    reply = np.full((40, 30, 3), (0, 255, 0), np.uint8)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers["Content-Length"]))
            msg = BytesParser(policy=default).parsebytes(
                f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body
            )
            received.append([(p.get_param("name", header="content-disposition"),
                              p.get_content()) for p in msg.iter_parts()])  # fmt: skip
            data = encode_png(reply)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}/tryon", received, reply
    srv.shutdown()
    srv.server_close()


def test_disabled_by_default():
    assert Config().photo.enabled is False
    assert not PhotoClient(Config().photo).available


def test_disabled_sends_nothing(no_network):
    calls = []
    cfg = PhotoConfig(enabled=False, endpoint="http://203.0.113.5/tryon")
    consent = Consent()
    consent.grant()  # even with consent: disabled wins
    client = PhotoClient(cfg, consent, opener=lambda *a, **k: calls.append(a))
    with pytest.raises(PhotoDisabledError):
        client.try_on(PERSON, [GARMENT])
    client = PhotoClient(cfg, consent)  # real urllib opener, network intercepted
    with pytest.raises(PhotoDisabledError):
        client.try_on(PERSON, [GARMENT])
    assert calls == [] and no_network == []


def test_enabled_without_consent_sends_nothing(no_network):
    cfg = PhotoConfig(enabled=True, endpoint="http://203.0.113.5/tryon")
    with pytest.raises(ConsentRequiredError):
        PhotoClient(cfg).try_on(PERSON, [GARMENT])
    assert no_network == []


def test_endpoint_must_be_http(no_network):
    consent = Consent()
    consent.grant()
    for bad in ("", "file:///etc/passwd", "ftp://x/y"):
        with pytest.raises(ValueError):
            PhotoClient(PhotoConfig(enabled=True, endpoint=bad), consent).try_on(PERSON, [])
    assert no_network == []


def test_enabled_sends_to_fake_endpoint_and_gets_image(fake_endpoint, tmp_path):
    url, received, reply = fake_endpoint
    consent = Consent()
    consent.grant()
    client = PhotoClient(PhotoConfig(enabled=True, endpoint=url, timeout_s=5), consent)
    assert client.available
    out = client.try_on(PERSON, [GARMENT, GARMENT[:16]])
    np.testing.assert_array_equal(out, reply)
    assert len(received) == 1
    names = [n for n, _ in received[0]]
    assert names == ["person", "garment", "garment"]
    np.testing.assert_array_equal(decode_image(received[0][0][1]), PERSON)
    np.testing.assert_array_equal(decode_image(received[0][2][1]), GARMENT[:16])
    assert not list(tmp_path.iterdir())  # nothing saved without save_dir


def test_revoked_consent_blocks_again(fake_endpoint):
    url, received, _ = fake_endpoint
    consent = Consent()
    consent.grant()
    client = PhotoClient(PhotoConfig(enabled=True, endpoint=url, timeout_s=5), consent)
    client.try_on(PERSON, [GARMENT])
    consent.revoke()
    with pytest.raises(ConsentRequiredError):
        client.try_on(PERSON, [GARMENT])
    assert len(received) == 1


def test_save_dir_and_retention(fake_endpoint, tmp_path):
    url, _, _ = fake_endpoint
    consent = Consent()
    consent.grant()
    cfg = PhotoConfig(enabled=True, endpoint=url, timeout_s=5, save_dir=str(tmp_path),
                      retention_h=1.0)  # fmt: skip
    PhotoClient(cfg, consent).try_on(PERSON, [GARMENT])
    saved = list(tmp_path.glob("photo_*.png"))
    assert len(saved) == 1
    import time

    assert purge_expired(tmp_path, 1.0) == 0
    assert purge_expired(tmp_path, 1.0, now=time.time() + 2 * 3600) == 1
    assert not list(tmp_path.glob("photo_*.png"))


def test_consent_screen_draws_text():
    img = np.full((1920, 1080, 3), 200, np.uint8)
    out = draw_consent(img)
    assert out is img
    assert img.max() == 255  # white text
    assert np.median(img) < 100  # dimmed
