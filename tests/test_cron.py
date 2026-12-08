from datetime import datetime

import pytest

from labcat.cron import Cron

# 2026-12-06 is a Sunday.
SUNDAY_6PM = datetime(2026, 12, 6, 18, 0)


def test_weekly() -> None:
    cron = Cron("0 18 * * SUN")
    assert cron.matches(SUNDAY_6PM)
    assert not cron.matches(SUNDAY_6PM.replace(minute=1))
    assert not cron.matches(SUNDAY_6PM.replace(day=7))
    assert Cron("0 18 * * 7").matches(SUNDAY_6PM)


def test_lists_ranges_and_steps() -> None:
    cron = Cron("*/15 9-17 * * mon-fri")
    assert cron.matches(datetime(2026, 12, 7, 9, 45))
    assert not cron.matches(datetime(2026, 12, 7, 9, 50))
    assert not cron.matches(datetime(2026, 12, 7, 18, 0))
    assert not cron.matches(SUNDAY_6PM)
    assert Cron("0 8 1,15 * *").matches(datetime(2026, 12, 15, 8, 0))
    assert Cron("0 18 * * sun-tue").matches(SUNDAY_6PM)


def test_day_of_month_or_weekday() -> None:
    cron = Cron("0 0 1 * MON")
    assert cron.matches(datetime(2026, 12, 1, 0, 0))  # a Tuesday, but the 1st
    assert cron.matches(datetime(2026, 12, 7, 0, 0))  # a Monday


def test_previous() -> None:
    cron = Cron("0 18 * * SUN")
    assert cron.previous(datetime(2026, 12, 8, 12, 0)) == SUNDAY_6PM
    assert cron.previous(SUNDAY_6PM) == datetime(2026, 11, 29, 18, 0)
    assert Cron("0 0 30 2 *").previous(SUNDAY_6PM) is None


@pytest.mark.parametrize("expr", ["0 18 * *", "61 * * * *", "0 18 * * funday", "*/0 * * * *"])
def test_bad_expressions(expr: str) -> None:
    with pytest.raises(ValueError):
        Cron(expr)
