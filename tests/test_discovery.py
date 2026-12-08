from pathlib import Path

from labcat.config import load_config
from labcat.discovery import Host, discover, render


def test_rendered_config_loads(tmp_path: Path) -> None:
    host = Host(
        name="nas",
        mounts=["/", "/mnt/my media"],
        arrays=["md0"],
        smart_devices=["/dev/sda", "/dev/nvme0"],
        containers=["jellyfin"],
        pm2=False,
        systemd=True,
        ports=[(22, "port-22"), (8096, "jellyfin-8096")],
    )
    path = tmp_path / "config.yaml"
    path.write_text(render(host))
    config = load_config(path)
    checks = config.checks
    assert config.host_name == "nas"
    assert checks.disk.mounts == ["/", "/mnt/my media"]
    assert checks.raid.enabled is True
    assert checks.smart.devices == ["/dev/sda", "/dev/nvme0"]
    assert (checks.docker.enabled, checks.pm2.enabled, checks.wireguard.enabled) == (
        True,
        False,
        False,
    )
    assert [(t.name, t.port) for t in checks.tcp] == [("port-22", 22), ("jellyfin-8096", 8096)]


def test_bare_vm(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(render(Host(name="vm", mounts=["/"])))
    checks = load_config(path).checks
    assert checks.disk.mounts == ["/"]
    assert checks.smart.enabled is False
    assert checks.docker.enabled is False
    assert checks.tcp == []


def test_discover_this_host() -> None:
    host = discover()
    assert "/" in host.mounts
    assert all(0 < port < 32768 for port, _ in host.ports)


def test_container_without_mounts(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    text = render(Host(name="box"))
    assert "enabled: false  # not running" in text
    path.write_text(text)
    assert load_config(path).checks.disk.enabled is False
