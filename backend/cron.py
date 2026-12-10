"""Five-field cron expressions: minute hour day-of-month month day-of-week.

Supports ``*``, lists, ranges, steps (``*/5``, ``1-10/2``), month and weekday names, and ``7`` for Sunday.
As in classic cron, when both day-of-month and day-of-week are restricted a day matches if either does.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day of month", 1, 31), ("month", 1, 12), ("day of week", 0, 7))
NAMES = {
    3: {n: i for i, n in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)},
    4: {n: i for i, n in enumerate(("sun", "mon", "tue", "wed", "thu", "fri", "sat"))},
}
MAX_SEARCH_DAYS = 366 * 8


class CronError(ValueError):
    pass


def _number(text, index):
    names = NAMES.get(index, {})
    if text.lower() in names:
        return names[text.lower()]
    if not text.isdigit():
        raise CronError("A schedule value is not valid.")
    return int(text)


def _field(text, index):
    name, low, high = FIELDS[index]
    values = set()
    for part in text.split(","):
        if not part:
            raise CronError("A schedule field has an empty item.")
        base, _, step_text = part.partition("/")
        if _ and not step_text.isdigit():
            raise CronError("A schedule step is not valid.")
        step = int(step_text) if step_text else 1
        if step < 1:
            raise CronError("A schedule step must be at least 1.")
        if base == "*":
            start, end = low, (6 if index == 4 else high)
        elif "-" in base:
            first, last = base.split("-", 1)
            start, end = _number(first, index), _number(last, index)
        else:
            start = _number(base, index)
            end = high if step_text else start
        if not (low <= start <= high and low <= end <= high) or start > end:
            raise CronError("A schedule value is out of range.")
        values.update(range(start, end + 1, step))
    if index == 4:
        values = {0 if value == 7 else value for value in values}
    return frozenset(values)


class Cron:
    def __init__(self, expression):
        parts = expression.split()
        if len(parts) != 5:
            raise CronError("Use five fields: minute hour day-of-month month day-of-week.")
        parsed = [_field(part, index) for index, part in enumerate(parts)]
        self.expression = " ".join(parts)
        self.minutes, self.hours, self.days, self.months, self.weekdays = parsed
        self.any_day, self.any_weekday = parts[2] == "*", parts[4] == "*"

    def day_matches(self, day):
        if day.month not in self.months:
            return False
        in_month = day.day in self.days
        in_week = (day.isoweekday() % 7) in self.weekdays
        if self.any_day and self.any_weekday:
            return True
        if self.any_day:
            return in_week
        if self.any_weekday:
            return in_month
        return in_month or in_week

    def next_after(self, after, tz="UTC"):
        """First run strictly after ``after`` (an aware datetime), evaluated in ``tz``; returned in UTC."""
        zone = timezone_for(tz)
        local = after.astimezone(zone)
        day = local.date()
        times = sorted((h, m) for h in self.hours for m in self.minutes)
        for offset in range(MAX_SEARCH_DAYS):
            current = day + timedelta(days=offset)
            if not self.day_matches(current):
                continue
            for hour, minute in times:
                candidate = datetime(current.year, current.month, current.day, hour, minute, tzinfo=zone)
                candidate_utc = candidate.astimezone(timezone.utc)
                if candidate_utc > after.astimezone(timezone.utc):
                    return candidate_utc
        raise CronError("This schedule never runs.")


def timezone_for(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise CronError("Unknown time zone.")


def parse(expression, tz="UTC", min_interval_seconds=3600):
    """Validate a schedule and refuse anything that would run more often than once per interval."""
    cron = Cron(expression)
    timezone_for(tz)
    probe = datetime(2026, 1, 1, tzinfo=timezone.utc)
    previous = cron.next_after(probe, tz)
    for _ in range(60):
        following = cron.next_after(previous, tz)
        if (following - previous).total_seconds() < min_interval_seconds:
            raise CronError("Schedules may not run more often than once an hour.")
        previous = following
    return cron
