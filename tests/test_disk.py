from pathlib import Path

from labcat.checks.base import Status
from labcat.checks.disk import DiskCheck, discover_mounts
from labcat.config import DiskConfig, MountConfig

FIXTURES = Path(__file__).parent / "fixtures"


def test_discover_skips_pseudo_loop_and_readonly(monkeypatch: object) -> None:
    mounts = discover_mounts(FIXTURES / "proc_mounts.txt")
    # only dirs that exist here pass the isdir check
    assert "/" in mounts
    assert not any(m.startswith("/snap") for m in mounts)
    assert not any(
        m.startswith(("/sys", "/proc", "/run", "/dev", "/var/lib/docker")) for m in mounts
    )


def test_discover_dedupes_bind_mounts(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    mounts = tmp_path / "mounts"
    mounts.write_text(
        f"/dev/sdz1 {a} ext4 rw,relatime 0 0\n"
        f"/dev/sdz1 {b} ext4 rw,relatime 0 0\n"
        "tank/media /nonexistent zfs rw 0 0\n"
    )
    assert discover_mounts(mounts) == [str(a)]


def test_thresholds() -> None:
    result = DiskCheck(DiskConfig(warn=1, crit=100)).check_mount("/")
    assert result.status is Status.WARN
    assert result.message.endswith("(warn 1%)")
    assert result.check == "disk./"


def test_ok_under_warn() -> None:
    result = DiskCheck(DiskConfig(warn=99.9, crit=100)).check_mount("/")
    assert result.status is Status.OK
    assert result.message.startswith("disk / at ")


def test_not_mounted_is_crit(tmp_path: Path) -> None:
    result = DiskCheck(DiskConfig()).check_mount(str(tmp_path))
    assert result.status is Status.CRIT
    assert result.message == f"disk {tmp_path} is not mounted"


def test_mount_overrides_thresholds() -> None:
    cfg = DiskConfig(warn=99.9, crit=100, mounts=["/", {"path": "/", "warn": 1}])
    check = DiskCheck(cfg)
    assert check.check_mount(cfg.mounts[0]).status is Status.OK
    result = check.check_mount(cfg.mounts[1])
    assert result.status is Status.WARN
    assert result.message.endswith("(warn 1%)")


def test_mount_entry_from_yaml_dict() -> None:
    cfg = DiskConfig(mounts=[{"path": "/mnt/media", "crit": 98}])
    assert cfg.mounts == [MountConfig(path="/mnt/media", crit=98)]
