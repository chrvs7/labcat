import re

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import PingConfig
from labcat.process import CommandError, run_command

# iputils says "3 received", busybox says "3 packets received".
SUMMARY = re.compile(r"(\d+) packets transmitted, (\d+)(?: packets)? received")
# "rtt min/avg/max/mdev = ..." on iputils, "round-trip min/avg/max = ..." on busybox
RTT = re.compile(r"= [\d.]+/([\d.]+)/")


def parse_ping(output: str) -> tuple[float, float | None] | None:
    """Returns (loss percent, average rtt in ms), or None if it isn't ping output."""
    summary = SUMMARY.search(output)
    if not summary:
        return None
    sent, received = int(summary.group(1)), int(summary.group(2))
    loss = 100.0 * (sent - received) / sent if sent else 100.0
    rtt = RTT.search(output)
    return loss, float(rtt.group(1)) if rtt else None


class PingCheck(Check):
    def __init__(self, config: PingConfig) -> None:
        self.config = config
        self.name = f"ping.{config.name}"
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        cfg = self.config
        argv = ["ping", "-n", "-c", str(cfg.count), "-W", "2", cfg.host]
        try:
            done = await run_command(argv, timeout=cfg.count * 2 + 5)
        except CommandError as e:
            return [CheckResult(self.name, Status.UNKNOWN, None, str(e))]
        return [self.evaluate(done.stdout, done.stderr)]

    def evaluate(self, stdout: str, stderr: str) -> CheckResult:
        cfg = self.config
        prefix = f"ping {cfg.name}"
        parsed = parse_ping(stdout)
        if parsed is None:
            # Usually DNS: "ping: nas.lan: Name or service not known"
            error = stderr.strip().splitlines()[-1] if stderr.strip() else "no output"
            return CheckResult(self.name, Status.CRIT, None, f"{prefix} failed: {error}")
        loss, rtt = parsed
        if rtt is None or loss >= 100:
            return CheckResult(self.name, Status.CRIT, 100, f"{prefix} {cfg.host} unreachable")
        if loss >= cfg.warn_loss:
            msg = f"{prefix} {loss:.0f}% packet loss (warn {cfg.warn_loss:g}%)"
            return CheckResult(self.name, Status.WARN, rtt, msg)
        if cfg.warn_ms and rtt >= cfg.warn_ms:
            msg = f"{prefix} slow: {rtt:g}ms (warn {cfg.warn_ms:g}ms)"
            return CheckResult(self.name, Status.WARN, rtt, msg)
        return CheckResult(self.name, Status.OK, rtt, f"{prefix} {rtt:g}ms, {loss:.0f}% loss")
