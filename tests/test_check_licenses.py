"""T-04: license checker classification and the real environment passes."""

import importlib.util
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "check_licenses", Path(__file__).resolve().parents[1] / "tools" / "check_licenses.py"
)
cl = importlib.util.module_from_spec(_spec)
sys.modules["check_licenses"] = cl
_spec.loader.exec_module(cl)


@pytest.mark.parametrize(
    "text,status",
    [
        ("MIT", "ok"),
        ("Apache Software License", "ok"),
        ("BSD-3-Clause AND 0BSD AND MIT", "ok"),
        ("Mozilla Public License 2.0 (MPL 2.0)", "ok"),
        ("Permission is hereby granted, free of charge, to any person", "ok"),
        ("GNU General Public License v3 (GPLv3)", "deny"),
        ("GPL-2.0-or-later", "deny"),
        ("AGPL-3.0", "deny"),
        ("GNU Affero General Public License v3", "deny"),
        ("CC-BY-NC-4.0", "deny"),
        ("Creative Commons Attribution-NonCommercial 4.0", "deny"),
        ("free for research only", "deny"),
        ("LGPL-3.0", "unknown"),  # not auto-approved: needs manual review + OVERRIDES
        ("Proprietary", "unknown"),
        ("", "unknown"),
    ],
)
def test_classify_text(text, status):
    assert cl.classify_text(text)[1] == status


def test_runtime_closure_contains_direct_deps():
    names = {cl.canonicalize_name(d.metadata["Name"]) for d in cl.runtime_closure()}
    assert {"numpy", "mediapipe", "taichi", "pygfx", "pygltflib"} <= names
    assert "arm" not in names and "pytest" not in names  # dev deps are not runtime


def test_installed_runtime_licenses_pass(capsys):
    assert cl.main(["-q"]) == 0
