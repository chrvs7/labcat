import json
import os
import pwd
import shutil
from datetime import datetime
from typing import Any

from labcat.checks.base import Check, CheckResult, Status, utcnow
from labcat.config import Pm2Config
from labcat.process import CommandError, run_command
from labcat.restarts import RestartCounter
from labcat.state import format_duration

TIMEOUT = 20


def parse_jlist(text: str) -> list[dict[str, Any]]:
    # pm2 prints upgrade notices on stdout before the JSON when the daemon
    # and CLI versions differ.
    start = text.find("\n[")
    start = 0 if text.startswith("[") else start + 1
    apps: list[dict[str, Any]] = json.loads(text[start:])
    return apps


def pm2_command(config: Pm2Config) -> tuple[list[str], dict[str, str]]:
    env = dict(os.environ)
    # nvm's pm2 starts with "#!/usr/bin/env node", and node lives next to it.
    bin_dir = os.path.dirname(config.bin)
    if bin_dir:
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    argv = [config.bin, "jlist"]
    if config.user:
        # pm2 finds its daemon through $HOME/.pm2, so HOME has to be theirs.
        env["HOME"] = pwd.getpwnam(config.user).pw_dir
        argv = ["runuser", "-u", config.user, "--", *argv]
    return argv, env


def pm2_available(bin: str) -> bool:
    return shutil.which(bin) is not None


class Pm2Check(Check):
    name = "pm2"

    def __init__(self, config: Pm2Config) -> None:
        self.config = config
        self.interval = config.interval
        self._restarts = RestartCounter()
        self._seen_online: set[str] = set()

    async def run(self) -> list[CheckResult]:
        try:
            argv, env = pm2_command(self.config)
            done = await run_command(argv, TIMEOUT, env)
        except KeyError:
            msg = f"pm2 user {self.config.user} doesn't exist"
            return [CheckResult("pm2", Status.UNKNOWN, None, msg)]
        except CommandError as e:
            return [CheckResult("pm2", Status.UNKNOWN, None, str(e))]
        if done.returncode:
            msg = f"pm2 jlist exited {done.returncode}: {done.stderr.strip()[:200]}"
            return [CheckResult("pm2", Status.UNKNOWN, None, msg)]
        try:
            apps = parse_jlist(done.stdout)
        except json.JSONDecodeError:
            return [CheckResult("pm2", Status.UNKNOWN, None, "pm2 jlist didn't return JSON")]
        return self.evaluate_all(apps, utcnow())

    def evaluate_all(self, apps: list[dict[str, Any]], now: datetime) -> list[CheckResult]:
        results = []
        found = set()
        for app in apps:
            name = app["name"]
            if name in self.config.ignore:
                continue
            if self.config.watch != "all" and name not in self.config.watch:
                continue
            found.add(name)
            results.append(self.evaluate(name, app["pm2_env"], now))
        if self.config.watch != "all":
            for name in sorted(set(self.config.watch) - found - set(self.config.ignore)):
                results.append(
                    CheckResult(f"pm2.{name}", Status.CRIT, None, f"pm2 {name} not found")
                )
        return results

    def evaluate(self, name: str, env: dict[str, Any], now: datetime) -> CheckResult:
        key = f"pm2.{name}"
        prefix = f"pm2 {name}"
        status = env["status"]
        exit_code = env.get("exit_code")
        # The value is the lifetime total, so history can count restarts over
        # any period. The message talks about the last hour.
        total = env["restart_time"]
        restarts, span = self._restarts.update(name, total, now)

        # pm2 gives up after too many fast crashes and leaves the app errored.
        if status == "errored":
            return CheckResult(key, Status.CRIT, total, f"{prefix} errored (exit code {exit_code})")
        if restarts >= self.config.restart_alert:
            msg = f"{prefix} restart loop: {restarts} restarts in {format_duration(span)}"
            return CheckResult(key, Status.CRIT, total, msg)
        if status == "stopped":
            if self.config.watch != "all" or name in self._seen_online:
                return CheckResult(key, Status.CRIT, None, f"{prefix} stopped")
            return CheckResult(key, Status.OK, None, f"{prefix} stopped, not expected to run")
        if status != "online":
            # pm2 sits in "waiting restart" between crashes. One crash isn't worth
            # a message; if they keep coming, the restart loop alert fires.
            return CheckResult(key, Status.OK, total, f"{prefix} {status}")
        self._seen_online.add(name)
        return CheckResult(key, Status.OK, total, f"{prefix} online")
