"""Download MediaPipe model files into models/ and verify size + sha256.

Usage: uv run python tools/fetch_models.py [--pose lite|full|heavy|all] [--dest models]
Already-present files with the right hash are not downloaded again.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

BASE = "https://storage.googleapis.com/mediapipe-models"


@dataclass(frozen=True)
class ModelSpec:
    filename: str
    url: str
    size: int
    sha256: str


MODELS: dict[str, ModelSpec] = {
    "pose_lite": ModelSpec(
        "pose_landmarker_lite.task",
        f"{BASE}/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
        5777746,
        "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a",
    ),
    "pose_full": ModelSpec(
        "pose_landmarker_full.task",
        f"{BASE}/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task",
        9398198,
        "5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1",
    ),
    "pose_heavy": ModelSpec(
        "pose_landmarker_heavy.task",
        f"{BASE}/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task",
        30664242,
        "64437af838a65d18e5ba7a0d39b465540069bc8aae8308de3e318aad31fcbc7b",
    ),
    "selfie_multiclass": ModelSpec(
        "selfie_multiclass_256x256.tflite",
        f"{BASE}/image_segmenter/selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite",
        16371837,
        "c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0",
    ),
    "face": ModelSpec(  # face_tracking app (D-28): detector + 478-point mesh + blendshapes
        "face_landmarker.task",
        f"{BASE}/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
        3758596,
        "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    ),
}


class HashMismatchError(RuntimeError):
    pass


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_valid(path: Path, spec: ModelSpec) -> bool:
    return path.is_file() and path.stat().st_size == spec.size and sha256_of(path) == spec.sha256


def fetch(spec: ModelSpec, dest: Path) -> tuple[Path, bool]:
    """Ensure ``dest/spec.filename`` exists and matches. Returns (path, downloaded)."""
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / spec.filename
    if is_valid(target, spec):
        return target, False
    with tempfile.NamedTemporaryFile(dir=dest, delete=False, suffix=".part") as tmp:
        tmp_path = Path(tmp.name)
        with urllib.request.urlopen(spec.url, timeout=60) as resp:
            shutil.copyfileobj(resp, tmp)
    size, digest = tmp_path.stat().st_size, sha256_of(tmp_path)
    if size != spec.size or digest != spec.sha256:
        tmp_path.unlink(missing_ok=True)
        raise HashMismatchError(
            f"{spec.filename}: expected size={spec.size} sha256={spec.sha256}, "
            f"got size={size} sha256={digest} (from {spec.url})"
        )
    tmp_path.replace(target)
    return target, True


def select(pose: str) -> list[str]:
    poses = ["pose_lite", "pose_full", "pose_heavy"] if pose == "all" else [f"pose_{pose}"]
    return [*poses, "selfie_multiclass", "face"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pose", choices=["lite", "full", "heavy", "all"], default="full")
    parser.add_argument("--dest", default="models")
    args = parser.parse_args(argv)
    for key in select(args.pose):
        try:
            path, downloaded = fetch(MODELS[key], Path(args.dest))
        except HashMismatchError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"{'downloaded' if downloaded else 'ok (cached)'}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
