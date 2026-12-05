from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"


@pytest.fixture(scope="session")
def assets_dir() -> Path:
    return ASSETS


# Taichi: CPU float64 in-process so results match the numpy reference exactly.
import os  # noqa: E402

os.environ.setdefault("ARM_TI_ARCH", "cpu")
os.environ.setdefault("ARM_TI_FP", "f64")
