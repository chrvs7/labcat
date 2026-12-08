from mcstatus import JavaServer
from mcstatus.responses import JavaStatusResponse

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import MinecraftConfig


def evaluate(name: str, status: JavaStatusResponse) -> CheckResult:
    players = f"{status.players.online}/{status.players.max} players"
    msg = f"minecraft {name} up, {players}, {status.version.name}, {status.latency:.0f}ms"
    return CheckResult(f"minecraft.{name}", Status.OK, status.players.online, msg)


class MinecraftCheck(Check):
    def __init__(self, config: MinecraftConfig) -> None:
        self.config = config
        self.name = f"minecraft.{config.name}"
        self.interval = config.interval

    async def run(self) -> list[CheckResult]:
        cfg = self.config
        server = JavaServer(cfg.host, cfg.port, timeout=cfg.timeout)
        try:
            # A port that's open but not answering the status ping means the
            # server is frozen or still loading, which a tcp check would miss.
            status = await server.async_status(tries=1)
        except TimeoutError:
            msg = f"minecraft {cfg.name} didn't answer within {cfg.timeout:g}s"
            return [CheckResult(self.name, Status.CRIT, None, msg)]
        except ConnectionRefusedError:
            msg = f"minecraft {cfg.name} refused connection on port {cfg.port}"
            return [CheckResult(self.name, Status.CRIT, None, msg)]
        except OSError as e:
            msg = f"minecraft {cfg.name} unreachable: {e.strerror or e}"
            return [CheckResult(self.name, Status.CRIT, None, msg)]
        return [evaluate(cfg.name, status)]
