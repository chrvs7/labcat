import os
from pathlib import Path

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import DiskConfig

# Pool-style filesystems don't have a /dev path as their source.
NON_DEV_FILESYSTEMS = {"zfs"}


def discover_mounts(mounts_file: Path = Path("/proc/self/mounts")) -> list[str]:
    found: list[str] = []
    seen_devices: set[str] = set()
    for line in mounts_file.read_text().splitlines():
        device, mountpoint, fstype, options = line.split()[:4]
        if not device.startswith("/dev/") and fstype not in NON_DEV_FILESYSTEMS:
            continue
        # Read-only mounts can't fill up, and snap's squashfs loop mounts
        # always report 100%.
        if "ro" in options.split(","):
            continue
        # Bind mounts show the same device twice; one entry per filesystem.
        if device in seen_devices:
            continue
        mountpoint = mountpoint.replace("\\040", " ")
        # Docker bind mounts single files like /etc/hosts into containers.
        if not os.path.isdir(mountpoint):
            continue
        seen_devices.add(device)
        found.append(mountpoint)
    return found


def usage_percent(path: str) -> float:
    st = os.statvfs(path)
    used = st.f_blocks - st.f_bfree
    total = used + st.f_bavail
    # Same math as df: reserved root blocks count as unavailable.
    return 100.0 * used / total if total else 0.0


class DiskCheck(Check):
    name = "disk"

    def __init__(self, config: DiskConfig) -> None:
        self.config = config
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        mounts = discover_mounts() if self.config.mounts == "auto" else self.config.mounts
        return [self.check_mount(m) for m in mounts]

    def check_mount(self, mount: str) -> CheckResult:
        key = f"disk.{mount}"
        if not os.path.ismount(mount):
            # Usually a drive that dropped off: the directory is still there
            # and now quietly fills up the root filesystem instead.
            return CheckResult(key, Status.CRIT, None, f"disk {mount} is not mounted")
        pct = usage_percent(mount)
        cfg = self.config
        if pct >= cfg.crit:
            status, note = Status.CRIT, f" (crit {cfg.crit:g}%)"
        elif pct >= cfg.warn:
            status, note = Status.WARN, f" (warn {cfg.warn:g}%)"
        else:
            status, note = Status.OK, ""
        return CheckResult(key, status, round(pct, 1), f"disk {mount} at {pct:.0f}%{note}")
