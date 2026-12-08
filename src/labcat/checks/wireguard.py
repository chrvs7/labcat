import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from labcat.checks.base import Check, CheckResult, Status, utcnow
from labcat.config import WireguardConfig
from labcat.process import CommandError, run_command
from labcat.state import format_duration

TIMEOUT = 10


@dataclass
class Peer:
    interface: str
    public_key: str
    endpoint: str
    handshake: datetime | None
    keepalive: bool


def parse_dump(text: str) -> list[Peer]:
    peers = []
    for line in text.splitlines():
        fields = line.split("\t")
        # Interface lines have 5 fields, peer lines have 9.
        if len(fields) != 9:
            continue
        interface, key, _psk, endpoint, _ips, handshake, _rx, _tx, keepalive = fields
        when = datetime.fromtimestamp(int(handshake), UTC) if handshake != "0" else None
        peers.append(Peer(interface, key, endpoint, when, keepalive != "off"))
    return peers


def evaluate(peers: list[Peer], cfg: WireguardConfig, now: datetime) -> list[CheckResult]:
    by_key = {p.public_key: p for p in peers}
    if cfg.peers:
        watched = [(w.name, by_key.get(w.public_key)) for w in cfg.peers]
    else:
        watched = [(f"{p.interface}-{p.public_key[:8]}", p) for p in peers if p.keepalive]

    stale_after = timedelta(minutes=cfg.handshake_minutes)
    results = []
    for name, peer in watched:
        key = f"wireguard.{name}"
        prefix = f"wireguard {name}"
        if peer is None:
            results.append(CheckResult(key, Status.CRIT, None, f"{prefix} not configured"))
        elif peer.handshake is None:
            msg = f"{prefix} has never completed a handshake ({peer.endpoint})"
            results.append(CheckResult(key, Status.CRIT, None, msg))
        else:
            age = now - peer.handshake
            seconds = round(age.total_seconds())
            if age > stale_after:
                msg = f"{prefix} last handshake {format_duration(age)} ago ({peer.endpoint})"
                results.append(CheckResult(key, Status.CRIT, seconds, msg))
            else:
                msg = f"{prefix} up, handshake {format_duration(age)} ago"
                results.append(CheckResult(key, Status.OK, seconds, msg))
    return results


def wg_available() -> bool:
    return shutil.which("wg") is not None


class WireguardCheck(Check):
    name = "wireguard"

    def __init__(self, config: WireguardConfig) -> None:
        self.config = config
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        try:
            done = await run_command(["wg", "show", "all", "dump"], TIMEOUT)
        except CommandError as e:
            return [CheckResult("wireguard", Status.UNKNOWN, None, str(e))]
        if done.returncode:
            # Usually "Operation not permitted": wg needs root or CAP_NET_ADMIN.
            error = done.stderr.strip().splitlines()[-1] if done.stderr.strip() else "no output"
            msg = f"wg show exited {done.returncode}: {error}"
            return [CheckResult("wireguard", Status.UNKNOWN, None, msg)]
        return evaluate(parse_dump(done.stdout), self.config, utcnow())
