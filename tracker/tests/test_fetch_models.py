"""T-03: model fetcher is idempotent and rejects hash mismatches (uses file:// URLs, no network)."""

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "fetch_models", Path(__file__).resolve().parents[1] / "tools" / "fetch_models.py"
)
fm = importlib.util.module_from_spec(_spec)
sys.modules["fetch_models"] = fm
_spec.loader.exec_module(fm)


def _spec_for(src: Path, sha: str | None = None) -> "fm.ModelSpec":
    data = src.read_bytes()
    return fm.ModelSpec("m.bin", src.as_uri(), len(data), sha or hashlib.sha256(data).hexdigest())


def test_download_then_cached(tmp_path, monkeypatch):
    src = tmp_path / "src.bin"
    src.write_bytes(b"model-bytes" * 100)
    spec = _spec_for(src)
    dest = tmp_path / "models"
    path, downloaded = fm.fetch(spec, dest)
    assert downloaded and path.read_bytes() == src.read_bytes()

    def boom(*a, **k):
        raise AssertionError("should not download again")

    monkeypatch.setattr(fm.urllib.request, "urlopen", boom)
    path2, downloaded2 = fm.fetch(spec, dest)
    assert path2 == path and not downloaded2


def test_hash_mismatch_raises_and_leaves_nothing(tmp_path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"abc")
    spec = _spec_for(src, sha="0" * 64)
    dest = tmp_path / "models"
    with pytest.raises(fm.HashMismatchError, match="sha256"):
        fm.fetch(spec, dest)
    assert list(dest.iterdir()) == []


def test_corrupt_existing_file_is_replaced(tmp_path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"good")
    spec = _spec_for(src)
    dest = tmp_path / "models"
    dest.mkdir()
    (dest / "m.bin").write_bytes(b"bad!")
    _, downloaded = fm.fetch(spec, dest)
    assert downloaded and (dest / "m.bin").read_bytes() == b"good"


def test_registry_urls_are_pinned_versions():
    for spec in fm.MODELS.values():
        assert spec.url.startswith("https://storage.googleapis.com/mediapipe-models/")
        assert "/latest/" not in spec.url and len(spec.sha256) == 64
