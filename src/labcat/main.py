import asyncio
import fnmatch
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta

import httpx
import psutil

from labcat.checks.base import Check, CheckResult, Status, utcnow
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
from labcat.cron import Cron
from labcat.notify.notifier import Note, Notifier
from labcat.plugins import load_plugins
from labcat.scheduler import Scheduler
from labcat.state import StateEngine, label
from labcat.store import Store
from labcat.summary import build_summary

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
    checks += load_plugins(cfg.plugins)
    return checks


PRUNE_EVERY = timedelta(hours=6)


class Agent:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.store: Store | None = None
        self.notifier = Notifier(config.notify.targets)
        self.state = StateEngine(
            config.host_name,
            config.notify.fail_threshold,
            timedelta(minutes=config.notify.cooldown_minutes),
        )

    async def handle(self, check: Check, results: list[CheckResult]) -> None:
        alerts = self.state.process(check.name, results)
        for alert in alerts:
            if self.muted(alert.key):
                log.info("muted alert: %s", alert.text)
                continue
            log.warning("alert: %s", alert.text)
            note = Note(
                title=f"{alert.status} {label(alert.key)}",
                body=alert.detail,
                host=self.config.host_name,
                color=alert.status,
            )
            await self.notifier.send(note, alert.route_status)
        if self.store is None:
            return
        # don't let a full disk stop alerts
        try:
            await self.store.record(results)
            for alert in alerts:
                await self.store.record_alert(alert)
        except sqlite3.Error as e:
            log.error("could not write history: %s", e)

    def muted(self, key: str) -> bool:
        return any(fnmatch.fnmatchcase(key, p) for p in self.config.notify.mute)

    async def prune_loop(self, store: Store) -> None:
        keep = timedelta(days=self.config.history.retention_days)
        while True:
            try:
                removed = await store.prune(utcnow() - keep)
                log.info("pruned %d results older than %d days", removed, keep.days)
            except sqlite3.Error as e:
                log.error("could not prune history: %s", e)
            await asyncio.sleep(PRUNE_EVERY.total_seconds())

    async def heartbeat_loop(self, url: str) -> None:
        async with httpx.AsyncClient(timeout=10) as client:
            while True:
                try:
                    response = await client.get(url)
                    response.raise_for_status()
                except httpx.HTTPError as e:
                    log.error("heartbeat failed: %s", e)
                await asyncio.sleep(self.config.heartbeat.interval)

    async def summary_loop(self, store: Store) -> None:
        cron = Cron(self.config.notify.summary.cron)
        while True:
            # wake once a minute
            now = datetime.now().astimezone()
            await asyncio.sleep(60 - now.second - now.microsecond / 1e6 + 0.5)
            now = datetime.now().astimezone().replace(second=0, microsecond=0)
            if not cron.matches(now):
                continue
            since = cron.previous(now) or now - timedelta(days=7)
            uptime = utcnow() - datetime.fromtimestamp(psutil.boot_time()).astimezone()
            try:
                text = await build_summary(store, since, now, uptime)
            except sqlite3.Error as e:
                log.error("could not build summary: %s", e)
                continue
            log.info("sending summary")
            # route as warn so crit-only targets skip it
            title, _, body = text.partition("\n")
            note = Note(title=title, body=body, host=self.config.host_name)
            await self.notifier.send(note, Status.WARN)

    async def run(self) -> None:
        checks = build_checks(self.config)
        if not checks:
            log.warning("no checks enabled, nothing to do")
            return
        log.info("running %d checks: %s", len(checks), ", ".join(c.name for c in checks))
        if not self.config.notify.targets:
            log.warning("no notify targets configured, alerts will only show up in this log")
        if self.config.history.enabled:
            self.store = await Store.open(self.config.history.path)
            if closed := await self.store.close_orphans(utcnow()):
                log.info("closed %d incidents left open by the last run", closed)
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(Scheduler(checks, self.handle).run())
                if self.config.heartbeat.url:
                    group.create_task(self.heartbeat_loop(self.config.heartbeat.url))
                if self.store:
                    group.create_task(self.prune_loop(self.store))
                    if self.config.notify.summary.enabled:
                        group.create_task(self.summary_loop(self.store))
        finally:
            if self.store:
                await self.store.close()
