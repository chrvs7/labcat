from pathlib import Path

from labcat.checks.base import Status
from labcat.checks.ping import PingCheck, parse_ping
from labcat.config import PingConfig

FIXTURES = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FIXTURES / name).read_text()


def check(stdout: str, stderr: str = "", **config: object) -> tuple[Status, str]:
    cfg = PingConfig.model_validate({"name": "nas", "host": "198.51.100.1", **config})
    result = PingCheck(cfg).evaluate(stdout, stderr)
    return result.status, result.message


def test_parse_iputils_and_busybox() -> None:
    assert parse_ping(read("ping_ok.txt")) == (0.0, 0.06)
    assert parse_ping(read("ping_busybox.txt")) == (0.0, 0.067)
    assert parse_ping(read("ping_loss.txt")) == (100.0, None)
    assert parse_ping("") is None


def test_ok_and_slow() -> None:
    assert check(read("ping_ok.txt")) == (Status.OK, "ping nas 0.06ms, 0% loss")
    assert check(read("ping_ok.txt"), warn_ms=0.05) == (
        Status.WARN,
        "ping nas slow: 0.06ms (warn 0.05ms)",
    )


def test_unreachable() -> None:
    assert check(read("ping_loss.txt")) == (Status.CRIT, "ping nas 198.51.100.1 unreachable")


def test_partial_loss() -> None:
    lossy = read("ping_ok.txt").replace("3 received, 0% packet loss", "1 received, 66% packet loss")
    assert check(lossy) == (Status.WARN, "ping nas 67% packet loss (warn 50%)")


def test_bad_hostname() -> None:
    assert check("", read("ping_unknown_host.txt")) == (
        Status.CRIT,
        "ping nas failed: ping: nosuch.invalid: Name or service not known",
    )


async def test_real_ping_to_localhost() -> None:
    [result] = await PingCheck(PingConfig(name="lo", host="127.0.0.1", count=1)).run()
    assert result.status is Status.OK
