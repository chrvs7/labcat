from typing import Any

import httpx

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import JellyfinConfig


def failed_tasks(tasks: list[dict[str, Any]]) -> list[str]:
    failed = []
    for task in tasks:
        result = task.get("LastExecutionResult") or {}
        if result.get("Status") == "Failed":
            error = result.get("ErrorMessage")
            failed.append(f"{task['Name']} ({error})" if error else task["Name"])
    return failed


class JellyfinCheck(Check):
    def __init__(
        self, config: JellyfinConfig, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.config = config
        self.name = f"jellyfin.{config.name}"
        self.interval = config.interval
        headers = {}
        if config.api_key:
            headers["Authorization"] = f'MediaBrowser Token="{config.api_key}"'
        self.client = httpx.AsyncClient(
            base_url=config.url.rstrip("/"),
            headers=headers,
            timeout=config.timeout,
            transport=transport,
        )

    async def run(self) -> list[CheckResult]:
        prefix = f"jellyfin {self.config.name}"
        try:
            health = await self.client.get("/health")
            if health.text.strip() != "Healthy":
                msg = f"{prefix} health is {health.text.strip()[:50] or health.status_code}"
                return [CheckResult(self.name, Status.CRIT, None, msg)]
            info = await self.client.get("/System/Info/Public")
            info.raise_for_status()
            version = info.json()["Version"]
            failed: list[str] = []
            if self.config.api_key:
                tasks = await self.client.get("/ScheduledTasks")
                if tasks.status_code == 401:
                    msg = f"{prefix} rejected the api key"
                    return [CheckResult(self.name, Status.UNKNOWN, None, msg)]
                tasks.raise_for_status()
                failed = failed_tasks(tasks.json())
        except httpx.TimeoutException:
            msg = f"{prefix} timed out after {self.config.timeout:g}s"
            return [CheckResult(self.name, Status.CRIT, None, msg)]
        except httpx.HTTPError as e:
            msg = f"{prefix} unreachable: {type(e).__name__} {e}".rstrip()
            return [CheckResult(self.name, Status.CRIT, None, msg)]

        if failed:
            msg = f"{prefix} task failed: {', '.join(failed)}"
            return [CheckResult(self.name, Status.WARN, len(failed), msg)]
        return [CheckResult(self.name, Status.OK, 0, f"{prefix} healthy, version {version}")]
