import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from labcat.checks.base import Status
from labcat.checks.docker import DockerCheck
from labcat.config import DockerConfig

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "docker_api.json").read_text())
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def serve(data: dict[str, Any]) -> httpx.AsyncClient:
    """Answer Engine API calls from saved output instead of a live daemon."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/containers/json":
            return httpx.Response(200, json=data["containers"])
        container_id = request.url.path.split("/")[2]
        if container_id in data["inspect"]:
            return httpx.Response(200, json=data["inspect"][container_id])
        return httpx.Response(404, json={"message": "No such container"})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://docker")


def inspect(name: str) -> dict[str, Any]:
    return next(i for i in FIXTURE["inspect"].values() if i["Name"] == f"/{name}")


async def test_real_snapshot() -> None:
    results = await DockerCheck(DockerConfig(), serve(FIXTURE)).run()
    by_key = {r.check: (r.status, r.message) for r in results}
    assert by_key == {
        "docker.labcat-test-stopped": (
            Status.OK,
            "docker labcat-test-stopped exited (exit code 137), not expected to run",
        ),
        "docker.labcat-test-crashloop": (
            Status.WARN,
            "docker labcat-test-crashloop restarting, last exit code 1",
        ),
        "docker.labcat-test-unhealthy": (
            Status.OK,
            "docker labcat-test-unhealthy unhealthy for 0s",
        ),
        "docker.gluetun": (Status.OK, "docker gluetun running (healthy)"),
        "docker.jellyfin": (Status.OK, "docker jellyfin running"),
    }


def test_restart_loop_counts_within_window() -> None:
    check = DockerCheck(DockerConfig(restart_alert=3), serve(FIXTURE))
    info = inspect("labcat-test-crashloop")
    statuses = []
    for minute, count in [(0, 10), (1, 11), (2, 12), (3, 13)]:
        info = {**info, "RestartCount": count}
        statuses.append(check.evaluate("crash", info, T0 + timedelta(minutes=minute)).status)
    assert statuses == [Status.WARN, Status.WARN, Status.WARN, Status.CRIT]
    result = check.evaluate("crash", info, T0 + timedelta(minutes=4))
    assert result.message == "docker crash restart loop: 3 restarts in 4m, last exit code 1"


def test_old_restarts_fall_out_of_window() -> None:
    # 3 restarts total but only 1 in the last hour, so no loop at restart_alert=2.
    check = DockerCheck(DockerConfig(restart_alert=2), serve(FIXTURE))
    info = inspect("jellyfin")
    for minute, count in [(0, 0), (30, 2), (90, 3)]:
        result = check.evaluate(
            "jf", {**info, "RestartCount": count}, T0 + timedelta(minutes=minute)
        )
    assert result.status is Status.OK
    assert result.value == 3


def test_recreated_container_resets_count() -> None:
    check = DockerCheck(DockerConfig(restart_alert=3), serve(FIXTURE))
    info = inspect("jellyfin")
    check.evaluate("jf", {**info, "RestartCount": 40}, T0)
    result = check.evaluate("jf", {**info, "RestartCount": 0}, T0 + timedelta(minutes=1))
    assert result.status is Status.OK


def test_unhealthy_alerts_after_grace_period() -> None:
    check = DockerCheck(DockerConfig(unhealthy_minutes=5), serve(FIXTURE))
    info = inspect("labcat-test-unhealthy")
    assert check.evaluate("web", info, T0).status is Status.OK
    assert check.evaluate("web", info, T0 + timedelta(minutes=4)).status is Status.OK
    late = check.evaluate("web", info, T0 + timedelta(minutes=6))
    assert late.status is Status.CRIT
    assert late.message == "docker web unhealthy for 6m"


def test_stopped_after_seen_running_is_crit() -> None:
    check = DockerCheck(DockerConfig(), serve(FIXTURE))
    running = inspect("labcat-test-unhealthy")
    healthy = {**running, "State": {**running["State"], "Health": None}}
    stopped = inspect("labcat-test-stopped")
    assert check.evaluate("job", healthy, T0).status is Status.OK
    result = check.evaluate("job", stopped, T0 + timedelta(minutes=1))
    assert result.status is Status.CRIT
    assert result.message == "docker job exited (exit code 137)"


def test_unless_stopped_container_stopped_is_crit() -> None:
    check = DockerCheck(DockerConfig(), serve(FIXTURE))
    jellyfin = inspect("jellyfin")
    stopped = {**jellyfin, "State": inspect("labcat-test-stopped")["State"]}
    assert check.evaluate("jellyfin", stopped, T0).status is Status.CRIT


async def test_watch_list_and_missing_container() -> None:
    config = DockerConfig(watch=["jellyfin", "plex"])
    results = await DockerCheck(config, serve(FIXTURE)).run()
    assert [(r.check, r.status) for r in results] == [
        ("docker.jellyfin", Status.OK),
        ("docker.plex", Status.CRIT),
    ]


async def test_ignore() -> None:
    config = DockerConfig(ignore=["labcat-test-crashloop"])
    results = await DockerCheck(config, serve(FIXTURE)).run()
    assert "docker.labcat-test-crashloop" not in {r.check for r in results}


async def test_api_down_is_unknown() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://docker")
    [result] = await DockerCheck(DockerConfig(), client).run()
    assert result.status is Status.UNKNOWN
    assert result.check == "docker"


async def test_ignored_name_in_watch_list_is_not_missing() -> None:
    config = DockerConfig(watch=["jellyfin", "plex"], ignore=["plex"])
    results = await DockerCheck(config, serve(FIXTURE)).run()
    assert [r.check for r in results] == ["docker.jellyfin"]
