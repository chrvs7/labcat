import json
from dataclasses import replace
from pathlib import Path

from labcat.checks.base import Status
from labcat.checks.system import Sensors, Stats, SystemCheck, cpu_temp, evaluate
from labcat.config import SystemConfig

RAW = json.loads((Path(__file__).parent / "fixtures" / "sensors_temperatures.json").read_text())
SENSORS: Sensors = {
    chip: [(e["label"], e["current"]) for e in entries] for chip, entries in RAW.items()
}


HEALTHY = Stats(cpu=12.0, memory=40.0, load=0.54, cores=12, sensors=SENSORS)


def summary(s: Stats) -> list[tuple[str, Status, str]]:
    return [(r.check, r.status, r.message) for r in evaluate(s, SystemConfig())]


def test_only_cpu_sensors_count() -> None:
    # nvme and wifi read hotter than the cores on this box but aren't the CPU.
    assert cpu_temp(SENSORS) == ("coretemp Core 2", 40.0)
    assert cpu_temp({"acpitz_0": [("", 16.8)], "nvme": [("Composite", 45.0)]}) is None


def test_healthy_host() -> None:
    assert summary(HEALTHY) == [
        ("system.cpu", Status.OK, "system cpu at 12%"),
        ("system.memory", Status.OK, "system memory at 40%"),
        ("system.load", Status.OK, "system load 0.54 on 12 cores"),
        ("system.temp", Status.OK, "system cpu temp 40C (coretemp Core 2)"),
    ]


def test_thresholds() -> None:
    hot = {"coretemp": [("Package id 0", 97.0)]}
    results = summary(replace(HEALTHY, cpu=99.0, memory=96.0, load=30.0, sensors=hot))
    assert [status for _, status, _ in results] == [
        Status.WARN,
        Status.CRIT,
        Status.WARN,
        Status.CRIT,
    ]


def test_no_temp_result_without_cpu_sensor() -> None:
    assert [check for check, _, _ in summary(replace(HEALTHY, sensors={}))] == [
        "system.cpu",
        "system.memory",
        "system.load",
    ]


async def test_reads_this_host() -> None:
    results = await SystemCheck(SystemConfig()).run()
    assert [r.check for r in results][:3] == ["system.cpu", "system.memory", "system.load"]
    assert all(r.value is not None for r in results)
