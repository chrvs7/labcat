from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class Status(StrEnum):
    OK = "OK"
    WARN = "WARN"
    CRIT = "CRIT"
    UNKNOWN = "UNKNOWN"

    @property
    def rank(self) -> int:
        # UNKNOWN ranks lowest: it means "no data", not "worse than CRIT".
        return {"UNKNOWN": -1, "OK": 0, "WARN": 1, "CRIT": 2}[self.value]


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class CheckResult:
    check: str
    status: Status
    value: float | None
    message: str
    timestamp: datetime = field(default_factory=utcnow)


class Check(ABC):
    name: str
    interval: int

    # A single check can watch many things (every mount, every container),
    # so run returns one result per thing it looked at.
    @abstractmethod
    async def run(self) -> list[CheckResult]: ...
