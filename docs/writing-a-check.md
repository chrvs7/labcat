# Writing a check

A check is a class with a `name`, an `interval` in seconds and an async `run()`
that returns a list of `CheckResult`. labcat handles the rest: scheduling,
timeouts, deciding when to alert, cooldowns, recoveries and history.

## The interface

```python
class Check(ABC):
    name: str
    interval: int

    @abstractmethod
    async def run(self) -> list[CheckResult]: ...


@dataclass
class CheckResult:
    check: str           # "zfs.tank"
    status: Status       # OK, WARN, CRIT or UNKNOWN
    value: float | None  # a number worth keeping in history, if there is one
    message: str         # "zfs tank degraded"
    timestamp: datetime  # filled in for you
```

`run` returns a list because one check usually looks at several things: every
mount, every container, every pool. Each result's `check` key gets its own
alert state, so make keys stable (`zfs.tank`, not something with a timestamp in
it). If a key stops showing up, labcat closes its alert.

A few rules that keep alerts useful:

- **UNKNOWN means "I couldn't look."** Tool missing, command timed out, output
  you can't parse. It's logged and never alerts. Don't use CRIT for that,
  because then a broken check pages you about a healthy system.
- **The message is the alert.** labcat sends `[host] STATUS message`, so write
  something like `zfs tank degraded: sdb faulted` that makes sense on a phone
  lock screen.
- **Don't decide when to alert.** Just say what you see each time. The state
  engine waits for `fail_threshold` failures in a row and handles cooldowns.
- **Run commands with `labcat.process.run_command`.** It has a timeout and
  kills the child if the check gets cancelled.

## Packaging it as a plugin

labcat finds plugins through the `labcat.checks` entry point group. The entry
point is a function that gets the plugin's options from the config and returns
a check or a list of them.

```python
# labcat_zfs.py
from pydantic import BaseModel

from labcat.checks.base import Check, CheckResult, Status
from labcat.process import CommandError, run_command


class Options(BaseModel):
    pools: list[str]
    interval: int = 300


class ZfsCheck(Check):
    def __init__(self, pool: str, interval: int) -> None:
        self.pool = pool
        self.name = f"zfs.{pool}"
        self.interval = interval

    async def run(self) -> list[CheckResult]:
        try:
            done = await run_command(["zpool", "list", "-H", "-o", "health", self.pool], 10)
        except CommandError as e:
            return [CheckResult(self.name, Status.UNKNOWN, None, str(e))]
        health = done.stdout.strip()
        status = Status.OK if health == "ONLINE" else Status.CRIT
        return [CheckResult(self.name, status, None, f"zfs {self.pool} {health.lower()}")]


def make(options: dict) -> list[ZfsCheck]:
    opts = Options.model_validate(options)
    return [ZfsCheck(pool, opts.interval) for pool in opts.pools]
```

```toml
# pyproject.toml
[project.entry-points."labcat.checks"]
zfs = "labcat_zfs:make"
```

Install it next to labcat and turn it on in the config:

```yaml
checks:
  plugins:
    zfs:
      pools: [tank]
```

If the options are wrong, raise `ValueError` (a pydantic `ValidationError`
already is one) and `labcat check-config` will show it as a config error.

## Adding a check to labcat itself

Same interface, but the options go in `src/labcat/config.py` as a pydantic
model with a docstring under each field, and the check gets wired up in
`build_checks` in `main.py`. Then regenerate the config reference:

```sh
python -m labcat.configdoc > docs/config.md
```

Tests should run against real output saved in `tests/fixtures/`, with serial
numbers, hostnames and IPs scrubbed out. Cover the broken cases too: a degraded
array, a missing tool, a timeout, garbage output.
