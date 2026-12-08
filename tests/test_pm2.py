from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from labcat.checks.base import Status
from labcat.checks.pm2 import Pm2Check, parse_jlist, pm2_command
from labcat.config import Pm2Config

JLIST = (Path(__file__).parent / "fixtures" / "pm2_jlist.json").read_text()
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def apps() -> list[dict[str, Any]]:
    return parse_jlist(JLIST)


def summary(check: Pm2Check, now: datetime = T0) -> list[tuple[str, Status, str]]:
    return [(r.check, r.status, r.message) for r in check.evaluate_all(apps(), now)]


def test_states_on_first_run() -> None:
    assert summary(Pm2Check(Pm2Config())) == [
        ("pm2.api", Status.OK, "pm2 api online"),
        ("pm2.bot", Status.OK, "pm2 bot online"),
        ("pm2.site", Status.CRIT, "pm2 site errored (exit code 1)"),
        ("pm2.worker", Status.OK, "pm2 worker stopped, not expected to run"),
    ]


def test_stopping_a_running_app_alerts() -> None:
    check = Pm2Check(Pm2Config())
    data = apps()
    data[3]["pm2_env"]["status"] = "online"
    check.evaluate_all(data, T0)
    assert summary(check)[3] == ("pm2.worker", Status.CRIT, "pm2 worker stopped")


def test_restart_loop() -> None:
    check = Pm2Check(Pm2Config(watch=["api"]))
    data = apps()
    for minute in range(4):
        data[0]["pm2_env"]["restart_time"] = 16 + minute
        [result] = check.evaluate_all(data, T0 + timedelta(minutes=minute))
    assert (result.status, result.message) == (
        Status.CRIT,
        "pm2 api restart loop: 3 restarts in 3m",
    )


def test_watch_and_ignore() -> None:
    check = Pm2Check(Pm2Config(watch=["api", "gone"], ignore=["api"]))
    assert summary(check) == [("pm2.gone", Status.CRIT, "pm2 gone not found")]


def test_upgrade_notice_before_json() -> None:
    noisy = ">>>> In-memory PM2 is out-of-date, do:\n>>>> $ pm2 update\n" + JLIST
    assert [a["name"] for a in parse_jlist(noisy)] == ["api", "bot", "site", "worker"]


def fake_pm2(tmp_path: Path, script: str) -> str:
    path = tmp_path / "pm2"
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return str(path)


async def test_runs_pm2_jlist(tmp_path: Path) -> None:
    (tmp_path / "out.json").write_text(JLIST)
    bin = fake_pm2(tmp_path, f"cat {tmp_path / 'out.json'}")
    results = await Pm2Check(Pm2Config(bin=bin)).run()
    assert [r.check for r in results] == ["pm2.api", "pm2.bot", "pm2.site", "pm2.worker"]


async def test_daemon_not_running_is_unknown(tmp_path: Path) -> None:
    bin = fake_pm2(tmp_path, "echo 'connect ECONNREFUSED' >&2; exit 1")
    [result] = await Pm2Check(Pm2Config(bin=bin)).run()
    assert (result.status, result.message) == (
        Status.UNKNOWN,
        "pm2 jlist exited 1: connect ECONNREFUSED",
    )


async def test_garbage_output_is_unknown(tmp_path: Path) -> None:
    bin = fake_pm2(tmp_path, "echo not json")
    [result] = await Pm2Check(Pm2Config(bin=bin)).run()
    assert (result.status, result.message) == (Status.UNKNOWN, "pm2 jlist didn't return JSON")


async def test_node_next_to_pm2_is_found(tmp_path: Path) -> None:
    # Like nvm: pm2 needs a node that only lives in pm2's own directory.
    (tmp_path / "out.json").write_text(JLIST)
    node = tmp_path / "fakenode"
    node.write_text(f"#!/bin/sh\ncat {tmp_path / 'out.json'}\n")
    node.chmod(0o755)
    bin = fake_pm2(tmp_path, "exec fakenode")
    results = await Pm2Check(Pm2Config(bin=bin)).run()
    assert len(results) == 4


def test_runs_as_another_user() -> None:
    argv, env = pm2_command(Pm2Config(bin="/opt/node/bin/pm2", user="root"))
    assert argv == ["runuser", "-u", "root", "--", "/opt/node/bin/pm2", "jlist"]
    assert env["HOME"] == "/root"
    assert env["PATH"].startswith("/opt/node/bin:")


async def test_unknown_user() -> None:
    [result] = await Pm2Check(Pm2Config(user="no-such-user-here")).run()
    assert (result.status, result.message) == (
        Status.UNKNOWN,
        "pm2 user no-such-user-here doesn't exist",
    )
