"""Reporting period, filtering, sorting and totals (all in integer minutes)."""

import calendar
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date

from .durations import format_minutes
from .validation import format_date

MONTHS = list(calendar.month_name)


@dataclass
class Period:
    kind: str  # "range", "month", "days" (hand-picked dates) or "all"
    start: date | None
    end: date | None
    days: tuple = ()

    @property
    def label(self):
        if self.kind == "days":
            if len(self.days) <= 6:
                return ", ".join(format_date(d) for d in self.days)
            return f"{len(self.days)} selected days ({format_date(self.start)} to {format_date(self.end)})"
        if self.kind == "month":
            return f"{MONTHS[self.start.month]} {self.start.year}"
        if self.kind == "range":
            return f"{format_date(self.start)} to {format_date(self.end)}"
        return "All dates"

    def contains(self, day):
        if self.kind == "days":
            return day in self.days
        return self.kind == "all" or self.start <= day <= self.end


class PeriodError(ValueError):
    pass


def period_from(data):
    """{"period": "range", "date_from": "YYYY-MM-DD", "date_to": ...} or {"period": "month", "month": 12, "year": 2026}."""
    kind = (data.get("period") or "all").strip().lower()
    if kind == "days":
        try:
            picked = sorted({date.fromisoformat(d.strip()) for d in str(data.get("dates") or "").split(",") if d.strip()})
        except ValueError:
            raise PeriodError("Selected dates are not valid.")
        if not picked:
            raise PeriodError("Select at least one day.")
        if len(picked) > 366:
            raise PeriodError("Select at most 366 days.")
        return Period("days", picked[0], picked[-1], tuple(picked))
    if kind == "month":
        try:
            month, year = int(data.get("month")), int(data.get("year"))
            if not 1 <= month <= 12 or not 1900 <= year <= 2200:
                raise ValueError
        except (TypeError, ValueError):
            raise PeriodError("Choose a valid month and year.")
        return Period("month", date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))
    if kind == "range":
        try:
            start = date.fromisoformat(str(data.get("date_from") or ""))
            end = date.fromisoformat(str(data.get("date_to") or ""))
        except ValueError:
            raise PeriodError("Choose both From and To dates.")
        if end < start:
            raise PeriodError("The To date is before the From date.")
        return Period("range", start, end)
    if kind == "all":
        return Period("all", None, None)
    raise PeriodError("Period must be range, month, days or all.")


def build_report(entries, period, project_name=""):
    """entries: objects with project, date, description, minutes, employee.

    Returns everything the preview and the PDF need: rows in date order, distinct projects,
    project totals, grand total, and how many entries fell outside the period.
    """
    inside = [e for e in entries if period.contains(e.date)]
    outside = len(entries) - len(inside)
    # Stable sort keeps the pasted order for entries on the same day.
    inside.sort(key=lambda e: e.date)
    totals = OrderedDict()
    for e in sorted(inside, key=lambda e: e.project.lower()):
        totals.setdefault(e.project, 0)
    for e in inside:
        totals[e.project] += e.minutes
    projects = list(totals)
    grand = sum(totals.values())
    single = len(projects) <= 1
    title_project = (projects[0] if len(projects) == 1 else "") or (project_name or "").strip()
    show_employee = any(e.employee for e in inside)
    return {
        "period": {"kind": period.kind, "label": period.label,
                   "start": period.start.isoformat() if period.start else None,
                   "end": period.end.isoformat() if period.end else None},
        "single_project": single,
        "project_name": title_project if single else "",
        "projects": projects,
        "show_employee": show_employee,
        "entries": [
            {"line": getattr(e, "line", None), "id": getattr(e, "id", None), "project": e.project,
             "date": format_date(e.date), "iso_date": e.date.isoformat(), "description": e.description,
             "minutes": e.minutes, "duration": format_minutes(e.minutes), "employee": e.employee}
            for e in inside
        ],
        "project_totals": [
            {"project": p, "minutes": m, "duration": format_minutes(m), "entries": sum(1 for e in inside if e.project == p)}
            for p, m in totals.items()
        ],
        "grand_total_minutes": grand,
        "grand_total": format_minutes(grand),
        "outside_period": outside,
    }
