import json
from pathlib import Path
from typing import Any

from labcat.checks.base import Status
from labcat.checks.smart import SmartCheck, evaluate
from labcat.config import SmartConfig

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


def check(name: str, device: str = "/dev/sda", **config: Any) -> tuple[Status, str]:
    result = evaluate(device, load(name), SmartConfig(**config))
    return result.status, result.message


def test_healthy_sata_and_nvme() -> None:
    assert check("smart_sata.json") == (Status.OK, "smart sda healthy, 35C")
    assert check("smart_nvme.json", "/dev/nvme0") == (Status.OK, "smart nvme0 healthy, 33C")


def test_pending_sectors_are_crit() -> None:
    assert check("smart_sata_pending.json") == (
        Status.CRIT,
        "smart sda 8 pending sectors, 24 reallocated sectors",
    )


def test_failed_self_assessment() -> None:
    assert check("smart_sata_failed.json") == (Status.CRIT, "smart sda failed its own health check")


def test_nvme_spare_below_threshold() -> None:
    status, message = check("smart_nvme_spare.json", "/dev/nvme0")
    assert status is Status.CRIT
    assert message == (
        "smart nvme0 failed its own health check, critical warning 0x1, spare at 4% (min 10%)"
    )


def test_temperature_thresholds_differ_for_nvme() -> None:
    assert check("smart_sata.json", temp_warn=35) == (Status.WARN, "smart sda at 35C (warn 35C)")
    assert check("smart_sata.json", temp_crit=30)[0] is Status.CRIT
    # 33C NVMe is nowhere near the NVMe limits, even with low disk limits.
    assert check("smart_nvme.json", "/dev/nvme0", temp_warn=30)[0] is Status.OK


def fake_smartctl(tmp_path: Path, exit_code: int, output: str) -> str:
    """A stand-in smartctl that prints saved output, so run() is tested end to end."""
    script = tmp_path / "smartctl"
    (tmp_path / "out").write_text(output)
    script.write_text(f"#!/bin/sh\ncat {tmp_path / 'out'}\nexit {exit_code}\n")
    script.chmod(0o755)
    return str(script)


async def test_scan_then_check(tmp_path: Path) -> None:
    # The scan and per-drive output are both JSON objects, so one file answers both.
    data = load("smart_sata.json") | load("smart_scan.json")
    smartctl = fake_smartctl(tmp_path, 0, json.dumps(data))
    results = await SmartCheck(SmartConfig(), smartctl).run()
    assert [r.check for r in results] == [
        "smart.sda",
        "smart.sdb",
        "smart.sdc",
        "smart.nvme0",
        "smart.nvme1",
    ]


async def test_health_bits_in_exit_code_still_parse(tmp_path: Path) -> None:
    smartctl = fake_smartctl(tmp_path, 64, (FIXTURES / "smart_sata_pending.json").read_text())
    [result] = await SmartCheck(SmartConfig(devices=["/dev/sda"]), smartctl).run()
    assert result.status is Status.CRIT


async def test_cannot_open_device_is_unknown(tmp_path: Path) -> None:
    output = (FIXTURES / "smart_no_device.json").read_text()
    smartctl = fake_smartctl(tmp_path, 2, output)
    [result] = await SmartCheck(SmartConfig(devices=["/dev/sdz"]), smartctl).run()
    assert (result.status, result.message) == (
        Status.UNKNOWN,
        "/dev/sdz: Smartctl open device: /dev/sdz failed: No such device",
    )


async def test_missing_smartctl(tmp_path: Path) -> None:
    [result] = await SmartCheck(SmartConfig(), str(tmp_path / "nope")).run()
    assert result.status is Status.UNKNOWN
    assert result.message.endswith("not found")


async def test_nvme_health_read_denied_is_unknown(tmp_path: Path) -> None:
    output = (FIXTURES / "smart_nvme_no_admin.json").read_text()
    smartctl = fake_smartctl(tmp_path, 4, output)
    [result] = await SmartCheck(SmartConfig(devices=["/dev/nvme0"]), smartctl).run()
    assert (result.status, result.message) == (
        Status.UNKNOWN,
        "/dev/nvme0: Read NVMe SMART/Health Information failed: "
        "NVME_IOCTL_ADMIN_CMD: Permission denied",
    )
