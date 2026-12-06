import pytest

from arm.config import Config, load_config, parse_set_args


def test_defaults():
    cfg = Config()
    assert cfg.bridge.host == "127.0.0.1"  # pose data stays on this machine
    assert cfg.camera.fps == 30


def test_toml_then_cli_override(tmp_path):
    toml = tmp_path / "config.toml"
    toml.write_text('assets_dir = "x"\n[camera]\nfps = 25\nhfov_deg = 70\n')
    cfg = load_config(toml, ["camera.fps=60", "bridge.labels=false"])
    assert cfg.assets_dir == "x"
    assert cfg.camera.fps == 60  # CLI wins over toml
    assert cfg.camera.hfov_deg == 70.0
    assert cfg.bridge.labels is False


def test_unknown_key_rejected(tmp_path):
    toml = tmp_path / "config.toml"
    toml.write_text("[camera]\nfsp = 25\n")
    with pytest.raises(KeyError):
        load_config(toml)


def test_parse_set_args_nested():
    assert parse_set_args(["a.b.c=1"]) == {"a": {"b": {"c": "1"}}}
    with pytest.raises(ValueError):
        parse_set_args(["novalue"])
