import json
from pathlib import Path
from typing import Any

import httpx

from labcat.checks.base import Status
from labcat.checks.jellyfin import JellyfinCheck
from labcat.config import JellyfinConfig

FIXTURES = Path(__file__).parent / "fixtures"
INFO = json.loads((FIXTURES / "jellyfin_info.json").read_text())
TASKS = json.loads((FIXTURES / "jellyfin_tasks.json").read_text())


def serve(health: str = "Healthy", tasks: Any = TASKS, key: str = "abc") -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, text=health)
        if request.url.path == "/System/Info/Public":
            return httpx.Response(200, json=INFO)
        if request.headers.get("Authorization") != f'MediaBrowser Token="{key}"':
            return httpx.Response(401)
        return httpx.Response(200, json=tasks)

    return httpx.MockTransport(handler)


async def run(transport: httpx.MockTransport, api_key: str | None = "abc") -> tuple[Status, str]:
    config = JellyfinConfig(name="media", url="http://jf", api_key=api_key)
    [result] = await JellyfinCheck(config, transport).run()
    return result.status, result.message


async def test_healthy() -> None:
    assert await run(serve()) == (Status.OK, "jellyfin media healthy, version 10.11.6")
    assert await run(serve(), api_key=None) == (
        Status.OK,
        "jellyfin media healthy, version 10.11.6",
    )


async def test_failed_library_scan() -> None:
    tasks = json.loads(json.dumps(TASKS))
    scan = next(t for t in tasks if t["Key"] == "RefreshLibrary")
    scan["LastExecutionResult"]["Status"] = "Failed"
    scan["LastExecutionResult"]["ErrorMessage"] = "Access to the path '/media/Films' is denied."
    assert await run(serve(tasks=tasks)) == (
        Status.WARN,
        "jellyfin media task failed: Scan Media Library "
        "(Access to the path '/media/Films' is denied.)",
    )


async def test_unhealthy() -> None:
    assert await run(serve(health="Degraded")) == (Status.CRIT, "jellyfin media health is Degraded")


async def test_wrong_api_key() -> None:
    assert await run(serve(key="other")) == (Status.UNKNOWN, "jellyfin media rejected the api key")


async def test_down() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    assert await run(httpx.MockTransport(refuse)) == (
        Status.CRIT,
        "jellyfin media unreachable: ConnectError Connection refused",
    )
