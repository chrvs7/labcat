import logging
from collections.abc import Callable
from datetime import timedelta

from labcat.checks.base import Check, CheckResult
from labcat.checks.command import CommandCheck
from labcat.checks.disk import DiskCheck
from labcat.checks.docker import DockerCheck, docker_reachable
from labcat.checks.http import HttpCheck
from labcat.checks.jellyfin import JellyfinCheck
from labcat.checks.ping import PingCheck
from labcat.checks.pm2 import Pm2Check, pm2_available
from labcat.checks.raid import RaidCheck, has_arrays
from labcat.checks.smart import SmartCheck, smartctl_available
from labcat.checks.system import SystemCheck
from labcat.checks.systemd import SystemdCheck, systemd_available
from labcat.checks.tailscale import TailscaleCheck, tailscale_available
from labcat.checks.tcp import TcpCheck
from labcat.checks.wireguard import WireguardCheck, wg_available
from labcat.config import Config, Enabled
from labcat.notify.notifier import Notifier
from labcat.scheduler import Scheduler
from labcat.state import StateEngine

log = logging.getLogger(__name__)


def wanted(name: str, enabled: Enabled, available: Callable[[], bool], reason: str) -> bool:
    if enabled == "auto":
        if available():
            return True
        log.info("skipping %s check: %s", name, reason)
        return False
    return enabled


def build_checks(config: Config) -> list[Check]:
    cfg = config.checks
    checks: list[Check] = []
    if cfg.disk.enabled:
        checks.append(DiskCheck(cfg.disk))
    if cfg.system.enabled:
        checks.append(SystemCheck(cfg.system))
    if wanted("raid", cfg.raid.enabled, has_arrays, "no md arrays in /proc/mdstat"):
        checks.append(RaidCheck(cfg.raid))
    if wanted("smart", cfg.smart.enabled, smartctl_available, "smartctl not installed"):
        checks.append(SmartCheck(cfg.smart))
    docker = cfg.docker
    if wanted(
        "docker",
        docker.enabled,
        lambda: docker_reachable(docker.host),
        f"{docker.host} not reachable",
    ):
        checks.append(DockerCheck(docker))
    pm2 = cfg.pm2
    if wanted("pm2", pm2.enabled, lambda: pm2_available(pm2.bin), f"{pm2.bin} not found"):
        checks.append(Pm2Check(pm2))
    if wanted("systemd", cfg.systemd.enabled, systemd_available, "systemd isn't running"):
        checks.append(SystemdCheck(cfg.systemd))
    ts = cfg.tailscale
    if wanted("tailscale", ts.enabled, tailscale_available, "tailscale not installed"):
        checks.append(TailscaleCheck(ts))
    if wanted("wireguard", cfg.wireguard.enabled, wg_available, "wg not installed"):
        checks.append(WireguardCheck(cfg.wireguard))
    checks += [HttpCheck(c) for c in cfg.http]
    checks += [TcpCheck(c) for c in cfg.tcp]
    checks += [PingCheck(c) for c in cfg.ping]
    checks += [CommandCheck(c) for c in cfg.command]
    checks += [JellyfinCheck(c) for c in cfg.jellyfin]
    if cfg.minecraft:
        try:
            from labcat.checks.minecraft import MinecraftCheck
        except ImportError:
            log.error("skipping minecraft checks: install labcat[minecraft] for them")
        else:
            checks += [MinecraftCheck(c) for c in cfg.minecraft]
    return checks


class Agent:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.notifier = Notifier(config.notify.targets)
        self.state = StateEngine(
            config.host_name,
            config.notify.fail_threshold,
            timedelta(minutes=config.notify.cooldown_minutes),
        )

    async def handle(self, check: Check, results: list[CheckResult]) -> None:
        for alert in self.state.process(check.name, results):
            log.warning("alert: %s", alert.text)
            await self.notifier.send(alert.text, alert.route_status)

    async def run(self) -> None:
        checks = build_checks(self.config)
        if not checks:
            log.warning("no checks enabled, nothing to do")
            return
        log.info("running %d checks: %s", len(checks), ", ".join(c.name for c in checks))
        await Scheduler(checks, self.handle).run()
