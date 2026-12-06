"""Check licenses of installed dependencies; fail on GPL/AGPL/non-commercial or unknown.

Default scope: the runtime dependency closure of the ``arm`` package (markers evaluated).
``--all``: every installed distribution (dev tools included).
License is taken, in order, from License-Expression, trove classifiers, the License field,
then the text of bundled LICENSE files. Packages whose license cannot be determined must be
verified by hand and listed in OVERRIDES (with a source link).
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import re
import sys
from dataclasses import dataclass

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = "arm-tracker"

# name -> (license, where it was verified). Use only after reading the upstream LICENSE.
OVERRIDES: dict[str, tuple[str, str]] = {}

DENY = re.compile(
    r"(?<![L\w])A?GPL|GNU (Affero )?General Public|Affero|non-?commercial|\bCC[- ]BY[- ]NC"
    r"|research (use )?only|\bSSPL\b|Commons Clause|\bBUSL\b|Business Source",
    re.IGNORECASE,
)
# (pattern, normalized name). First match wins.
ALLOW: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.IGNORECASE), name)
    for p, name in [
        (r"\bMIT\b|Permission is hereby granted, free of charge|\bMIT-0\b|\bMIT-CMU\b", "MIT"),
        (r"Apache|ASL 2", "Apache-2.0"),
        (r"\b0?BSD\b|Redistribution and use in source and binary forms", "BSD"),
        (r"\bISC\b", "ISC"),
        (r"Python Software Foundation|\bPSF\b", "PSF"),
        (r"Mozilla Public License|\bMPL[- ]2", "MPL-2.0"),
        (r"\bZlib\b", "Zlib"),
        (r"\bCC0\b|Public Domain|Unlicense", "Public-Domain"),
        (r"Historical Permission Notice|\bHPND\b", "HPND"),
    ]
]


@dataclass
class Result:
    name: str
    version: str
    license: str  # normalized
    raw: str  # what it was derived from
    status: str  # ok | deny | unknown


def _license_texts(dist: md.Distribution) -> list[str]:
    m = dist.metadata
    texts: list[str] = []
    if m.get("License-Expression"):
        texts.append(m["License-Expression"])
    classifiers = [
        c.split("::")[-1].strip()
        for c in (m.get_all("Classifier") or [])
        if c.startswith("License ::") and "OSI Approved" != c.split("::")[-1].strip()
    ]
    texts.extend(classifiers)
    if m.get("License") and m["License"].strip().upper() not in {"UNKNOWN", ""}:
        texts.append(m["License"])
    for f in dist.files or []:
        base = f.name.upper()
        if base.startswith(("LICEN", "COPYING")) and ".dist-info" in str(f.parent):
            try:
                texts.append(f.locate().read_text(encoding="utf-8", errors="replace")[:4000])
            except OSError:
                pass
    return texts


def classify_text(text: str) -> tuple[str, str]:
    """Return (normalized_license, status) for one license string."""
    if DENY.search(text):
        return text.strip().splitlines()[0][:60], "deny"
    for pat, name in ALLOW:
        if pat.search(text):
            return name, "ok"
    return "", "unknown"


def classify(dist: md.Distribution) -> Result:
    name = canonicalize_name(dist.metadata["Name"])
    if name in OVERRIDES:
        lic, src = OVERRIDES[name]
        return Result(name, dist.version, lic, f"override: {src}", "ok")
    for text in _license_texts(dist):
        lic, status = classify_text(text)
        if status != "unknown":
            snippet = " ".join(text.split())[:60]
            if status == "ok" and len(text) <= 60 and "\n" not in text.strip():
                lic = text.strip()  # already a short name / SPDX expression
            return Result(name, dist.version, lic, snippet, status)
    return Result(name, dist.version, "?", "no license metadata", "unknown")


def runtime_closure(root: str = ROOT) -> list[md.Distribution]:
    env = default_environment()
    seen: dict[str, md.Distribution] = {}
    stack = [(root, frozenset())]
    while stack:
        name, extras = stack.pop()
        key = canonicalize_name(name)
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError as exc:
            raise SystemExit(f"required package not installed: {name}") from exc
        if key in seen and not extras:
            continue
        seen[key] = dist
        for spec in dist.requires or []:
            req = Requirement(spec)
            if req.marker is not None:
                envs = [{**env, "extra": e} for e in (extras or {""})]
                if not any(req.marker.evaluate(e) for e in envs):
                    continue
            if canonicalize_name(req.name) not in seen:
                stack.append((req.name, frozenset(req.extras)))
    seen.pop(canonicalize_name(root), None)
    return sorted(seen.values(), key=lambda d: canonicalize_name(d.metadata["Name"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="check every installed package")
    parser.add_argument("-q", "--quiet", action="store_true", help="only print problems")
    parser.add_argument("--markdown", action="store_true", help="print a markdown table")
    args = parser.parse_args(argv)
    if args.all:
        dists = [d for d in md.distributions() if canonicalize_name(d.metadata["Name"]) != ROOT]
    else:
        dists = runtime_closure()
    results = sorted((classify(d) for d in dists), key=lambda r: r.name)
    bad = [r for r in results if r.status != "ok"]
    if args.markdown:
        print("| 套件 | 版本 | 授權 | 來源 |\n|---|---|---|---|")
        for r in results:
            url = f"https://pypi.org/project/{r.name}/{r.version}/"
            print(f"| {r.name} | {r.version} | {r.license} | {url} |")
        return 1 if bad else 0
    for r in results if not args.quiet else bad:
        print(f"{r.status:7} {r.name:28} {r.version:12} {r.license:14} {r.raw}")
    scope = "installed" if args.all else "runtime"
    if bad:
        print(f"FAIL: {len(bad)} of {len(results)} {scope} packages need review", file=sys.stderr)
        return 1
    print(f"OK: {len(results)} {scope} packages have commercial-friendly licenses")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
