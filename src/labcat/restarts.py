from collections import deque
from datetime import datetime, timedelta

WINDOW = timedelta(hours=1)


class RestartCounter:
    """Turns lifetime restart totals into restarts within the last hour.

    Docker, pm2 and systemd all only report how many times something has
    restarted ever, so keep samples per name and diff against the oldest one
    still inside the window.

    Checks report the lifetime total as their result value, not this hourly
    count, so history can work out restarts over any period.
    """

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
