import re
from dataclasses import dataclass, field
from pathlib import Path

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import RaidConfig

MDSTAT = Path("/proc/mdstat")

ARRAY_LINE = re.compile(r"^(md\S+) : (\S+)(?: \((?:auto-)?read-only\))?(?: (\S+))? ?(.*)$")
DISK_COUNT = re.compile(r"\[(\d+)/(\d+)\] \[([U_]+)\]")
PROGRESS = re.compile(r"(recovery|resync|reshape|check|repair) =\s*([\d.]+)%")


@dataclass
class Array:
    name: str
    state: str
    level: str
    members: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    expected: int | None = None
    active: int | None = None
    action: str | None = None
    progress: float | None = None


def parse_mdstat(text: str) -> list[Array]:
    arrays: list[Array] = []
    current: Array | None = None
    for line in text.splitlines():
        match = ARRAY_LINE.match(line)
        if match:
            name, state, level, devices = match.groups()
            # Inactive arrays don't list a level, so the first device lands there.
            if state == "inactive" and level and "[" in level:
                devices = f"{level} {devices}"
                level = ""
            current = Array(name, state, level or "")
            for dev in devices.split():
                disk = dev.split("[")[0]
                if dev.endswith("(F)"):
                    current.failed.append(disk)
                elif not dev.endswith("(S)"):
                    current.members.append(disk)
            arrays.append(current)
            continue
        if current is None:
            continue
        if count := DISK_COUNT.search(line):
            current.expected, current.active = int(count.group(1)), int(count.group(2))
        if progress := PROGRESS.search(line):
            current.action, current.progress = progress.group(1), float(progress.group(2))
    return arrays


def evaluate(array: Array) -> CheckResult:
    key = f"raid.{array.name}"
    prefix = f"raid {array.name}"
    if array.state != "active":
        return CheckResult(key, Status.CRIT, None, f"{prefix} is {array.state}")

    missing = 0
    if array.expected is not None and array.active is not None:
        missing = array.expected - array.active
    rebuilding = array.action in ("recovery", "resync", "reshape")
    progress = f" {array.action} {array.progress:g}%" if array.progress is not None else ""

    if missing:
        detail = f"failed: {', '.join(array.failed)}" if array.failed else "disk missing"
        note = f", {array.action} {array.progress:g}%" if rebuilding else ""
        msg = f"{prefix} degraded ({array.active}/{array.expected} disks), {detail}{note}"
        return CheckResult(key, Status.CRIT, missing, msg)
    if rebuilding:
        return CheckResult(key, Status.WARN, 0, f"{prefix} clean but{progress}")
    # A scheduled check/repair is normal maintenance, not a problem.
    suffix = f",{progress}" if progress else ""
    return CheckResult(key, Status.OK, 0, f"{prefix} clean{suffix}")


def has_arrays(path: Path = MDSTAT) -> bool:
    try:
        return bool(parse_mdstat(path.read_text()))
    except FileNotFoundError:
        return False


class RaidCheck(Check):
    name = "raid"

    def __init__(self, config: RaidConfig, path: Path = MDSTAT) -> None:
        self.interval = config.interval
        self.path = path

    async def run(self) -> list[CheckResult]:
        try:
            text = self.path.read_text()
        except FileNotFoundError:
            return [CheckResult("raid", Status.UNKNOWN, None, f"{self.path} not found")]
        arrays = parse_mdstat(text)
        if not arrays:
            return [CheckResult("raid", Status.UNKNOWN, None, "no md arrays found")]
        return [evaluate(a) for a in arrays]
