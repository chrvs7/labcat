import logging
from dataclasses import dataclass
from urllib.parse import quote

import apprise

from labcat.checks.base import Status
from labcat.config import ConfigError, Target

log = logging.getLogger(__name__)

MIN_RANK = {"warn": Status.WARN.rank, "crit": Status.CRIT.rank}
COLORS = {
    Status.OK: apprise.NotifyType.SUCCESS,
    Status.WARN: apprise.NotifyType.WARNING,
    Status.CRIT: apprise.NotifyType.FAILURE,
}
ASSET = apprise.AppriseAsset(
    app_id="labcat", app_desc="labcat", app_url="https://github.com/chrvs7/labcat"
)


@dataclass
class Note:
    title: str
    body: str
    host: str
    # None is plain info, blue on discord
    color: Status | None = None

    def render(self, markdown: bool) -> str:
        if markdown:
            # -# is discord's small grey subtext
            return f"{self.body}\n-# {self.host}"
        return f"{self.body}\n({self.host})"


@dataclass
class _Destination:
    name: str
    min_rank: int
    service: apprise.Apprise
    markdown: bool
    # same target with a mention, used for CRIT
    loud: apprise.Apprise | None = None


def with_defaults(url: str) -> str:
    # discord only does colored embeds in markdown mode. avatar=no keeps the
    # webhook's own name and picture
    plugin = apprise.Apprise.instantiate(url)
    if plugin is None or plugin.service_name != "Discord" or "format=" in url:
        return url
    return f"{url}{'&' if '?' in url else '?'}format=markdown&avatar=no"


class Notifier:
    def __init__(self, targets: list[Target]) -> None:
        self._destinations = []
        for i, target in enumerate(targets, start=1):
            url = with_defaults(target.url)
            plugin = apprise.Apprise.instantiate(url, asset=ASSET)
            if plugin is None:
                raise ConfigError(f"notify target {i} is not a URL apprise understands")
            service = apprise.Apprise(asset=ASSET)
            service.add(plugin)
            # privacy=True masks tokens
            masked: str = plugin.url(privacy=True)  # type: ignore[no-untyped-call]
            name = f"target {i} ({masked.split('?')[0]})"
            markdown = "format=markdown" in url
            dest = _Destination(name, MIN_RANK[target.min_severity], service, markdown)
            if target.crit_ping and plugin.service_name == "Discord":
                sep = "&" if "?" in url else "?"
                dest.loud = apprise.Apprise(asset=ASSET)
                dest.loud.add(f"{url}{sep}ping={quote(target.crit_ping)}")
            self._destinations.append(dest)

    async def send(self, note: Note, severity: Status) -> None:
        for dest in self._destinations:
            if severity.rank >= dest.min_rank:
                await self._deliver(dest, note)

    async def send_to_all(self, note: Note) -> dict[str, bool]:
        return {dest.name: await self._deliver(dest, note) for dest in self._destinations}

    async def _deliver(self, dest: _Destination, note: Note) -> bool:
        kind = COLORS[note.color] if note.color else apprise.NotifyType.INFO
        body = note.render(dest.markdown)
        ok = bool(await dest.service.async_notify(title=note.title, body=body, notify_type=kind))
        if not ok:
            log.error("could not deliver to %s: %s", dest.name, note.title)
        return ok
