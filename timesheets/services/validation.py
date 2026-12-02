"""Turn parsed rows into validated entries. Every problem is reported; nothing is dropped silently."""

import re
from dataclasses import dataclass
from datetime import date

from .durations import DurationError, parse_duration

_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
MAX_DESCRIPTION = 5000


@dataclass
class Entry:
    line: int
    project: str
    date: date
    description: str
    minutes: int
    employee: str


def parse_date(text):
    """M/D/YYYY (12/1/2026 = 1 December 2026). Returns a date or raises ValueError."""
    raw = (text or "").strip()
    match = _DATE_RE.match(raw)
    if not match:
        raise ValueError(f'"{raw}" is not a date in M/D/YYYY format (e.g. 12/1/2026).' if raw else "Date is empty.")
    month, day, year = (int(g) for g in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        raise ValueError(f'"{raw}" is not a real date (month {month}, day {day}).')


def format_date(value):
    """date -> M/D/YYYY without leading zeros, the same format as the input."""
    return f"{value.month}/{value.day}/{value.year}"


def validate(rows, default_project=""):
    """Return (entries, errors). errors: [{"line", "field", "message"}]."""
    entries, errors = [], []
    default_project = (default_project or "").strip()
    for row in rows:
        row_errors = []
        project = row.project.strip() or default_project
        if not project:
            row_errors.append(("project", "Project is empty (or enter a project name above)."))
        description = row.description
        if not description.strip():
            row_errors.append(("description", "Task Description is empty."))
        elif len(description) > MAX_DESCRIPTION:
            row_errors.append(("description", f"Task Description is longer than {MAX_DESCRIPTION} characters."))
        try:
            day = parse_date(row.date)
        except ValueError as exc:
            day = None
            row_errors.append(("date", str(exc)))
        try:
            minutes = parse_duration(row.duration)
        except DurationError as exc:
            minutes = None
            row_errors.append(("duration", str(exc)))
        if row_errors:
            errors.extend({"line": row.line, "field": f, "message": m} for f, m in row_errors)
            continue
        entries.append(Entry(row.line, project, day, description, minutes, row.employee.strip()))
    return entries, errors
