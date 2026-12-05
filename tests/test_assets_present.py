"""T-02: every file described in docs/ASSETS.md exists."""

import shutil

import pytest

from arm.tryon.manifest import EXPECTED_GARMENTS, MissingAssetsError, check_assets, missing_assets


def test_all_assets_present(assets_dir):
    check_assets(assets_dir)  # raises with the list of missing files


def test_index_lists_expected_garments(assets_dir):
    import json

    index = json.loads((assets_dir / "garments/index.json").read_text())
    assert index["rig"] == "TRYON_RIG_v1"
    assert {g["id"] for g in index["garments"]} == set(EXPECTED_GARMENTS)


def test_missing_files_are_listed(tmp_path, assets_dir):
    fake = tmp_path / "assets"
    shutil.copytree(assets_dir / "body", fake / "body")
    (fake / "body/rom_poses.json").unlink()
    missing = missing_assets(fake)
    assert "body/rom_poses.json" in missing
    assert "garments/index.json" in missing
    assert "garments/top_tee_white_01/garment.glb" in missing
    with pytest.raises(MissingAssetsError) as exc:
        check_assets(fake)
    msg = str(exc.value)
    assert "body/rom_poses.json" in msg and "garments/shoe_boot_brown_01/preview.png" in msg
