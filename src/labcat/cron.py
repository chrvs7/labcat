from datetime import datetime, timedelta

NAMES = {
    name: i
    for names in (
        ["sun", "mon", "tue", "wed", "thu", "fri", "sat"],
        ["", "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
    )
    for i, name in enumerate(names)
    if name
}
# minute, hour, day of month, month, day of week
RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]


def number(text: str) -> int:
    return NAMES[text] if text in NAMES else int(text)


def parse_field(field: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    for part in field.lower().split(","):
        spec, _, step_text = part.partition("/")
        step = int(step_text) if step_text else 1
        if spec == "*":
            start, end = low, high
        elif "-" in spec:
            a, b = spec.split("-")
            start, end = number(a), number(b)
        else:
            start = end = number(spec)
            if step_text:
                end = high
        if not low <= start <= end <= high or step < 1:
            raise ValueError(f"{part!r} is out of range {low}-{high}")
        values.update(range(start, end + 1, step))
    return values


class Cron:
    """Standard 5 field cron, enough for "when to send the summary"."""

    def __init__(self, expr: str) -> None:
        fields = expr.split()
        if len(fields) != 5:
            raise ValueError(f"cron needs 5 fields, got {len(fields)}: {expr!r}")
        try:
            parsed = [parse_field(f, lo, hi) for f, (lo, hi) in zip(fields, RANGES, strict=True)]
        except (ValueError, KeyError) as e:
            raise ValueError(f"bad cron expression {expr!r}: {e}") from None
        self.minutes, self.hours, self.days, self.months, weekdays = parsed
        self.weekdays = {d % 7 for d in weekdays}  # 7 is also Sunday
        self.any_day = fields[2] == "*"
        self.any_weekday = fields[4] == "*"

    def matches(self, when: datetime) -> bool:
        if when.minute not in self.minutes or when.hour not in self.hours:
            return False
        if when.month not in self.months:
            return False
        day = when.day in self.days
        weekday = (when.weekday() + 1) % 7 in self.weekdays
        # Cron's odd rule: if both day fields are set, either one matching is enough.
        if self.any_day or self.any_weekday:
            return day and weekday
        return day or weekday

    def previous(self, before: datetime) -> datetime | None:
        """The last time this fired before the given time, looking back up to a year."""
        when = before.replace(second=0, microsecond=0) - timedelta(minutes=1)
        for _ in range(366 * 24 * 60):
            if self.matches(when):
                return when
            when -= timedelta(minutes=1)
        return None
