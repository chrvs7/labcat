import shutil
from datetime import datetime
from pathlib import Path

from labcat.checks.base import Check, CheckResult, Status, utcnow
from labcat.config import SystemdConfig
from labcat.process import CommandError, run_command
from labcat.restarts import RestartCounter
from labcat.state import format_duration

TIMEOUT = 20
PROPERTIES = "Id,LoadState,ActiveState,SubState,Result,NRestarts"


def parse_show(text: str) -> dict[str, dict[str, str]]:
    units: dict[str, dict[str, str]] = {}
    for block in text.strip().split("\n\n"):
        props = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "Id" in props:
            units[props["Id"]] = props
    return units


def parse_failed(text: str) -> list[str]:
    return [line.split()[0] for line in text.splitlines() if line.strip()]


def systemd_available() -> bool:
    # systemctl can be installed in a container without systemd running.
    return shutil.which("systemctl") is not None and Path("/run/systemd/system").is_dir()


class SystemdCheck(Check):
    name = "systemd"

    def __init__(self, config: SystemdConfig) -> None:
        self.config = config
        self.interval = config.interval
        self._restarts = RestartCounter()
        # Units that failed but aren't in the config. Keep checking them until
        # they come back, so the recovery gets sent.
        self._failed_seen: set[str] = set()

    async def run(self) -> list[CheckResult]:
        try:
            failed: list[str] = []
            if self.config.any_failed:
                done = await self._systemctl(
                    "list-units", "--state=failed", "--plain", "--no-legend"
                )
                failed = parse_failed(done)
            names = list(dict.fromkeys([*self.config.units, *failed, *sorted(self._failed_seen)]))
            if not names:
                return []
            props = parse_show(await self._systemctl("show", "-p", PROPERTIES, *names))
        except CommandError as e:
            return [CheckResult("systemd", Status.UNKNOWN, None, str(e))]
        return self.evaluate_all(names, props, utcnow())

    async def _systemctl(self, *args: str) -> str:
        done = await run_command(["systemctl", "--no-pager", *args], TIMEOUT)
        if done.returncode:
            raise CommandError(f"systemctl {args[0]} exited {done.returncode}")
        return done.stdout

    def evaluate_all(
        self, names: list[str], props: dict[str, dict[str, str]], now: datetime
    ) -> list[CheckResult]:
        results = []
        for name in names:
            unit = props.get(name) or props.get(f"{name}.service")
            if unit is None:
                msg = f"systemctl show returned nothing for {name}"
                results.append(CheckResult(f"systemd.{name}", Status.UNKNOWN, None, msg))
                continue
            result = self.evaluate(name, unit, now)
            if name not in self.config.units:
                if result.status is Status.OK:
                    self._failed_seen.discard(name)
                else:
                    self._failed_seen.add(name)
            results.append(result)
        return results

    def evaluate(self, name: str, unit: dict[str, str], now: datetime) -> CheckResult:
        key = f"systemd.{name}"
        prefix = f"systemd {name}"
        active, sub = unit["ActiveState"], unit["SubState"]
        listed = name in self.config.units
        # The value is the lifetime total, so history can count restarts over
        # any period. The message talks about the last hour.
        total = int(unit.get("NRestarts", 0))
        restarts, span = self._restarts.update(name, total, now)

        if unit["LoadState"] == "not-found":
            return CheckResult(key, Status.CRIT, None, f"{prefix} not found")
        if active == "failed":
            return CheckResult(key, Status.CRIT, total, f"{prefix} failed ({unit['Result']})")
        if restarts >= self.config.restart_alert:
            msg = f"{prefix} restart loop: {restarts} restarts in {format_duration(span)}"
            return CheckResult(key, Status.CRIT, total, msg)
        if sub == "auto-restart":
            # One restart isn't worth a message; if they keep coming, the restart
            # loop alert fires.
            msg = f"{prefix} restarting after {unit['Result']}"
            return CheckResult(key, Status.OK, total, msg)
        if listed and active != "active":
            return CheckResult(key, Status.CRIT, total, f"{prefix} {active} ({sub})")
        return CheckResult(key, Status.OK, total, f"{prefix} {active} ({sub})")
