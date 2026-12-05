"""``arm-tryon`` command-line entry point."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys

from arm import __version__
from arm.config import load_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arm-tryon",
        description="AR mirror virtual try-on (real-time pose-driven 3D garments).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", help="path to config.toml")
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override a config value, e.g. --set camera.fps=60 (repeatable)",
    )
    parser.add_argument("--source", help="webcam[:N] / video file / image dir (default: webcam)")
    parser.add_argument("--hud", action="store_true", help="show the HUD at start (key H)")
    parser.add_argument("--windowed", action="store_true", help="start not fullscreen (key F)")
    parser.add_argument("--headless", action="store_true", help="no window; render offscreen")
    parser.add_argument("--out", help="output file (MP4/PNG) in headless mode")
    parser.add_argument("--sync", action="store_true", help="single-process synchronous pipeline")
    parser.add_argument(
        "--outfit", help="comma-separated garment ids (default: tee, jeans, sneakers)"
    )
    parser.add_argument("--no-mirror", action="store_true", help="do not mirror the output")
    parser.add_argument("--log", help="per-frame JSON-lines log (default: <out>.log.jsonl)")
    parser.add_argument("--max-frames", type=int, help="stop after N frames")
    parser.add_argument("--landmarks-out", help="filtered landmarks per frame (JSON lines)")
    parser.add_argument(
        "--print-config", action="store_true", help="print the resolved config and exit"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config, args.set)
    if args.print_config:
        print(json.dumps(dataclasses.asdict(cfg), indent=2))
        return 0
    from arm.tryon.app import DEFAULT_OUTFIT

    outfit = tuple(args.outfit.split(",")) if args.outfit else DEFAULT_OUTFIT
    mirror = False if args.no_mirror else None
    if not args.headless:
        from arm.tryon.window import CvDisplay, MirrorApp

        if args.windowed:
            cfg.display.fullscreen = False
        source = args.source or f"webcam:{cfg.camera.index}"
        app = MirrorApp(cfg, source, CvDisplay(fullscreen=cfg.display.fullscreen), outfit,
                        show_hud=args.hud, mirror=mirror)  # fmt: skip
        stats = app.run(max_frames=args.max_frames)
        print(json.dumps({"frames": stats.frames, "outfit": list(app.wardrobe.outfit),
                          "reconnects": stats.reconnects}))  # fmt: skip
        return 0
    if not args.out or not args.source:
        print("arm-tryon: --headless needs --source and --out", file=sys.stderr)
        return 2
    from arm.tryon.app import run_headless

    summary = run_headless(cfg, args.source, args.out, outfit, args.log, args.max_frames,
                           mirror=mirror, sync=args.sync,
                           landmarks_path=args.landmarks_out)  # fmt: skip
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
