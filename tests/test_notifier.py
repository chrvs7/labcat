from typing import Any

import pytest
from conftest import Inbox

from labcat.checks.base import Status
from labcat.config import ConfigError, Target
from labcat.notify.notifier import Note, Notifier, with_defaults


def note(title: str, color: Status | None = None) -> Note:
    return Note(title=title, body="at 84% (warn 80%)", host="homelab", color=color)


async def test_routes_by_min_severity(inbox: Inbox) -> None:
    warn_box = Target(url=inbox.url("warn"), min_severity="warn")
    crit_box = Target(url=inbox.url("crit"), min_severity="crit")
    notifier = Notifier([warn_box, crit_box])

    await notifier.send(note("WARN disk /", Status.WARN), Status.WARN)
    assert inbox.titles == ["WARN disk /"]
    assert inbox.messages == ["at 84% (warn 80%)\n(homelab)"]

    await notifier.send(note("CRIT disk /", Status.CRIT), Status.CRIT)
    assert inbox.titles[1:] == ["CRIT disk /"] * 2


async def test_send_to_all_reports_each_target(inbox: Inbox) -> None:
    dead = Target(url="json://127.0.0.1:9/nobody", min_severity="crit")
    notifier = Notifier([Target(url=inbox.url()), dead])
    results = await notifier.send_to_all(note("test message"))
    assert list(results.values()) == [True, False]
    assert inbox.titles == ["test message"]


def test_discord_gets_embeds() -> None:
    url = "https://discord.com/api/webhooks/1/abc"
    assert with_defaults(url) == f"{url}?format=markdown&avatar=no"
    # an explicit format wins
    assert with_defaults(f"{url}?format=text") == f"{url}?format=text"
    assert with_defaults("json://localhost/hook") == "json://localhost/hook"


def test_markdown_puts_host_in_subtext() -> None:
    n = note("WARN disk /")
    assert n.render(markdown=True) == "at 84% (warn 80%)\n-# homelab"


def test_bad_url_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="target 1"):
        Notifier([Target(url="not a url")])


def test_crit_ping_only_on_crit() -> None:
    url = "https://discord.com/api/webhooks/1/abc"
    notifier = Notifier([Target(url=url, crit_ping="@everyone")])
    dest = notifier._destinations[0]
    assert dest.loud is not None
    plugin: Any = next(iter(dest.loud))
    assert plugin.ping == ["@everyone"]
    assert plugin.ping_payload("@everyone")["allow_mentions"]["parse"] == ["everyone"]


def test_crit_ping_ignored_off_discord(inbox: Inbox) -> None:
    notifier = Notifier([Target(url=inbox.url(), crit_ping="@everyone")])
    assert notifier._destinations[0].loud is None
