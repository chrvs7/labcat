from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from labcat.checks.base import CheckResult, Status
from labcat.state import StateEngine
from labcat.store import Store
from labcat.summary import build_summary, count_restarts

T0 = datetime(2026, 11, 29, 18, 0, tzinfo=UTC)
NOW = T0 + timedelta(days=7)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    s = await Store.open(tmp_path / "labcat.db")
    yield s
    await s.close()


def result(key: str, hours: float, value: float | None, status: Status = Status.OK) -> CheckResult:
    return CheckResult(key, status, value, key, T0 + timedelta(hours=hours))


def test_count_restarts_survives_counter_reset() -> None:
    assert count_restarts([3, 3, 5, 6]) == 3
    # recreated after 6: counts the 2 restarts of the new container too
    assert count_restarts([3, 6, 0, 2]) == 5
    assert count_restarts([4]) == 0


async def test_quiet_week(store: Store) -> None:
    await store.record([result("disk./", 0, 50.0), result("disk./", 100, 52.5)])
    text = await build_summary(store, "homelab", T0, NOW, timedelta(days=12, hours=4))
    assert text == (
        "[homelab] summary for the last 7d\n"
        "host up 12d4h\n"
        "alerts: 0 opened\n"
        "restarts: none\n"
        "disk: / 52% (+2.5)"
    )


async def test_busy_week(store: Store) -> None:
    await store.record(
        [
            result("pm2.bot", 0, 10),
            result("pm2.bot", 50, 14),
            result("docker.jellyfin", 0, 0),
            result("docker.jellyfin", 50, 1),
            result("http.jellyfin", 1, 120),
            result("http.jellyfin", 2, None, Status.CRIT),
            result("http.jellyfin", 3, None, Status.UNKNOWN),
            result("http.jellyfin", 4, 110),
            result("tcp.minecraft", 1, None),
        ]
    )
    engine = StateEngine("homelab", 1, timedelta(minutes=30))
    for alert in engine.process("raid", [result("raid.md0", 10, 1, Status.CRIT)]):
        await store.record_alert(alert)

    text = await build_summary(store, "homelab", T0, NOW, timedelta(hours=30))
    assert text.splitlines()[1:] == [
        "host up 1d6h",
        "alerts: 1 opened, still open: raid md0",
        "restarts: pm2 bot 4, docker jellyfin 1",
        "availability: http jellyfin 66.7%",
    ]
