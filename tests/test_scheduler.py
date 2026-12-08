import asyncio

import pytest

from labcat.checks.base import Check, CheckResult, Status
from labcat.scheduler import Scheduler, run_check


class Slow(Check):
    name = "slow"
    interval = 1

    async def run(self) -> list[CheckResult]:
        await asyncio.sleep(5)
        return []


class Broken(Check):
    name = "broken"
    interval = 1

    async def run(self) -> list[CheckResult]:
        raise KeyError("oops")


class Counter(Check):
    name = "counter"
    interval = 1

    def __init__(self) -> None:
        self.calls = 0

    async def run(self) -> list[CheckResult]:
        self.calls += 1
        return [CheckResult("counter", Status.OK, self.calls, "counter ok")]


async def test_timeout_is_unknown() -> None:
    [result] = await run_check(Slow())
    assert result.status is Status.UNKNOWN
    assert result.message == "slow timed out after 1s"


async def test_crash_is_unknown_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    [result] = await run_check(Broken())
    assert result.status is Status.UNKNOWN
    assert "check broken crashed" in caplog.text
    assert "KeyError" in caplog.text


async def test_scheduler_feeds_handler() -> None:
    seen: list[float | None] = []

    async def handler(check: Check, results: list[CheckResult]) -> None:
        seen.extend(r.value for r in results)

    scheduler = Scheduler([Counter()], handler)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(scheduler.run(), 1.5)
    assert seen == [1, 2]
