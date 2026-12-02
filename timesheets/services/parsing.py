"""Raw clipboard text -> rows of the five timesheet columns.

Accepts Markdown tables, tab-separated text copied from Excel/Sheets, and CSV.
Only Project, Date, Task Description, Time Spent and Employee are read; any further columns
(e.g. "Column 1" ... "Column 18") are ignored. Empty rows, Markdown separator rows and repeated
header rows are skipped. Task descriptions are kept exactly as written, apart from decoding HTML
entities such as "&#x20;" and trimming the cell edges.
"""

import csv
import html
import io
import re
from dataclasses import dataclass

FIELDS = ("project", "date", "description", "duration", "employee")
HEADER_NAMES = {
    "project": {"project", "project name"},
    "date": {"date", "day"},
    "description": {"task description", "description", "task", "tasks", "work description"},
    "duration": {"time spent", "time", "duration", "hours", "spent"},
    "employee": {"employee", "employee name", "name", "member"},
}
_MD_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)


@dataclass
class RawRow:
    line: int  # 1-based line number in the pasted text
    project: str
    date: str
    description: str
    duration: str
    employee: str


def detect_format(text):
    lines = [l for l in text.splitlines() if l.strip()]
    if any("\t" in l for l in lines):
        return "tsv"
    if lines and sum(l.lstrip().startswith("|") for l in lines) >= max(1, len(lines) // 2):
        return "markdown"
    return "csv"


def _clean(cell, markdown=False):
    value = cell
    if markdown:
        value = value.replace("\\|", "|")
        value = _BR.sub("\n", value)
    # Decode entities twice so double-encoded ones like "&amp;#x20;" also come out right.
    value = html.unescape(html.unescape(value))
    return value.replace("\xa0", " ").strip()


def _split(text, fmt):
    """Yield (line_number, cells) for every non-blank line."""
    if fmt == "markdown":
        for no, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped or _MD_SEPARATOR.match(stripped):
                continue
            body = stripped[1:] if stripped.startswith("|") else stripped
            body = body[:-1] if body.endswith("|") and not body.endswith("\\|") else body
            cells = re.split(r"(?<!\\)\|", body)
            yield no, [_clean(c, markdown=True) for c in cells]
        return
    delimiter = "\t" if fmt == "tsv" else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter, quotechar='"')
    for cells in reader:
        no = reader.line_num
        if not any(c.strip() for c in cells):
            continue
        yield no, [_clean(c) for c in cells]


def _header_map(cells):
    """If these cells are a header row, return {field: column index}; else None."""
    lowered = [c.strip().lower() for c in cells]
    mapping = {}
    for field, names in HEADER_NAMES.items():
        for idx, cell in enumerate(lowered):
            if cell in names and idx not in mapping.values():
                mapping[field] = idx
                break
    # Needs at least date + description + time to count as a header.
    if {"date", "description", "duration"} <= set(mapping):
        return mapping
    return None


def parse(text):
    """Return (rows, info). info has the detected format and skipped-row counts."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    fmt = detect_format(text)
    columns = None
    rows, skipped_headers = [], 0
    for no, cells in _split(text, fmt):
        if not any(cells):
            continue
        header = _header_map(cells)
        if header:
            if columns is not None:
                skipped_headers += 1
            columns = header
            continue
        if columns is None:  # no header: first five columns in the standard order
            columns = {field: i for i, field in enumerate(FIELDS)}
        values = {field: (cells[idx] if idx < len(cells) else "") for field, idx in columns.items()}
        relevant = [values.get(f, "") for f in FIELDS]
        if not any(relevant):  # a row with only extra columns filled is still empty for us
            continue
        rows.append(RawRow(line=no, **{f: values.get(f, "") for f in FIELDS}))
    return rows, {"format": fmt, "repeated_headers_skipped": skipped_headers}
