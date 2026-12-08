import asyncio
import logging
from collections.abc import Awaitable, Callable

from labcat.checks.base import Check, CheckResult, Status

log = logging.getLogger(__name__)

ResultHandler = Callable[[Check, list[CheckResult]], Awaitable[None]]

MAX_TIMEOUT = 60


async def run_check(check: Check) -> list[CheckResult]:
    # cap at the interval so runs can't pile up
    timeout = min(check.interval, MAX_TIMEOUT)
    try:
        return await asyncio.wait_for(check.run(), timeout)
    except TimeoutError:
        message = f"{check.name} timed out after {timeout}s"
    except Exception:
        # one broken check shouldn't take the agent down
        log.exception("check %s crashed", check.name)
        message = f"{check.name} crashed, see labcat logs"
    return [CheckResult(check.name, Status.UNKNOWN, None, message)]


class Scheduler:
    def __init__(self, checks: list[Check], handler: ResultHandler) -> None:
        self.checks = checks
        self.handler = handler

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            for check in self.checks:
                group.create_task(self._loop(check), name=check.name)

    async def _loop(self, check: Check) -> None:
        loop = asyncio.get_running_loop()
        while True:
            started = loop.time()
            results = await run_check(check)
            await self.handler(check, results)
            await asyncio.sleep(max(0.0, check.interval - (loop.time() - started)))
