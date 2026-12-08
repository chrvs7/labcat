import logging
from dataclasses import dataclass

import apprise

from labcat.checks.base import Status
from labcat.config import ConfigError, Target

log = logging.getLogger(__name__)

MIN_RANK = {"warn": Status.WARN.rank, "crit": Status.CRIT.rank}


@dataclass
class _Destination:
    name: str
    min_rank: int
    service: apprise.Apprise


class Notifier:
    def __init__(self, targets: list[Target]) -> None:
        self._destinations = []
        for i, target in enumerate(targets, start=1):
            plugin = apprise.Apprise.instantiate(target.url)
            if plugin is None:
                raise ConfigError(f"notify target {i} is not a URL apprise understands")
            service = apprise.Apprise()
            service.add(plugin)
            # privacy=True masks tokens, so the name is safe to log.
            masked: str = plugin.url(privacy=True)  # type: ignore[no-untyped-call]
            name = f"target {i} ({masked.split('?')[0]})"
            self._destinations.append(_Destination(name, MIN_RANK[target.min_severity], service))

    async def send(self, text: str, severity: Status) -> None:
        for dest in self._destinations:
            if severity.rank >= dest.min_rank:
                await self._deliver(dest, text)

    async def send_to_all(self, text: str) -> dict[str, bool]:
        return {dest.name: await self._deliver(dest, text) for dest in self._destinations}

    async def _deliver(self, dest: _Destination, text: str) -> bool:
        ok = bool(await dest.service.async_notify(body=text))
        if not ok:
            log.error("could not deliver to %s: %s", dest.name, text)
        return ok
