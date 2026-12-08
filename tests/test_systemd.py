import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from labcat.checks.base import Status
from labcat.checks.systemd import SystemdCheck, parse_failed, parse_show
from labcat.config import SystemdConfig

FIXTURES = Path(__file__).parent / "fixtures"
SHOW = parse_show((FIXTURES / "systemctl_show.txt").read_text())
FAILED = parse_failed((FIXTURES / "systemctl_failed.txt").read_text())
T0 = datetime(2026, 1, 1, tzinfo=UTC)


def summary(names: list[str], **config: object) -> list[tuple[str, Status, str]]:
    check = SystemdCheck(SystemdConfig.model_validate(config))
    return [(r.check, r.status, r.message) for r in check.evaluate_all(names, SHOW, T0)]


def test_parse() -> None:
    assert FAILED == ["backup-job.service", "flaky-app.service"]
    assert SHOW["worker.service"]["SubState"] == "auto-restart"
    assert SHOW["nosuch.service"]["LoadState"] == "not-found"


def test_listed_units() -> None:
    names = ["ssh", "nosuch.service", "worker.service"]
    assert summary(names, units=names) == [
        ("systemd.ssh", Status.OK, "systemd ssh active (running)"),
        ("systemd.nosuch.service", Status.CRIT, "systemd nosuch.service not found"),
        (
            "systemd.worker.service",
            Status.WARN,
            "systemd worker.service restarting after exit-code",
        ),
    ]


def test_failed_units() -> None:
    assert summary(FAILED) == [
        (
            "systemd.backup-job.service",
            Status.CRIT,
            "systemd backup-job.service failed (exit-code)",
        ),
        ("systemd.flaky-app.service", Status.CRIT, "systemd flaky-app.service failed (exit-code)"),
    ]


def test_restart_loop() -> None:
    check = SystemdCheck(SystemdConfig(units=["worker.service"]))
    unit = dict(SHOW["worker.service"])
    for minute in range(4):
        unit["NRestarts"] = str(1 + minute)
        result = check.evaluate("worker.service", unit, T0 + timedelta(minutes=minute))
    assert (result.status, result.message) == (
        Status.CRIT,
        "systemd worker.service restart loop: 3 restarts in 3m",
    )


@pytest.fixture
def systemctl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Puts a fake systemctl first on PATH that answers from saved output."""
    script = tmp_path / "systemctl"
    script.write_text(
        "#!/bin/sh\n"
        f'case "$*" in *list-units*) cat {tmp_path}/failed.txt ;;\n'
        f"*) cat {tmp_path}/show.txt ;; esac\n"
    )
    script.chmod(0o755)
    (tmp_path / "show.txt").write_text((FIXTURES / "systemctl_show.txt").read_text())
    (tmp_path / "failed.txt").write_text((FIXTURES / "systemctl_failed.txt").read_text())
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return tmp_path


async def test_failed_unit_recovers(systemctl: Path) -> None:
    check = SystemdCheck(SystemdConfig())
    first = await check.run()
    assert [r.status for r in first] == [Status.CRIT, Status.CRIT]

    # After `systemctl reset-failed` and a restart, the units drop out of the
    # failed list but should still get one OK result each.
    (systemctl / "failed.txt").write_text("")
    show = (systemctl / "show.txt").read_text().replace("ActiveState=failed", "ActiveState=active")
    (systemctl / "show.txt").write_text(show)
    second = await check.run()
    assert [(r.check, r.status) for r in second] == [
        ("systemd.backup-job.service", Status.OK),
        ("systemd.flaky-app.service", Status.OK),
    ]
    assert await check.run() == []


async def test_systemctl_error_is_unknown(systemctl: Path) -> None:
    (systemctl / "systemctl").write_text("#!/bin/sh\nexit 1\n")
    [result] = await SystemdCheck(SystemdConfig()).run()
    assert (result.status, result.message) == (Status.UNKNOWN, "systemctl list-units exited 1")
