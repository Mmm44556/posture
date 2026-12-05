"""Photo try-on client (SPEC 4.15, M9): off by default.

Sends one user photo plus the garment product images to a configurable, self-hosted HTTP
endpoint (e.g. FASHN VTON v1.5, Apache-2.0) and returns the generated image. Guards, checked
before any image is encoded or any connection is opened:

- ``PhotoConfig.enabled`` must be true (default false, D-09);
- the user must have accepted the consent screen (``Consent.grant``) in this session.

Results stay in memory; only when ``save_dir`` is set are they written, and files older than
``retention_h`` are deleted (``purge_expired``). Protocol: ``POST`` multipart/form-data with
fields ``person`` (PNG) and ``garment`` (PNG, repeated); response body is the image
(PNG/JPEG). Stdlib only (urllib), no extra dependency.
"""

from __future__ import annotations

import time
import urllib.request
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import cv2
import numpy as np

from arm.config import PhotoConfig

CONSENT_TEXT = (
    "Photo try-on",
    "Your photo will be sent to the try-on server",
    "to create one picture, then deleted.",
    "Y = agree    N = cancel",
)


class PhotoDisabledError(RuntimeError):
    """Photo try-on is turned off (photo.enabled = false)."""


class ConsentRequiredError(PermissionError):
    """The user has not accepted the consent screen."""


@dataclass
class Consent:
    """Per-session consent; ``revoke`` when the user leaves (new person, new consent)."""

    granted: bool = False
    granted_at: float | None = None

    def grant(self) -> None:
        self.granted, self.granted_at = True, time.time()

    def revoke(self) -> None:
        self.granted, self.granted_at = False, None


def encode_png(rgb: np.ndarray) -> bytes:
    """(H,W,3) uint8 RGB -> PNG bytes."""
    ok, buf = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError("PNG encoding failed")
    return buf.tobytes()


def decode_image(data: bytes) -> np.ndarray:
    """PNG/JPEG bytes -> (H,W,3) uint8 RGB."""
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("response is not an image")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def multipart(fields: Sequence[tuple[str, str, bytes]]) -> tuple[bytes, str]:
    """[(name, filename, png bytes)] -> (body, content-type header)."""
    boundary = uuid.uuid4().hex
    parts = []
    for name, filename, data in fields:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\nContent-Type: image/png\r\n\r\n'.encode()
            + data
            + b"\r\n"
        )
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def purge_expired(save_dir: str | Path, retention_h: float, now: float | None = None) -> int:
    """Delete saved results older than ``retention_h``; returns how many were deleted."""
    d = Path(save_dir)
    if not d.is_dir():
        return 0
    now = time.time() if now is None else now
    n = 0
    for f in d.glob("photo_*.png"):
        if now - f.stat().st_mtime > retention_h * 3600:
            f.unlink(missing_ok=True)
            n += 1
    return n


class PhotoClient:
    """``try_on(person, garments) -> image``; ``opener`` is ``urllib.request.urlopen``-like."""

    def __init__(self, cfg: PhotoConfig, consent: Consent | None = None,
                 opener: Callable | None = None):  # fmt: skip
        self.cfg = cfg
        self.consent = consent if consent is not None else Consent()
        self._open = opener or urllib.request.urlopen

    @property
    def available(self) -> bool:
        return bool(self.cfg.enabled and self.cfg.endpoint)

    def _check(self) -> None:
        if not self.cfg.enabled:
            raise PhotoDisabledError("photo try-on is disabled (photo.enabled = false)")
        if not self.consent.granted:
            raise ConsentRequiredError("the user has not accepted the photo consent screen")
        if urlparse(self.cfg.endpoint).scheme not in ("http", "https"):
            raise ValueError(f"photo.endpoint must be an http(s) URL, got {self.cfg.endpoint!r}")

    def try_on(self, person_rgb: np.ndarray, garments_rgb: Sequence[np.ndarray]) -> np.ndarray:
        """person (H,W,3) uint8 RGB, garment product images (h,w,3) uint8 RGB -> result RGB."""
        self._check()  # before any encoding or connection
        fields = [("person", "person.png", encode_png(person_rgb))]
        fields += [("garment", f"garment_{i}.png", encode_png(g))
                   for i, g in enumerate(garments_rgb)]  # fmt: skip
        body, ctype = multipart(fields)
        req = urllib.request.Request(self.cfg.endpoint, data=body, method="POST",
                                     headers={"Content-Type": ctype})  # fmt: skip
        with self._open(req, timeout=self.cfg.timeout_s) as resp:
            out = decode_image(resp.read())
        if self.cfg.save_dir:
            d = Path(self.cfg.save_dir)
            d.mkdir(parents=True, exist_ok=True)
            purge_expired(d, self.cfg.retention_h)
            cv2.imwrite(str(d / f"photo_{int(time.time() * 1000)}.png"),
                        cv2.cvtColor(out, cv2.COLOR_RGB2BGR))  # fmt: skip
        return out


def draw_consent(img: np.ndarray, lines: Sequence[str] = CONSENT_TEXT) -> np.ndarray:
    """Consent screen over the mirror image (in place, also returned): dimmed frame, text box
    in the middle. Shown before the first photo of a session; Y grants, N cancels."""
    h, w = img.shape[:2]
    img[:] = (img.astype(np.float32) * 0.35).astype(np.uint8)
    scale = max(w / 900.0, 0.5)
    th = int(44 * scale)
    y0 = h // 2 - th * len(lines) // 2
    for i, line in enumerate(lines):
        s = scale * (1.3 if i == 0 else 1.0)
        (tw, _), _ = cv2.getTextSize(line, cv2.FONT_HERSHEY_SIMPLEX, s, 2)
        org = ((w - tw) // 2, y0 + i * th)
        cv2.putText(img, line, org, cv2.FONT_HERSHEY_SIMPLEX, s, (255, 255, 255), 2, cv2.LINE_AA)
    return img
