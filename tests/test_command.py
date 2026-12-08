from labcat.checks.base import Status
from labcat.checks.command import CommandCheck
from labcat.config import CommandConfig


async def run(command: str | list[str], timeout: float = 5) -> tuple[Status, str]:
    config = CommandConfig(name="backup", run=command, timeout=timeout)
    [result] = await CommandCheck(config).run()
    return result.status, result.message


async def test_exit_codes_follow_nagios() -> None:
    assert await run("echo all good") == (Status.OK, "command backup: all good")
    assert await run(["sh", "-c", "echo last backup 3 days ago; exit 1"]) == (
        Status.WARN,
        "command backup: last backup 3 days ago",
    )
    assert (await run("sh -c 'exit 2'"))[0] is Status.CRIT
    assert (await run("sh -c 'exit 3'"))[0] is Status.UNKNOWN


async def test_crash_exit_code_is_crit() -> None:
    assert await run(["sh", "-c", "echo oops >&2; exit 127"]) == (
        Status.CRIT,
        "command backup: oops",
    )
    assert await run(["sh", "-c", "exit 9"]) == (Status.CRIT, "command backup: exit code 9")


async def test_string_is_not_run_through_a_shell() -> None:
    assert await run("echo $HOME; exit 2") == (Status.OK, "command backup: $HOME; exit 2")


async def test_missing_and_slow_commands_are_unknown() -> None:
    assert await run("no-such-script") == (
        Status.UNKNOWN,
        "command backup: no-such-script not found",
    )
    assert await run("sleep 5", timeout=0.2) == (
        Status.UNKNOWN,
        "command backup: sleep timed out after 0.2s",
    )
