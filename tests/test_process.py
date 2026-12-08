import pytest

from labcat.process import CommandError, run_command


async def test_captures_output_and_exit_code() -> None:
    done = await run_command(["sh", "-c", "echo out; echo err >&2; exit 3"], 5)
    assert (done.returncode, done.stdout, done.stderr) == (3, "out\n", "err\n")


async def test_missing_binary() -> None:
    with pytest.raises(CommandError, match="no-such-tool not found"):
        await run_command(["no-such-tool"], 5)


async def test_timeout_kills_the_child() -> None:
    with pytest.raises(CommandError, match=r"timed out after 0\.2s"):
        await run_command(["sleep", "5"], 0.2)
