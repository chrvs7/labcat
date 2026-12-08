from datetime import datetime, timedelta
from itertools import pairwise

from labcat.checks.base import Status
from labcat.state import format_duration, label
from labcat.store import Store

RESTART_CHECKS = ("docker.", "pm2.", "systemd.")
SERVICE_CHECKS = ("http.", "tcp.", "ping.", "minecraft.", "jellyfin.")


def count_restarts(totals: list[float]) -> int:
    # Totals only go up, except when a container is recreated or a service
    # manager restarts and the counter starts over at 0.
    return int(sum(b - a if b >= a else b for a, b in pairwise(totals)))


async def build_summary(
    store: Store, host: str, since: datetime, now: datetime, uptime: timedelta
) -> str:
    lines = [f"[{host}] summary for the last {format_duration(now - since)}"]
    lines.append(f"host up {format_duration(uptime)}")

    incidents = await store.incidents(since)
    opened = [i for i in incidents if i.opened_at >= since]
    still_open = [label(i.check) for i in incidents if i.closed_at is None]
    alerts = f"alerts: {len(opened)} opened"
    if still_open:
        alerts += f", still open: {', '.join(still_open)}"
    lines.append(alerts)

    restarts: list[tuple[int, str]] = []
    for prefix in RESTART_CHECKS:
        for key, totals in (await store.values(prefix, since)).items():
            if count := count_restarts(totals):
                restarts.append((count, label(key)))
    if restarts:
        top = sorted(restarts, reverse=True)[:5]
        lines.append("restarts: " + ", ".join(f"{name} {count}" for count, name in top))
    else:
        lines.append("restarts: none")

    disks = []
    for key, used in (await store.values("disk.", since)).items():
        growth = used[-1] - used[0]
        disks.append(f"{key.removeprefix('disk.')} {used[-1]:.0f}% ({growth:+.1f})")
    if disks:
        lines.append("disk: " + ", ".join(disks))

    down = []
    for key, counts in sorted((await store.status_counts(since)).items()):
        if not key.startswith(SERVICE_CHECKS):
            continue
        known = sum(n for status, n in counts.items() if status is not Status.UNKNOWN)
        # WARN is slow but up, so it counts as up here.
        ok = counts.get(Status.OK, 0) + counts.get(Status.WARN, 0)
        if known and ok < known:
            down.append(f"{label(key)} {100 * ok / known:.1f}%")
    if down:
        lines.append("availability: " + ", ".join(down))
    return "\n".join(lines)
