"""Benchmark entry point (placeholder until T-80). Writes an empty report."""

import argparse
import json
import pathlib


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="reports/bench.json")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"status": "not_implemented", "stages": {}}, indent=2))
    print(f"wrote {out} (bench not implemented yet, see T-80)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
