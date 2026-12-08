import logging
from datetime import timedelta

from labcat.checks.base import Check, CheckResult
from labcat.checks.disk import DiskCheck
from labcat.config import Config
from labcat.notify.notifier import Notifier
from labcat.scheduler import Scheduler
from labcat.state import StateEngine

log = logging.getLogger(__name__)


def build_checks(config: Config) -> list[Check]:
    cfg = config.checks
    checks: list[Check] = []
    if cfg.disk.enabled:
        checks.append(DiskCheck(cfg.disk))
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
