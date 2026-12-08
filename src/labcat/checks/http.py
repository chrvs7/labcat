import time

import httpx

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import HttpConfig


class HttpCheck(Check):
    def __init__(self, config: HttpConfig) -> None:
        self.config = config
        self.name = f"http.{config.name}"
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        return [await self.probe()]

    async def probe(self) -> CheckResult:
        cfg = self.config
        prefix = f"http {cfg.name}"
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(
                timeout=cfg.timeout, verify=cfg.verify_tls, follow_redirects=True
            ) as client:
                response = await client.get(cfg.url)
        except httpx.TimeoutException:
            msg = f"{prefix} timed out after {cfg.timeout:g}s"
            return CheckResult(self.name, Status.CRIT, None, msg)
        except httpx.HTTPError as e:
            msg = f"{prefix} unreachable: {type(e).__name__} {e}".rstrip()
            return CheckResult(self.name, Status.CRIT, None, msg)
        ms = round((time.monotonic() - started) * 1000)

        if response.status_code != cfg.expect_status:
            msg = f"{prefix} returned {response.status_code} (expected {cfg.expect_status})"
            return CheckResult(self.name, Status.CRIT, ms, msg)
        if cfg.keyword and cfg.keyword not in response.text:
            msg = f"{prefix} response is missing {cfg.keyword!r}"
            return CheckResult(self.name, Status.CRIT, ms, msg)
        if cfg.warn_ms and ms >= cfg.warn_ms:
            msg = f"{prefix} slow: {ms}ms (warn {cfg.warn_ms}ms)"
            return CheckResult(self.name, Status.WARN, ms, msg)
        return CheckResult(self.name, Status.OK, ms, f"{prefix} {response.status_code} in {ms}ms")
