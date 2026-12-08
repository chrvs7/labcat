from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from labcat.checks.base import CheckResult, Status
from labcat.state import StateEngine
from labcat.store import Store

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    s = await Store.open(tmp_path / "labcat.db")
    yield s
    await s.close()


def at(minutes: float, status: Status = Status.OK, value: float | None = None) -> CheckResult:
    return CheckResult("disk./", status, value, "disk / at some%", T0 + timedelta(minutes=minutes))


async def test_values_in_order(store: Store) -> None:
    await store.record([at(0, value=50), at(1, value=51), at(2)])
    await store.record([CheckResult("docker.web", Status.OK, 3, "docker web running", T0)])
    assert await store.values("disk.", T0) == {"disk./": [50, 51]}
    assert await store.values("disk.", T0 + timedelta(minutes=1)) == {"disk./": [51]}


async def test_prune(store: Store) -> None:
    await store.record([at(0), at(60 * 24 * 31)])
    assert await store.prune(T0 + timedelta(days=30)) == 1
    counts = await store.status_counts(T0)
    assert counts == {"disk./": {Status.OK: 1}}


async def test_incident_lifecycle(store: Store) -> None:
    engine = StateEngine("homelab", 1, timedelta(minutes=30))
    sequence = [at(0, Status.WARN), at(1, Status.CRIT), at(5, Status.OK)]
    for result in sequence[:2]:
        for alert in engine.process("disk", [result]):
            await store.record_alert(alert)

    [incident] = await store.incidents(T0)
    assert (incident.check, incident.peak, incident.closed_at) == ("disk./", Status.CRIT, None)
    # Still open, so it shows up even when asking about a later window.
    assert len(await store.incidents(T0 + timedelta(days=1))) == 1

    for alert in engine.process("disk", [sequence[2]]):
        await store.record_alert(alert)
    [incident] = await store.incidents(T0)
    assert incident.closed_at == T0 + timedelta(minutes=5)
    assert await store.incidents(T0 + timedelta(days=1)) == []


async def test_close_orphans_after_restart(store: Store) -> None:
    engine = StateEngine("homelab", 1, timedelta(minutes=30))
    for alert in engine.process("disk", [at(0, Status.WARN)]):
        await store.record_alert(alert)
    restarted = T0 + timedelta(hours=2)
    assert await store.close_orphans(restarted) == 1
    [incident] = await store.incidents(T0)
    assert incident.closed_at == restarted
    assert await store.close_orphans(restarted) == 0
