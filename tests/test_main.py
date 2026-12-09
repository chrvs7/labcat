import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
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
    # stands in for a full disk
    await agent.store.db.execute("DROP TABLE results")
    crit = CheckResult("raid.md0", Status.CRIT, None, "raid md0 is inactive")
    await agent.handle(Raid(), [crit])
    await agent.store.close()
    assert inbox.titles == ["CRIT raid md0"]
    assert inbox.messages == ["is inactive\n(homelab)"]
    assert "could not write history" in caplog.text


async def test_muted_alerts_are_not_sent(inbox: Inbox) -> None:
    config = Config.model_validate(
        {"notify": {"targets": [{"url": inbox.url()}], "fail_threshold": 1, "mute": ["disk./"]}}
    )
    agent = Agent(config)
    root = CheckResult("disk./", Status.CRIT, 91.0, "disk / at 91%")
    media = CheckResult("disk./mnt/media", Status.CRIT, 99.0, "disk /mnt/media at 99%")
    await agent.handle(Raid(), [root, media])
    assert inbox.titles == ["CRIT disk /mnt/media"]


def test_mute_globs() -> None:
    agent = Agent(Config.model_validate({"notify": {"mute": ["docker.*"]}}))
    assert agent.muted("docker.jellyfin")
    assert not agent.muted("disk./")


async def test_heartbeat_pings_url() -> None:
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/ping/abc"
    agent = Agent(Config.model_validate({"heartbeat": {"url": url, "interval": 30}}))
    task = asyncio.create_task(agent.heartbeat_loop(url))
    for _ in range(50):
        if hits:
            break
        await asyncio.sleep(0.05)
    task.cancel()
    server.shutdown()
    assert hits == ["/ping/abc"]
