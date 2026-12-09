import os
from pathlib import Path

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import DiskConfig, MountConfig

# zfs pools don't have a /dev source
NON_DEV_FILESYSTEMS = {"zfs"}


def discover_mounts(mounts_file: Path = Path("/proc/self/mounts")) -> list[str]:
    found: list[str] = []
    seen_devices: set[str] = set()
    for line in mounts_file.read_text().splitlines():
        device, mountpoint, fstype, options = line.split()[:4]
        if not device.startswith("/dev/") and fstype not in NON_DEV_FILESYSTEMS:
            continue
        # skip ro, snap squashfs always reads 100%
        if "ro" in options.split(","):
            continue
        # bind mounts repeat the device
        if device in seen_devices:
            continue
        mountpoint = mountpoint.replace("\\040", " ")
        # docker bind mounts files like /etc/hosts
        if not os.path.isdir(mountpoint):
            continue
        seen_devices.add(device)
        found.append(mountpoint)
    return found


def usage_percent(path: str) -> float:
    st = os.statvfs(path)
    used = st.f_blocks - st.f_bfree
    total = used + st.f_bavail
    # same as df, reserved blocks count as used
    return 100.0 * used / total if total else 0.0


class DiskCheck(Check):
    name = "disk"

    def __init__(self, config: DiskConfig) -> None:
        self.config = config
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        mounts = discover_mounts() if self.config.mounts == "auto" else self.config.mounts
        return [self.check_mount(m) for m in mounts]

    def check_mount(self, entry: str | MountConfig) -> CheckResult:
        if isinstance(entry, str):
            entry = MountConfig(path=entry)
        mount = entry.path
        warn = self.config.warn if entry.warn is None else entry.warn
        crit = self.config.crit if entry.crit is None else entry.crit
        key = f"disk.{mount}"
        if not os.path.ismount(mount):
            # usually a dropped drive, writes now fill up /
            return CheckResult(key, Status.CRIT, None, f"disk {mount} is not mounted")
        pct = usage_percent(mount)
        if pct >= crit:
            status, note = Status.CRIT, f" (crit {crit:g}%)"
        elif pct >= warn:
            status, note = Status.WARN, f" (warn {warn:g}%)"
        else:
            status, note = Status.OK, ""
        return CheckResult(key, status, round(pct, 1), f"disk {mount} at {pct:.0f}%{note}")
