from pathlib import Path

import pytest

from labcat.config import ConfigError, load_config


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text)
    return path


def test_empty_file_gives_defaults(tmp_path: Path) -> None:
    cfg = load_config(write(tmp_path, ""))
    assert cfg.notify.fail_threshold == 2
    assert cfg.notify.cooldown_minutes == 30
    assert cfg.notify.targets == []


def test_env_vars_are_expanded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOOK", "json://example.invalid/hook")
    cfg = load_config(write(tmp_path, "notify:\n  targets:\n    - url: ${HOOK}\n"))
    assert cfg.notify.targets[0].url == "json://example.invalid/hook"
    assert cfg.notify.targets[0].min_severity == "warn"


def test_missing_env_var_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOPE_NOT_SET", raising=False)
    with pytest.raises(ConfigError, match="NOPE_NOT_SET"):
        load_config(write(tmp_path, "host_name: ${NOPE_NOT_SET}\n"))


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"notify\.cooldown"):
        load_config(write(tmp_path, "notify:\n  cooldown: 5\n"))


def test_bad_severity_is_rejected(tmp_path: Path) -> None:
    text = "notify:\n  targets:\n    - url: x\n      min_severity: loud\n"
    with pytest.raises(ConfigError, match="min_severity"):
        load_config(write(tmp_path, text))


def test_invalid_yaml(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(write(tmp_path, "notify: [unclosed\n"))


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_duplicate_check_names(tmp_path: Path) -> None:
    text = (
        "checks:\n  tcp:\n"
        "    - {name: mc, host: localhost, port: 25565}\n"
        "    - {name: mc, host: localhost, port: 25566}\n"
    )
    with pytest.raises(ConfigError, match="duplicate tcp check names: mc"):
        load_config(write(tmp_path, text))


def test_docker_host_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKER_HOST", "tcp://docker-proxy:2375")
    assert load_config(write(tmp_path, "")).checks.docker.host == "tcp://docker-proxy:2375"
    monkeypatch.delenv("DOCKER_HOST")
    assert load_config(write(tmp_path, "")).checks.docker.host == "unix:///var/run/docker.sock"


def test_bad_summary_cron(tmp_path: Path) -> None:
    path = write(tmp_path, "notify:\n  summary:\n    enabled: true\n    cron: '0 18 * *'\n")
    with pytest.raises(ConfigError, match="cron needs 5 fields"):
        load_config(path)


def test_summary_needs_history(tmp_path: Path) -> None:
    text = "history:\n  enabled: false\nnotify:\n  summary:\n    enabled: true\n"
    with pytest.raises(ConfigError, match="history must be enabled"):
        load_config(write(tmp_path, text))


def test_example_config_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "discord://1/token")
    monkeypatch.setenv("NTFY_URL", "ntfy://alerts")
    config = load_config(Path(__file__).parent.parent / "config.example.yaml")
    assert [t.min_severity for t in config.notify.targets] == ["warn", "crit"]
    assert config.checks.tcp[0].port == 25565
