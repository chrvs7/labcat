from pathlib import Path

import pytest
from conftest import Inbox

from labcat.cli import main


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "labcat 0.1.0" in capsys.readouterr().out


def test_test_notify(tmp_path: Path, inbox: Inbox, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(f"host_name: homelab\nnotify:\n  targets:\n    - url: {inbox.url()}\n")
    assert main(["-c", str(config), "test-notify"]) == 0
    assert inbox.messages == ["[homelab] OK test message from labcat"]
    assert "sent" in capsys.readouterr().out


def test_config_error_exit_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-c", str(tmp_path / "missing.yaml"), "test-notify"]) == 2
    assert "not found" in capsys.readouterr().err


def test_init_then_check_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "config.yaml"
    assert main(["-c", str(config), "init"]) == 0
    assert main(["-c", str(config), "init"]) == 1
    assert "already exists" in capsys.readouterr().err
    assert main(["-c", str(config), "check-config"]) == 0
    out = capsys.readouterr().out
    assert "config ok: 0 notify targets" in out
    assert "disk every 300s" in out


def test_check_config_rejects_bad_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("notify:\n  targets:\n    - url: not-a-url\n")
    assert main(["-c", str(config), "check-config"]) == 2
    assert "not a URL apprise understands" in capsys.readouterr().err
