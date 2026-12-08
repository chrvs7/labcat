from collections import deque
from datetime import datetime, timedelta

WINDOW = timedelta(hours=1)


class RestartCounter:
    # docker, pm2 and systemd only give lifetime totals. keep samples and diff
    # against the oldest one in the window. results still store the total so
    # history can count restarts over any period

    def __init__(self, window: timedelta = WINDOW) -> None:
        self.window = window
        self._samples: dict[str, deque[tuple[datetime, int]]] = {}

    def update(self, name: str, total: int, now: datetime) -> tuple[int, timedelta]:
        samples = self._samples.setdefault(name, deque())
        if samples and total < samples[-1][1]:
            samples.clear()  # recreated, or the counter was reset
        samples.append((now, total))
        while len(samples) > 1 and samples[1][0] <= now - self.window:
            samples.popleft()
        first_time, first_total = samples[0]
        return total - first_total, now - first_time
