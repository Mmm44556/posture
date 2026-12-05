"""arm.core must never import arm.tryon (core is shared with future products)."""

import ast
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "src" / "arm" / "core"


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import: resolve against arm.core.<subpkg>
                rel = path.relative_to(CORE.parent).with_suffix("").parts
                base = ["arm", *rel[: len(rel) - node.level]]
                mods.append(".".join(base + ([node.module] if node.module else [])))
            elif node.module:
                mods.append(node.module)
    return mods


def test_core_does_not_import_tryon():
    files = sorted(CORE.rglob("*.py"))
    assert files, "arm/core has no python files"
    offenders = [
        f"{p.relative_to(CORE.parent)}: {m}"
        for p in files
        for m in _imported_modules(p)
        if m == "arm.tryon" or m.startswith("arm.tryon.")
    ]
    assert not offenders, "core imports tryon:\n" + "\n".join(offenders)
