"""Expected asset layout (docs/ASSETS.md) and a presence check with readable errors."""

from __future__ import annotations

import json
from pathlib import Path

BODY_FILES = (
    "body/tryon_body_v1.glb",
    "body/joints_v1.json",
    "body/rom_poses.json",
    "body/body_shape_basis.json",
    "body/LICENSE_NOTE.md",
)
GARMENT_INDEX = "garments/index.json"
GARMENT_FILES = ("garment.glb", "garment.json", "preview.png")
EXPECTED_GARMENTS = (
    "top_tee_white_01",
    "top_hoodie_grey_01",
    "outer_jacket_navy_01",
    "bottom_jeans_blue_01",
    "bottom_trousers_beige_01",
    "bottom_trousers_black_01",
    "shoe_sneaker_white_01",
    "shoe_boot_brown_01",
)


class MissingAssetsError(FileNotFoundError):
    """Raised when required asset files are absent; ``missing`` lists relative paths."""

    def __init__(self, root: Path, missing: list[str]):
        self.root = root
        self.missing = missing
        lines = "\n".join(f"  - {m}" for m in missing)
        super().__init__(
            f"{len(missing)} asset file(s) missing under {root}:\n{lines}\n"
            "Extract 封存.zip into assets/ (see docs/ASSETS.md)."
        )


def expected_files(root: str | Path) -> list[str]:
    """All required relative paths. Garment ids come from index.json plus EXPECTED_GARMENTS."""
    root = Path(root)
    paths = [*BODY_FILES, GARMENT_INDEX]
    ids = list(EXPECTED_GARMENTS)
    index = root / GARMENT_INDEX
    if index.is_file():
        for g in json.loads(index.read_text(encoding="utf-8")).get("garments", []):
            if g["id"] not in ids:
                ids.append(g["id"])
            for key in ("glb", "preview"):
                if key in g:
                    paths.append(f"garments/{g[key]}")
    for gid in ids:
        paths.extend(f"garments/{gid}/{name}" for name in GARMENT_FILES)
    return list(dict.fromkeys(paths))  # de-duplicate, keep order


def missing_assets(root: str | Path) -> list[str]:
    root = Path(root)
    return [p for p in expected_files(root) if not (root / p).is_file()]


def check_assets(root: str | Path) -> None:
    """Raise MissingAssetsError listing every missing file."""
    missing = missing_assets(root)
    if missing:
        raise MissingAssetsError(Path(root), missing)
