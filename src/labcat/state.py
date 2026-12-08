import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from labcat.checks.base import CheckResult, Status

log = logging.getLogger(__name__)

AlertKind = Literal["open", "escalate", "repeat", "recover"]


@dataclass
class Alert:
    key: str
    kind: AlertKind
    status: Status
    # Recoveries are routed by the worst status the incident reached, so they
    # go to the same targets that got the original alert.
    route_status: Status
    text: str
    opened_at: datetime
    timestamp: datetime


@dataclass
class _Track:
    fails: int = 0
    oks: int = 0
    alerting: bool = False
    status: Status = Status.OK
    peak: Status = Status.OK
    opened_at: datetime | None = None
    last_sent: datetime | None = None


def label(key: str) -> str:
    return key.replace(".", " ", 1)


def format_duration(delta: timedelta) -> str:
    seconds = int(delta.total_seconds())
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h{minutes}m" if minutes else f"{hours}h"
    days, hours = divmod(hours, 24)
    return f"{days}d{hours}h" if hours else f"{days}d"


class StateEngine:
    def __init__(self, host: str, fail_threshold: int, cooldown: timedelta) -> None:
        self.host = host
        self.fail_threshold = fail_threshold
        self.cooldown = cooldown
        self._tracks: dict[str, _Track] = {}
        self._keys_by_check: dict[str, set[str]] = {}

    def process(self, check_name: str, results: list[CheckResult]) -> list[Alert]:
        alerts: list[Alert] = []
        for result in results:
            alert = self._update(result)
            if alert:
                alerts.append(alert)

        seen = {r.check for r in results}
        previous = self._keys_by_check.get(check_name, set())
        self._keys_by_check[check_name] = seen
        # If any result was UNKNOWN the check may have only partly worked
        # (docker API down, say), so a missing key doesn't mean it's gone.
        if results and not any(r.status is Status.UNKNOWN for r in results):
            now = results[0].timestamp
            for key in sorted(previous - seen):
                alert = self._vanished(key, now)
                if alert:
                    alerts.append(alert)
        return alerts

    def open_incidents(self) -> list[str]:
        return sorted(k for k, t in self._tracks.items() if t.alerting)

    def _update(self, result: CheckResult) -> Alert | None:
        if result.status is Status.UNKNOWN:
            log.info("%s unknown: %s", result.check, result.message)
            return None

        track = self._tracks.setdefault(result.check, _Track())
        now = result.timestamp

        if result.status is Status.OK:
            track.fails = 0
            if not track.alerting:
                return None
            track.oks += 1
            # Needing the same streak to recover as to alert stops a flapping
            # service from sending alert, recovery, alert, recovery...
            if track.oks < self.fail_threshold:
                return None
            alert = self._close(result.check, track, now, "recovered after")
            self._tracks[result.check] = _Track()
            return alert

        track.oks = 0
        track.fails += 1
        if track.fails < self.fail_threshold:
            return None

        kind: AlertKind
        if not track.alerting:
            track.alerting = True
            track.opened_at = now
            track.peak = result.status
            kind = "open"
        elif result.status.rank > track.status.rank:
            kind = "escalate"
        elif track.last_sent and now - track.last_sent >= self.cooldown:
            kind = "repeat"
        else:
            track.status = result.status
            return None

        track.status = result.status
        if result.status.rank > track.peak.rank:
            track.peak = result.status
        track.last_sent = now
        assert track.opened_at is not None
        text = f"[{self.host}] {result.status} {result.message}"
        if kind == "repeat":
            text += f" (ongoing {format_duration(now - track.opened_at)})"
        return Alert(
            key=result.check,
            kind=kind,
            status=result.status,
            route_status=result.status,
            text=text,
            opened_at=track.opened_at,
            timestamp=now,
        )

    def _vanished(self, key: str, now: datetime) -> Alert | None:
        track = self._tracks.pop(key, None)
        if not track or not track.alerting:
            return None
        return self._close(key, track, now, "no longer reported, closed after")

    def _close(self, key: str, track: _Track, now: datetime, verb: str) -> Alert:
        assert track.opened_at is not None
        return Alert(
            key=key,
            kind="recover",
            status=Status.OK,
            route_status=track.peak,
            text=f"[{self.host}] OK {label(key)} {verb} {format_duration(now - track.opened_at)}",
            opened_at=track.opened_at,
            timestamp=now,
        )
