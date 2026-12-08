import os
from dataclasses import dataclass

import psutil

from labcat.checks.base import Check, CheckResult, Status
from labcat.config import SystemConfig

# Board and wifi sensors are noisy and often wrong. The CPU is the one that
# matters here; drives are covered by the smart check.
CPU_SENSORS = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal")

Sensors = dict[str, list[tuple[str, float]]]


@dataclass
class Stats:
    cpu: float
    memory: float
    load: float
    cores: int
    sensors: Sensors


def cpu_temp(sensors: Sensors) -> tuple[str, float] | None:
    readings = [
        (f"{chip} {label}".strip(), temp)
        for chip, entries in sensors.items()
        if chip in CPU_SENSORS
        for label, temp in entries
    ]
    return max(readings, key=lambda r: r[1]) if readings else None


def read_sensors() -> Sensors:
    # Not every platform has sensors_temperatures (macOS, some containers).
    if not hasattr(psutil, "sensors_temperatures"):
        return {}
    return {
        chip: [(entry.label, entry.current) for entry in entries]
        for chip, entries in psutil.sensors_temperatures().items()
    }


def read_stats() -> Stats:
    return Stats(
        cpu=psutil.cpu_percent(interval=None),
        memory=psutil.virtual_memory().percent,
        load=os.getloadavg()[1],
        cores=psutil.cpu_count() or 1,
        sensors=read_sensors(),
    )


def level(value: float, warn: float, crit: float | None = None) -> Status:
    if crit is not None and value >= crit:
        return Status.CRIT
    return Status.WARN if value >= warn else Status.OK


def evaluate(stats: Stats, cfg: SystemConfig) -> list[CheckResult]:
    cpu = level(stats.cpu, cfg.cpu_warn)
    memory = level(stats.memory, cfg.memory_warn, cfg.memory_crit)
    per_core = stats.load / stats.cores
    load = level(per_core, cfg.load_warn)
    results = [
        CheckResult("system.cpu", cpu, stats.cpu, f"system cpu at {stats.cpu:.0f}%"),
        CheckResult("system.memory", memory, stats.memory, f"system memory at {stats.memory:.0f}%"),
        CheckResult(
            "system.load",
            load,
            round(per_core, 2),
            f"system load {stats.load:.2f} on {stats.cores} cores",
        ),
    ]
    temp = cpu_temp(stats.sensors)
    if temp:
        sensor, value = temp
        status = level(value, cfg.temp_warn, cfg.temp_crit)
        results.append(
            CheckResult("system.temp", status, value, f"system cpu temp {value:.0f}C ({sensor})")
        )
    return results


class SystemCheck(Check):
    name = "system"

    def __init__(self, config: SystemConfig) -> None:
        self.config = config
        self.interval = config.interval
        # The first call has nothing to compare against and returns 0, so
        # prime it here and every run gets the average since the last one.
        psutil.cpu_percent(interval=None)

    async def run(self) -> list[CheckResult]:
        return evaluate(read_stats(), self.config)
