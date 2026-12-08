import json
import socket
from pathlib import Path

from mcstatus.responses import JavaStatusResponse

from labcat.checks.base import Status
from labcat.checks.minecraft import MinecraftCheck, evaluate
from labcat.config import MinecraftConfig

SAVED = json.loads((Path(__file__).parent / "fixtures" / "minecraft_status.json").read_text())


def test_status_message() -> None:
    response = JavaStatusResponse.build(SAVED["raw"], SAVED["latency"])
    result = evaluate("survival", response)
    assert (result.status, result.value, result.message) == (
        Status.OK,
        0,
        "minecraft survival up, 0/20 players, 26.3, 0ms",
    )


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


async def test_closed_port_is_crit() -> None:
    config = MinecraftConfig(name="survival", host="127.0.0.1", port=free_port())
    [result] = await MinecraftCheck(config).run()
    assert (result.status, result.message) == (
        Status.CRIT,
        f"minecraft survival refused connection on port {config.port}",
    )


async def test_open_port_that_never_answers_is_crit() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        config = MinecraftConfig(name="survival", host="127.0.0.1", port=port, timeout=0.3)
        [result] = await MinecraftCheck(config).run()
    assert (result.status, result.message) == (
        Status.CRIT,
        "minecraft survival didn't answer within 0.3s",
    )
