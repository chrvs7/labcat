import shlex

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import CommandConfig
from labcat.process import CommandError, run_command

# Same exit codes as Nagios plugins, so existing ones work as-is.
EXIT_STATUS = {0: Status.OK, 1: Status.WARN, 2: Status.CRIT, 3: Status.UNKNOWN}


class CommandCheck(Check):
    def __init__(self, config: CommandConfig) -> None:
        self.config = config
        self.name = f"command.{config.name}"
        self.interval = config.interval
        self.argv = shlex.split(config.run) if isinstance(config.run, str) else config.run

    async def run(self) -> list[CheckResult]:
        prefix = f"command {self.config.name}"
        try:
            done = await run_command(self.argv, self.config.timeout)
        except CommandError as e:
            return [CheckResult(self.name, Status.UNKNOWN, None, f"{prefix}: {e}")]
        # Anything outside 0-3 is a crash, not a deliberate status.
        status = EXIT_STATUS.get(done.returncode, Status.CRIT)
        output = (done.stdout.strip() or done.stderr.strip()).splitlines()
        detail = output[0][:200] if output else f"exit code {done.returncode}"
        return [CheckResult(self.name, status, done.returncode, f"{prefix}: {detail}")]
