from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import aiosqlite

from labcat.checks.base import CheckResult, Status
from labcat.state import Alert

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY,
    check_key TEXT NOT NULL,
    status TEXT NOT NULL,
    value REAL,
    message TEXT NOT NULL,
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS results_ts ON results (ts);
CREATE INDEX IF NOT EXISTS results_check_ts ON results (check_key, ts);

CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY,
    check_key TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    peak_status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS incidents_opened ON incidents (opened_at);
"""


@dataclass
class Incident:
    check: str
    opened_at: datetime
    closed_at: datetime | None
    peak: Status


def ts(when: datetime) -> str:
    # ISO strings in UTC sort the same as the times they stand for, so plain
    # string comparison works in queries.
    return when.isoformat()


class Store:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self.db = db

    @classmethod
    async def open(cls, path: Path) -> "Store":
        db = await aiosqlite.connect(path)
        await db.executescript(SCHEMA)
        await db.commit()
        return cls(db)

    async def close(self) -> None:
        await self.db.close()

    async def record(self, results: Iterable[CheckResult]) -> None:
        await self.db.executemany(
            "INSERT INTO results (check_key, status, value, message, ts) VALUES (?, ?, ?, ?, ?)",
            [(r.check, r.status.value, r.value, r.message, ts(r.timestamp)) for r in results],
        )
        await self.db.commit()

    async def record_alert(self, alert: Alert) -> None:
        if alert.kind == "open":
            await self.db.execute(
                "INSERT INTO incidents (check_key, opened_at, peak_status) VALUES (?, ?, ?)",
                (alert.key, ts(alert.opened_at), alert.status.value),
            )
        elif alert.kind == "escalate":
            await self.db.execute(
                "UPDATE incidents SET peak_status = ? WHERE check_key = ? AND opened_at = ?",
                (alert.status.value, alert.key, ts(alert.opened_at)),
            )
        elif alert.kind == "recover":
            await self.db.execute(
                "UPDATE incidents SET closed_at = ? WHERE check_key = ? AND opened_at = ?",
                (ts(alert.timestamp), alert.key, ts(alert.opened_at)),
            )
        await self.db.commit()

    async def close_orphans(self, now: datetime) -> int:
        """Closes incidents a previous run left open.

        Alert state lives in memory, so after a restart nothing will ever send
        the recovery for them. If the problem is still there it opens again.
        """
        cursor = await self.db.execute(
            "UPDATE incidents SET closed_at = ? WHERE closed_at IS NULL", (ts(now),)
        )
        await self.db.commit()
        return cursor.rowcount

    async def prune(self, before: datetime) -> int:
        cursor = await self.db.execute("DELETE FROM results WHERE ts < ?", (ts(before),))
        await self.db.execute(
            "DELETE FROM incidents WHERE closed_at IS NOT NULL AND closed_at < ?", (ts(before),)
        )
        await self.db.commit()
        return cursor.rowcount

    async def values(self, prefix: str, since: datetime) -> dict[str, list[float]]:
        """Every recorded value for checks starting with prefix, oldest first."""
        rows = await self.db.execute_fetchall(
            "SELECT check_key, value FROM results"
            " WHERE check_key LIKE ? AND ts >= ? AND value IS NOT NULL ORDER BY ts",
            (f"{prefix}%", ts(since)),
        )
        found: dict[str, list[float]] = {}
        for key, value in rows:
            found.setdefault(key, []).append(value)
        return found

    async def status_counts(self, since: datetime) -> dict[str, dict[Status, int]]:
        rows = await self.db.execute_fetchall(
            "SELECT check_key, status, COUNT(*) FROM results"
            " WHERE ts >= ? GROUP BY check_key, status",
            (ts(since),),
        )
        counts: dict[str, dict[Status, int]] = {}
        for key, status, count in rows:
            counts.setdefault(key, {})[Status(status)] = count
        return counts

    async def incidents(self, since: datetime) -> list[Incident]:
        # Anything opened in the window, plus anything still open from before it.
        rows = await self.db.execute_fetchall(
            "SELECT check_key, opened_at, closed_at, peak_status FROM incidents"
            " WHERE opened_at >= ? OR closed_at IS NULL ORDER BY opened_at",
            (ts(since),),
        )
        return [
            Incident(
                key,
                datetime.fromisoformat(opened),
                datetime.fromisoformat(closed) if closed else None,
                Status(peak),
            )
            for key, opened, closed, peak in rows
        ]
