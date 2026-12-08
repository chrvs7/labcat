import pytest
from conftest import Inbox

from labcat.checks.base import Status
from labcat.config import ConfigError, Target
from labcat.notify.notifier import Notifier


async def test_routes_by_min_severity(inbox: Inbox) -> None:
    warn_box = Target(url=inbox.url("warn"), min_severity="warn")
    crit_box = Target(url=inbox.url("crit"), min_severity="crit")
    notifier = Notifier([warn_box, crit_box])

    await notifier.send("[homelab] WARN disk / at 84% (warn 80%)", Status.WARN)
    assert inbox.messages == ["[homelab] WARN disk / at 84% (warn 80%)"]

    await notifier.send("[homelab] CRIT disk / at 95% (crit 90%)", Status.CRIT)
    assert inbox.messages[1:] == ["[homelab] CRIT disk / at 95% (crit 90%)"] * 2


async def test_send_to_all_reports_each_target(inbox: Inbox) -> None:
    dead = Target(url="json://127.0.0.1:9/nobody", min_severity="crit")
    notifier = Notifier([Target(url=inbox.url()), dead])
    results = await notifier.send_to_all("test")
    assert list(results.values()) == [True, False]
    assert inbox.messages == ["test"]


def test_bad_url_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="target 1"):
        Notifier([Target(url="not a url")])
