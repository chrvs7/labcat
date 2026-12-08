from datetime import UTC, datetime, timedelta

from labcat.checks.base import CheckResult, Status
from labcat.state import StateEngine, format_duration

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def result(status: Status, minutes: float, key: str = "raid.md0") -> CheckResult:
    msg = "raid md0 degraded: sdb missing" if status is not Status.OK else "raid md0 clean"
    return CheckResult(key, status, None, msg, T0 + timedelta(minutes=minutes))


def engine(threshold: int = 2, cooldown: int = 30) -> StateEngine:
    return StateEngine("homelab", threshold, timedelta(minutes=cooldown))


def feed(eng: StateEngine, *results: CheckResult) -> list[str]:
    texts = []
    for r in results:
        texts += [a.text for a in eng.process("raid", [r])]
    return texts


def test_alerts_after_threshold_then_one_recovery() -> None:
    eng = engine()
    texts = feed(
        eng,
        result(Status.CRIT, 0),
        result(Status.CRIT, 1),
        result(Status.CRIT, 2),
        result(Status.OK, 41),
        result(Status.OK, 42),
        result(Status.OK, 43),
    )
    assert texts == [
        "[homelab] CRIT raid md0 degraded: sdb missing",
        "[homelab] OK raid md0 recovered after 41m",
    ]


def test_single_failure_below_threshold_is_quiet() -> None:
    eng = engine()
    assert feed(eng, result(Status.WARN, 0), result(Status.OK, 1), result(Status.WARN, 2)) == []


def test_repeats_only_after_cooldown() -> None:
    eng = engine(threshold=1, cooldown=30)
    texts = feed(eng, *(result(Status.CRIT, m) for m in (0, 10, 29, 30, 45, 61)))
    assert texts == [
        "[homelab] CRIT raid md0 degraded: sdb missing",
        "[homelab] CRIT raid md0 degraded: sdb missing (ongoing 30m)",
        "[homelab] CRIT raid md0 degraded: sdb missing (ongoing 1h1m)",
    ]


def test_escalation_skips_cooldown() -> None:
    eng = engine(threshold=1)
    alerts = []
    for r in (result(Status.WARN, 0), result(Status.CRIT, 1)):
        alerts += eng.process("raid", [r])
    assert [(a.kind, a.status) for a in alerts] == [
        ("open", Status.WARN),
        ("escalate", Status.CRIT),
    ]


def test_flapping_does_not_spam() -> None:
    eng = engine(threshold=2)
    flaps = [Status.CRIT if i % 2 == 0 else Status.OK for i in range(20)]
    assert feed(eng, *(result(s, i) for i, s in enumerate(flaps))) == []


def test_flapping_while_alerting_does_not_recover() -> None:
    eng = engine(threshold=2)
    texts = feed(
        eng,
        result(Status.CRIT, 0),
        result(Status.CRIT, 1),
        result(Status.OK, 2),
        result(Status.CRIT, 3),
        result(Status.OK, 4),
        result(Status.CRIT, 5),
    )
    assert len(texts) == 1


def test_unknown_is_ignored() -> None:
    eng = engine(threshold=2)
    texts = feed(
        eng,
        result(Status.CRIT, 0),
        CheckResult("raid.md0", Status.UNKNOWN, None, "timed out", T0),
        result(Status.CRIT, 2),
    )
    assert len(texts) == 1


def test_recovery_routed_by_peak() -> None:
    eng = engine(threshold=1)
    alerts = []
    for r in (result(Status.CRIT, 0), result(Status.WARN, 1), result(Status.OK, 2)):
        alerts += eng.process("raid", [r])
    assert alerts[-1].kind == "recover"
    assert alerts[-1].route_status is Status.CRIT


def test_vanished_key_closes_incident() -> None:
    eng = engine(threshold=1)
    eng.process("docker", [CheckResult("docker.old", Status.CRIT, None, "docker old exited", T0)])
    later = T0 + timedelta(minutes=5)
    alerts = eng.process("docker", [CheckResult("docker.web", Status.OK, None, "ok", later)])
    texts = [a.text for a in alerts]
    assert texts == ["[homelab] OK docker old no longer reported, closed after 5m"]


def test_vanished_key_kept_when_check_partly_unknown() -> None:
    eng = engine(threshold=1)
    eng.process("docker", [CheckResult("docker.old", Status.CRIT, None, "docker old exited", T0)])
    down = CheckResult("docker", Status.UNKNOWN, None, "docker api unreachable", T0)
    assert eng.process("docker", [down]) == []
    # Still open: once it's back it gets a recovery, not silence.
    back = CheckResult(
        "docker.old", Status.OK, None, "docker old running", T0 + timedelta(minutes=3)
    )
    assert [a.kind for a in eng.process("docker", [back])] == ["recover"]


def test_format_duration() -> None:
    assert format_duration(timedelta(seconds=12)) == "12s"
    assert format_duration(timedelta(minutes=42)) == "42m"
    assert format_duration(timedelta(hours=2)) == "2h"
    assert format_duration(timedelta(hours=26, minutes=5)) == "1d2h"
