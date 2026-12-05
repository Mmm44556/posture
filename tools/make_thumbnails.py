"""Render lit 256x256 garment thumbnails (T-63) into reports/thumbnails/ (used by the menu).

uv run python tools/make_thumbnails.py [--assets assets] [--out reports/thumbnails]
"""

import argparse

from arm.tryon.thumbnails import make_thumbnails


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--assets", default="assets")
    ap.add_argument("--out", default="reports/thumbnails")
    ap.add_argument("--size", type=int, default=256)
    a = ap.parse_args()
    for gid, path in make_thumbnails(a.assets, a.out, a.size).items():
        print(gid, path)


if __name__ == "__main__":
    main()
