"""Durations: "2 hr 00 min" <-> integer minutes. All totals are computed in whole minutes."""

import re

# Accepts "2 hr 00 min", "2 hrs 30 mins", "1 hour", "45 min", "1h 30m", "1 hr 5 minutes".
_DURATION_RE = re.compile(
    r"^\s*(?:(?P<h>\d+)\s*(?:h|hr|hrs|hour|hours)\b\.?)?\s*(?:(?P<m>\d+)\s*(?:m|min|mins|minute|minutes)\b\.?)?\s*$",
    re.IGNORECASE,
)


class DurationError(ValueError):
    pass


def parse_duration(text):
    """Return whole minutes for a duration like "2 hr 00 min". Raises DurationError if malformed."""
    raw = (text or "").strip()
    if not raw:
        raise DurationError("Time Spent is empty.")
    match = _DURATION_RE.match(raw)
    if not match or (match.group("h") is None and match.group("m") is None):
        raise DurationError(f'"{raw}" is not a valid duration. Use a format like "2 hr 00 min".')
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m") or 0)
    if match.group("h") is not None and minutes >= 60:
        raise DurationError(f'"{raw}" has {minutes} minutes; use less than 60 minutes with hours.')
    total = hours * 60 + minutes
    if total <= 0:
        raise DurationError(f'"{raw}" is zero. Time Spent must be more than 0 minutes.')
    if total > 24 * 60:
        raise DurationError(f'"{raw}" is more than 24 hours for one entry.')
    return total


def format_minutes(total):
    """Integer minutes -> "2 hr 00 min" (the format used everywhere in reports)."""
    total = int(total or 0)
    return f"{total // 60} hr {total % 60:02d} min"
