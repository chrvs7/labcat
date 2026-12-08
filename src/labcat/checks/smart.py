import json
import shutil
from typing import Any

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import SmartConfig
from labcat.process import CommandError, run_command

# smartctl's exit code is a bitmask. Bits 0 and 1 mean it couldn't talk to the
# drive at all; the higher bits describe drive health, which we read from the
# JSON instead.
EXIT_NO_DATA = 0b11

REALLOCATED = 5
PENDING = 197
OFFLINE_UNCORRECTABLE = 198


def attribute(data: dict[str, Any], attr_id: int) -> int | None:
    for attr in data.get("ata_smart_attributes", {}).get("table", []):
        if attr["id"] == attr_id:
            return int(attr["raw"]["value"])
    return None


def evaluate(device: str, data: dict[str, Any], config: SmartConfig) -> CheckResult:
    name = device.removeprefix("/dev/")
    key = f"smart.{name}"
    prefix = f"smart {name}"
    nvme = data.get("device", {}).get("protocol") == "NVMe"
    problems: list[tuple[Status, str]] = []

    if data.get("smart_status", {}).get("passed") is False:
        problems.append((Status.CRIT, "failed its own health check"))

    if nvme:
        log = data.get("nvme_smart_health_information_log", {})
        if log.get("critical_warning"):
            problems.append((Status.CRIT, f"critical warning {log['critical_warning']:#x}"))
        spare, spare_min = log.get("available_spare"), log.get("available_spare_threshold")
        if spare is not None and spare_min is not None and spare < spare_min:
            problems.append((Status.CRIT, f"spare at {spare}% (min {spare_min}%)"))
        if log.get("media_errors"):
            problems.append((Status.WARN, f"{log['media_errors']} media errors"))
        if log.get("percentage_used", 0) >= 90:
            problems.append((Status.WARN, f"{log['percentage_used']}% of rated life used"))
    else:
        # Pending and uncorrectable sectors are data the drive couldn't read
        # back. Reallocated ones were already moved, so they're an early warning.
        for attr_id, label in ((PENDING, "pending"), (OFFLINE_UNCORRECTABLE, "uncorrectable")):
            count = attribute(data, attr_id)
            if count:
                problems.append((Status.CRIT, f"{count} {label} sectors"))
        reallocated = attribute(data, REALLOCATED)
        if reallocated:
            problems.append((Status.WARN, f"{reallocated} reallocated sectors"))

    temp = data.get("temperature", {}).get("current")
    if temp is not None:
        warn, crit = (
            (config.nvme_temp_warn, config.nvme_temp_crit)
            if nvme
            else (config.temp_warn, config.temp_crit)
        )
        if temp >= crit:
            problems.append((Status.CRIT, f"at {temp}C (crit {crit}C)"))
        elif temp >= warn:
            problems.append((Status.WARN, f"at {temp}C (warn {warn}C)"))

    if not problems:
        note = f", {temp}C" if temp is not None else ""
        return CheckResult(key, Status.OK, temp, f"{prefix} healthy{note}")
    worst = max((status for status, _ in problems), key=lambda s: s.rank)
    return CheckResult(key, worst, temp, f"{prefix} {', '.join(m for _, m in problems)}")


def smartctl_available() -> bool:
    return shutil.which("smartctl") is not None


class SmartCheck(Check):
    name = "smart"

    def __init__(self, config: SmartConfig, smartctl: str = "smartctl") -> None:
        self.config = config
        self.interval = config.interval
        self.smartctl = smartctl

    async def run(self) -> list[CheckResult]:
        try:
            devices = self.config.devices
            if devices == "auto":
                devices = await self.scan()
            if not devices:
                return [CheckResult("smart", Status.UNKNOWN, None, "no SMART devices found")]
            return [await self.check_device(d) for d in devices]
        except CommandError as e:
            return [CheckResult("smart", Status.UNKNOWN, None, str(e))]

    async def scan(self) -> list[str]:
        done = await run_command([self.smartctl, "--scan-open", "--json"], self.config.timeout)
        return [d["name"] for d in json.loads(done.stdout).get("devices", [])]

    async def check_device(self, device: str) -> CheckResult:
        argv = [self.smartctl, "--json", "-a", device]
        done = await run_command(argv, self.config.timeout)
        key = f"smart.{device.removeprefix('/dev/')}"
        try:
            data = json.loads(done.stdout)
        except json.JSONDecodeError:
            msg = f"smartctl gave no JSON for {device} (exit code {done.returncode})"
            return CheckResult(key, Status.UNKNOWN, None, msg)
        messages = data.get("smartctl", {}).get("messages", [])
        reason = messages[0]["string"] if messages else f"smartctl exit code {done.returncode}"
        if done.returncode & EXIT_NO_DATA:
            return CheckResult(key, Status.UNKNOWN, None, f"{device}: {reason}")
        # Exit code 4 can mean the health read itself failed (NVMe without
        # CAP_SYS_ADMIN, for one). Without health data, "healthy" would be a lie.
        if "smart_status" not in data:
            return CheckResult(key, Status.UNKNOWN, None, f"{device}: {reason}")
        return evaluate(device, data, self.config)
