import asyncio

from labcat.checks.base import Status
from labcat.checks.tcp import TcpCheck
from labcat.config import TcpConfig


async def test_open_port() -> None:
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        [result] = await TcpCheck(TcpConfig(name="mc", host="127.0.0.1", port=port)).run()
    assert result.status is Status.OK
    assert result.message.startswith(f"tcp mc (127.0.0.1:{port}) open in ")


async def test_closed_port() -> None:
    [result] = await TcpCheck(TcpConfig(name="mc", host="127.0.0.1", port=9)).run()
    assert result.status is Status.CRIT
    assert result.message == "tcp mc (127.0.0.1:9) connection refused"


async def test_unresolvable_host() -> None:
    config = TcpConfig(name="mc", host="nothing.invalid", port=25565)
    [result] = await TcpCheck(config).run()
    assert result.status is Status.CRIT
    assert result.message.startswith("tcp mc (nothing.invalid:25565) unreachable: ")
