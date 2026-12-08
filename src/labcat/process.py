import asyncio
from dataclasses import dataclass


class CommandError(Exception):
    pass


@dataclass
class Completed:
    returncode: int
    stdout: str
    stderr: str


async def run_command(
    argv: list[str], timeout: float, env: dict[str, str] | None = None
) -> Completed:
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env
        )
    except FileNotFoundError:
        raise CommandError(f"{argv[0]} not found") from None
    except PermissionError:
        raise CommandError(f"{argv[0]} is not executable") from None
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        raise CommandError(f"{argv[0]} timed out after {timeout:g}s") from None
    finally:
        # Also covers the scheduler cancelling us: never leave the child running.
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    assert proc.returncode is not None
    return Completed(proc.returncode, out.decode(errors="replace"), err.decode(errors="replace"))
