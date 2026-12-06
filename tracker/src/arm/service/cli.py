"""``arm-tracker`` command line: the tracking service the apps (Unity, ``apps/``) read (D-27)."""

from __future__ import annotations

import argparse
import json

from arm.config import load_config


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="arm-tracker", description="Stream tracking to the app.")
    p.add_argument("--config", help="path to config.toml")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="override a config value, e.g. --set bridge.port=50556")  # fmt: skip
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stream", help="pose over UDP + camera frames via mmap")
    s.add_argument("--source", help="webcam[:N] / video file / image dir (default: webcam)")
    s.add_argument("--loop", action="store_true", help="restart a video at its end")
    s.add_argument("--fast", action="store_true", help="do not pace a video to its timestamps")
    s.add_argument("--max-frames", type=int, help="stop after N frames")
    s.add_argument("--no-frames", action="store_true", help="pose only, no camera frame ring")
    s.add_argument("--no-mask", action="store_true", help="frames without the occluder mask")
    s.add_argument("--no-light", action="store_true", help="no ambient light estimate")
    s.add_argument("--no-body-fit", action="store_true", help="no body fit (lengths / widths)")
    s.add_argument("--face", action="store_true",
                   help="also stream face landmarks (478 points) on bridge.face_port")  # fmt: skip
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config, args.set)
    if args.cmd == "stream":
        from arm.service.stream import run_stream

        source = args.source or f"webcam:{cfg.camera.index}"
        if args.no_frames:
            cfg.bridge.frames = False
        if args.no_mask:
            cfg.bridge.mask = False
        if args.no_body_fit:
            cfg.bridge.body_fit = False
        if args.no_light:
            cfg.bridge.light = False
        if args.face:
            cfg.bridge.face = True
        stats = run_stream(cfg, source, loop=args.loop, realtime=not args.fast,
                           max_frames=args.max_frames)  # fmt: skip
        print(json.dumps(stats.to_dict()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
