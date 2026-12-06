"""Central configuration: dataclasses, overridable by config.toml and CLI arguments.

Precedence (low -> high): dataclass defaults < config.toml < CLI ``--set section.key=value``.
"""

from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class CameraConfig:
    index: int = 0
    width: int = 1920
    height: int = 1080
    fps: int = 30
    hfov_deg: float = 60.0  # used to estimate intrinsics when uncalibrated
    intrinsics_path: str = ""  # JSON from tools/calibrate_camera.py; "" = estimate from hfov


@dataclass
class PoseConfig:
    backend: str = "mediapipe"  # "mediapipe" | "rtmlib"
    model: str = "full"  # "lite" | "full" | "heavy"
    num_poses: int = 2
    lock_lost_frames: int = 15


@dataclass
class FilterConfig:
    """One Euro parameters (see arm.core.filters for units and tuning)."""

    world_min_cutoff: float = 0.2
    world_beta: float = 6.0
    image_min_cutoff: float = 0.2
    image_beta: float = 13.0
    d_cutoff: float = 0.5
    predict: bool = True  # extrapolate by the measured pipeline latency (<= 60 ms)


@dataclass
class DisplayConfig:
    mirror: bool = True  # applied once, at final display only
    fullscreen: bool = True
    portrait: bool = True


@dataclass
class PhotoConfig:
    enabled: bool = False  # cloud photo try-on is off by default (D-09)
    endpoint: str = ""  # http(s) URL of the self-hosted try-on service (SPEC 4.15)
    timeout_s: float = 60.0
    save_dir: str = ""  # empty: results are never written to disk
    retention_h: float = 24.0  # saved results older than this are deleted


@dataclass
class TryonConfig:
    dress_backend: str = "taichi"  # "taichi" | "numpy" (reference)
    cloth: bool = True  # PBD cloth for garments with sim.enabled (T-70/T-72)


@dataclass
class BridgeConfig:
    """Unity front end (D-19): pose datagrams over localhost UDP, frames via a file mmap."""

    host: str = "127.0.0.1"  # keep on loopback: pose data stays on this machine (D-09)
    port: int = 50555
    frames: bool = True  # also publish camera frames for Unity's background (M4)
    ring_path: str = "/tmp/armirror.ring"  # file-backed mmap, local only (D-09, D-19)
    ring_slots: int = 4
    mask: bool = True  # occluder mask (hair, face, hands) in the frame alpha (M5)
    mask_feather_px: float = 4.0
    light: bool = True  # ambient light estimate in the pose packet (D-23)
    body_fit: bool = True  # estimate lengths / widths for the Unity character (D-26)
    labels: bool = True  # person / clothes label plane in the frame ring (D-26 leak fill)


@dataclass
class Config:
    camera: CameraConfig = field(default_factory=CameraConfig)
    pose: PoseConfig = field(default_factory=PoseConfig)
    filter: FilterConfig = field(default_factory=FilterConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    photo: PhotoConfig = field(default_factory=PhotoConfig)
    tryon: TryonConfig = field(default_factory=TryonConfig)
    bridge: BridgeConfig = field(default_factory=BridgeConfig)
    assets_dir: str = "assets"
    models_dir: str = "models"


def _coerce(value: Any, target_type: type) -> Any:
    """Convert a value (possibly a CLI string) to the field's declared type."""
    if target_type is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "on"}:
                return True
            if lowered in {"0", "false", "no", "off"}:
                return False
        raise ValueError(f"cannot interpret {value!r} as bool")
    if target_type in (int, float, str):
        return target_type(value)
    return value


def _field_types(obj: Any) -> dict[str, Any]:
    import typing

    hints = typing.get_type_hints(type(obj))
    return {f.name: hints[f.name] for f in dataclasses.fields(obj)}


def apply_overrides(obj: Any, data: dict[str, Any], prefix: str = "") -> None:
    """Recursively apply a nested dict onto a dataclass instance (in place).

    Unknown keys raise ``KeyError`` so typos in config.toml are caught.
    """
    types = _field_types(obj)
    for key, value in data.items():
        if key not in types:
            raise KeyError(f"unknown config key: {prefix}{key}")
        current = getattr(obj, key)
        if dataclasses.is_dataclass(current):
            if not isinstance(value, dict):
                raise TypeError(f"config section {prefix}{key} must be a table")
            apply_overrides(current, value, prefix=f"{prefix}{key}.")
        else:
            setattr(obj, key, _coerce(value, types[key]))


def parse_set_args(items: list[str]) -> dict[str, Any]:
    """Turn ``["camera.fps=60", "display.mirror=false"]`` into a nested dict."""
    out: dict[str, Any] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--set expects key=value, got {item!r}")
        dotted, value = item.split("=", 1)
        parts = dotted.strip().split(".")
        node = out
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return out


def load_config(path: str | Path | None = None, overrides: list[str] | None = None) -> Config:
    """Build a Config from defaults, an optional TOML file, and ``key=value`` overrides."""
    cfg = Config()
    if path is not None:
        with open(path, "rb") as fh:
            apply_overrides(cfg, tomllib.load(fh))
    if overrides:
        apply_overrides(cfg, parse_set_args(overrides))
    return cfg
