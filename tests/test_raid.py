from pathlib import Path

from labcat.checks.base import Status
from labcat.checks.raid import RaidCheck, evaluate, has_arrays, parse_mdstat
from labcat.config import RaidConfig

FIXTURES = Path(__file__).parent / "fixtures"


def results(name: str) -> list[tuple[str, Status, str]]:
    arrays = parse_mdstat((FIXTURES / name).read_text())
    return [(r.check, r.status, r.message) for r in map(evaluate, arrays)]


def test_clean() -> None:
    assert results("mdstat_clean.txt") == [("raid.md0", Status.OK, "raid md0 clean")]


def test_degraded_names_failed_disk() -> None:
    assert results("mdstat_degraded.txt") == [
        ("raid.md0", Status.CRIT, "raid md0 degraded (1/2 disks), failed: sdb"),
    ]


def test_recovery_is_still_degraded() -> None:
    assert results("mdstat_recovery.txt") == [
        ("raid.md0", Status.CRIT, "raid md0 degraded (1/2 disks), disk missing, recovery 17.4%"),
    ]


def test_resync_warns_and_check_is_ok() -> None:
    assert results("mdstat_resync.txt") == [
        ("raid.md1", Status.WARN, "raid md1 clean but resync 46.1%"),
        ("raid.md0", Status.OK, "raid md0 clean, check 22%"),
    ]


def test_inactive_raid0_and_spares() -> None:
    arrays = parse_mdstat((FIXTURES / "mdstat_mixed.txt").read_text())
    assert [a.members for a in arrays] == [[], ["sdd", "sdc"], ["sdb", "sda"]]
    assert results("mdstat_mixed.txt") == [
        ("raid.md2", Status.CRIT, "raid md2 is inactive"),
        ("raid.md1", Status.OK, "raid md1 clean"),
        ("raid.md0", Status.OK, "raid md0 clean"),
    ]


def test_no_arrays() -> None:
    assert not has_arrays(FIXTURES / "mdstat_none.txt")
    assert not has_arrays(FIXTURES / "does_not_exist")
    assert has_arrays(FIXTURES / "mdstat_clean.txt")


async def test_missing_mdstat_is_unknown(tmp_path: Path) -> None:
    [result] = await RaidCheck(RaidConfig(), tmp_path / "mdstat").run()
    assert result.status is Status.UNKNOWN
