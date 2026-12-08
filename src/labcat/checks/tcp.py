import asyncio
import time

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import TcpConfig


class TcpCheck(Check):
    def __init__(self, config: TcpConfig) -> None:
        self.config = config
        self.name = f"tcp.{config.name}"
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        cfg = self.config
        target = f"tcp {cfg.name} ({cfg.host}:{cfg.port})"
        started = time.monotonic()
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(cfg.host, cfg.port), cfg.timeout
            )
        except TimeoutError:
            msg = f"{target} timed out after {cfg.timeout:g}s"
            return [CheckResult(self.name, Status.CRIT, None, msg)]
        except ConnectionRefusedError:
            return [CheckResult(self.name, Status.CRIT, None, f"{target} connection refused")]
        except OSError as e:
            msg = f"{target} unreachable: {e.strerror or e}"
            return [CheckResult(self.name, Status.CRIT, None, msg)]
        ms = round((time.monotonic() - started) * 1000)
        writer.close()
        await writer.wait_closed()
        return [CheckResult(self.name, Status.OK, ms, f"{target} open in {ms}ms")]
