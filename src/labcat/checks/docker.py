import logging
from collections import deque
from datetime import datetime, timedelta
from typing import Any

import httpx

from labcat.checks.base import Check, CheckResult, Status, utcnow
from labcat.config import DockerConfig
from labcat.state import format_duration

log = logging.getLogger(__name__)

RESTART_WINDOW = timedelta(hours=1)
ALWAYS_RUNNING_POLICIES = {"always", "unless-stopped"}


def make_client(host: str) -> httpx.AsyncClient:
    # Talks to the Engine API directly: it's plain JSON over HTTP, and this
    # keeps it async without pulling in the docker SDK.
    if host.startswith("unix://"):
        transport = httpx.AsyncHTTPTransport(uds=host.removeprefix("unix://"))
        return httpx.AsyncClient(transport=transport, base_url="http://docker", timeout=10)
    return httpx.AsyncClient(base_url=host.replace("tcp://", "http://", 1), timeout=10)


def docker_reachable(host: str) -> bool:
    if host.startswith("unix://"):
        transport = httpx.HTTPTransport(uds=host.removeprefix("unix://"))
        client = httpx.Client(transport=transport, base_url="http://docker", timeout=5)
    else:
        client = httpx.Client(base_url=host.replace("tcp://", "http://", 1), timeout=5)
    try:
        with client:
            return client.get("/_ping").status_code == 200
    except httpx.HTTPError:
        return False


class DockerCheck(Check):
    name = "docker"

    def __init__(self, config: DockerConfig, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.interval = config.interval
        self.client = client or make_client(config.host)
        self._restarts: dict[str, deque[tuple[datetime, int]]] = {}
        self._unhealthy_since: dict[str, datetime] = {}
        self._seen_running: set[str] = set()

    async def run(self) -> list[CheckResult]:
        try:
            containers = await self._get("/containers/json", {"all": "1"})
            now = utcnow()
            results = []
            found = set()
            for container in containers:
                name = container["Names"][0].lstrip("/")
                if not self._watched(name):
                    continue
                found.add(name)
                try:
                    info = await self._get(f"/containers/{container['Id']}/json")
                except httpx.HTTPStatusError as e:
                    # Removed between the list call and this one.
                    if e.response.status_code == 404:
                        continue
                    raise
                results.append(self.evaluate(name, info, now))
        except httpx.HTTPError as e:
            return [CheckResult("docker", Status.UNKNOWN, None, f"docker api error: {e}")]

        if self.config.watch != "all":
            for name in sorted(set(self.config.watch) - found):
                results.append(
                    CheckResult(f"docker.{name}", Status.CRIT, None, f"docker {name} not found")
                )
        return results

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        response = await self.client.get(path, params=params)
        response.raise_for_status()
        return response.json()

    def _watched(self, name: str) -> bool:
        if name in self.config.ignore:
            return False
        return self.config.watch == "all" or name in self.config.watch

    def evaluate(self, name: str, info: dict[str, Any], now: datetime) -> CheckResult:
        key = f"docker.{name}"
        prefix = f"docker {name}"
        state = info["State"]
        restarts, span = self._count_restarts(name, info["RestartCount"], now)

        if restarts >= self.config.restart_alert:
            msg = f"{prefix} restart loop: {restarts} restarts in {format_duration(span)}"
            if state["ExitCode"]:
                msg += f", last exit code {state['ExitCode']}"
            return CheckResult(key, Status.CRIT, restarts, msg)

        if state["Restarting"]:
            msg = f"{prefix} restarting, last exit code {state['ExitCode']}"
            return CheckResult(key, Status.WARN, restarts, msg)

        if not state["Running"]:
            self._unhealthy_since.pop(name, None)
            msg = f"{prefix} {state['Status']} (exit code {state['ExitCode']})"
            if self._expected_running(name, info):
                return CheckResult(key, Status.CRIT, None, msg)
            return CheckResult(key, Status.OK, None, f"{msg}, not expected to run")

        self._seen_running.add(name)
        if state["Paused"]:
            return CheckResult(key, Status.WARN, None, f"{prefix} paused")

        health = state.get("Health")
        if health and health["Status"] == "unhealthy":
            since = self._unhealthy_since.setdefault(name, now)
            took = format_duration(now - since)
            if now - since < timedelta(minutes=self.config.unhealthy_minutes):
                return CheckResult(key, Status.OK, None, f"{prefix} unhealthy for {took}")
            msg = f"{prefix} unhealthy for {took}"
            output = (health["Log"] or [{}])[-1].get("Output", "").strip()
            if output:
                msg += f": {output.splitlines()[-1][:200]}"
            return CheckResult(key, Status.CRIT, None, msg)

        self._unhealthy_since.pop(name, None)
        suffix = f" ({health['Status']})" if health else ""
        return CheckResult(key, Status.OK, restarts, f"{prefix} running{suffix}")

    def _expected_running(self, name: str, info: dict[str, Any]) -> bool:
        # With watch: all, old containers that were never meant to run
        # shouldn't alert the moment labcat starts.
        if self.config.watch != "all" or name in self._seen_running:
            return True
        policy = info["HostConfig"]["RestartPolicy"]["Name"]
        if policy in ALWAYS_RUNNING_POLICIES:
            return True
        return policy == "on-failure" and bool(info["State"]["ExitCode"])

    def _count_restarts(self, name: str, count: int, now: datetime) -> tuple[int, timedelta]:
        # RestartCount is a lifetime total, so keep samples and diff against
        # the oldest one inside the window.
        samples = self._restarts.setdefault(name, deque())
        if samples and count < samples[-1][1]:
            samples.clear()  # container was recreated
        samples.append((now, count))
        while len(samples) > 1 and samples[1][0] <= now - RESTART_WINDOW:
            samples.popleft()
        first_time, first_count = samples[0]
        return count - first_count, now - first_time
