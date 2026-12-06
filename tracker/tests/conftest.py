from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]  # tracker/
ASSETS = ROOT / "assets"
REPO = ROOT.parent
PROTOCOL_FIXTURES = REPO / "packages/com.armirror.tracking/Tests/Editor/Fixtures"


@pytest.fixture(scope="session")
def assets_dir() -> Path:
    return ASSETS
