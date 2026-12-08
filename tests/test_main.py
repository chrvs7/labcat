from pathlib import Path

import pytest
from conftest import Inbox

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import Config
from labcat.main import Agent
from labcat.store import Store


class Raid(Check):
    name = "raid"
    interval = 60

    async def run(self) -> list[CheckResult]:
        return []


async def test_alerts_still_go_out_when_history_fails(
    tmp_path: Path, inbox: Inbox, caplog: pytest.LogCaptureFixture
) -> None:
    config = Config.model_validate(
        {"host_name": "homelab", "notify": {"targets": [{"url": inbox.url()}], "fail_threshold": 1}}
    )
    agent = Agent(config)
    agent.store = await Store.open(tmp_path / "labcat.db")
    # Stands in for a full disk or a damaged file: every insert now fails.
    await agent.store.db.execute("DROP TABLE results")
    crit = CheckResult("raid.md0", Status.CRIT, None, "raid md0 is inactive")
    await agent.handle(Raid(), [crit])
    await agent.store.close()
    assert inbox.messages == ["[homelab] CRIT raid md0 is inactive"]
    assert "could not write history" in caplog.text
