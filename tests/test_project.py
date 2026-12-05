"""T-01: project skeleton acceptance tests."""

import subprocess
import sys

from arm.tryon.cli import main


def test_cli_help_returns_zero():
    result = subprocess.run(
        [sys.executable, "-m", "arm.tryon.cli", "--help"], capture_output=True, text=True
    )
    assert result.returncode == 0
    assert "arm-tryon" in result.stdout


def test_cli_print_config(capsys):
    assert main(["--print-config", "--set", "camera.fps=60"]) == 0
    assert '"fps": 60' in capsys.readouterr().out
