import json
import shutil
from datetime import datetime, timedelta
from typing import Any

from labcat.checks.base import Check, CheckResult, Status, utcnow
from labcat.config import TailscaleConfig
from labcat.process import CommandError, run_command
from labcat.state import format_duration

TIMEOUT = 15


def parse_time(value: str | None) -> datetime | None:
    # Tailscale uses Go's zero time for "never".
    if not value or value.startswith("0001-"):
        return None
    return datetime.fromisoformat(value)


def evaluate_self(status: dict[str, Any], cfg: TailscaleConfig, now: datetime) -> CheckResult:
    state = status["BackendState"]
    if state != "Running":
        # NeedsLogin is what you get after the node key expires.
        return CheckResult("tailscale", Status.CRIT, None, f"tailscale is {state}")
    expiry = parse_time(status["Self"].get("KeyExpiry"))
    if expiry and expiry - now < timedelta(days=cfg.key_expiry_days):
        when = f"expires in {format_duration(expiry - now)}" if expiry > now else "has expired"
        msg = f"tailscale node key {when}, re-auth or disable key expiry"
        return CheckResult("tailscale", Status.WARN, None, msg)
    health = status.get("Health") or []
    if health:
        return CheckResult("tailscale", Status.WARN, len(health), f"tailscale health: {health[0]}")
    return CheckResult("tailscale", Status.OK, None, "tailscale running")


def evaluate_peers(
    status: dict[str, Any], cfg: TailscaleConfig, now: datetime
) -> list[CheckResult]:
    by_name = {p["HostName"]: p for p in (status.get("Peer") or {}).values()}
    results = []
    for name in cfg.peers:
        key = f"tailscale.{name}"
        peer = by_name.get(name)
        if peer is None:
            results.append(CheckResult(key, Status.CRIT, None, f"tailscale {name} not in tailnet"))
        elif peer["Online"]:
            results.append(CheckResult(key, Status.OK, None, f"tailscale {name} online"))
        else:
            seen = parse_time(peer.get("LastSeen"))
            ago = f", last seen {format_duration(now - seen)} ago" if seen else ""
            results.append(CheckResult(key, Status.CRIT, None, f"tailscale {name} offline{ago}"))
    return results


def tailscale_available() -> bool:
    return shutil.which("tailscale") is not None


class TailscaleCheck(Check):
    name = "tailscale"

    def __init__(self, config: TailscaleConfig) -> None:
        self.config = config
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        try:
            done = await run_command(["tailscale", "status", "--json"], TIMEOUT)
            status = json.loads(done.stdout)
        except CommandError as e:
            return [CheckResult("tailscale", Status.UNKNOWN, None, str(e))]
        except json.JSONDecodeError:
            # tailscaled not running: the CLI prints an error instead of JSON.
            error = (done.stderr.strip() or done.stdout.strip())[:200]
            return [CheckResult("tailscale", Status.CRIT, None, f"tailscale: {error}")]
        now = utcnow()
        return [evaluate_self(status, self.config, now), *evaluate_peers(status, self.config, now)]
